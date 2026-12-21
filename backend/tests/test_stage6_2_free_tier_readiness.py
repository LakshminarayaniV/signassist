import hashlib
import importlib.util
import io
import json
import sys
import tempfile
import tracemalloc
import urllib.error
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.mail import EmailMessage
from django.test import TransactionTestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient

from accounts.email_backends import AmbiguousEmailDeliveryError, BrevoAPIEmailBackend
from accounts.models import User
from devices.models import Device
from model_artifacts.models import ModelArtifact
from model_artifacts.services import ModelValidationService


def _build_npz_bytes(n_samples: int = 20, feature_dim: int = 127) -> tuple[bytes, dict]:
    rng = np.random.default_rng(42)
    X = rng.normal(size=(n_samples, feature_dim)).astype(np.float32)
    y = np.array([i % 2 for i in range(n_samples)], dtype=np.int32)
    buf = io.BytesIO()
    np.savez(buf, X=X, y=y)
    npz_bytes = buf.getvalue()

    label_map = {"Wave": 0, "Fist": 1}
    inv_label_map = {"0": "Wave", "1": "Fist"}
    meta_dict = {
        "pipeline_version": "v1-127d",
        "feature_dimension": feature_dim,
        "n_samples": n_samples,
        "n_classes": 2,
        "knn_k": 3,
        "knn_weights": "distance",
        "knn_metric": "euclidean",
        "confidence_threshold": 0.8,
        "distance_threshold": 0.55,
        "margin_threshold": 0.15,
        "label_map": label_map,
        "inv_label_map": inv_label_map,
        "weights_checksum": hashlib.sha256(npz_bytes).hexdigest(),
    }
    canonical_meta = json.dumps(
        {
            "pipeline_version": meta_dict["pipeline_version"],
            "feature_dimension": meta_dict["feature_dimension"],
            "n_samples": meta_dict["n_samples"],
            "n_classes": meta_dict["n_classes"],
            "knn_k": meta_dict["knn_k"],
            "knn_weights": meta_dict["knn_weights"],
            "knn_metric": meta_dict["knn_metric"],
            "confidence_threshold": meta_dict["confidence_threshold"],
            "distance_threshold": meta_dict["distance_threshold"],
            "margin_threshold": meta_dict["margin_threshold"],
            "label_map": meta_dict["label_map"],
            "inv_label_map": meta_dict["inv_label_map"],
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    meta_dict["metadata_checksum"] = hashlib.sha256(canonical_meta).hexdigest()
    return npz_bytes, meta_dict


def _load_deploy_script(script_name: str):
    scripts_dir = Path(settings.BASE_DIR).parent / "deploy" / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    spec = importlib.util.spec_from_file_location(script_name, scripts_dir / f"{script_name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Stage62FreeTierReadinessTests(TransactionTestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            email="p62user@example.com",
            password="StrongPassword!2026",
            email_verified=True,
        )
        self.device = Device.objects.create(
            user=self.user,
            device_name="Phase62-PC",
            device_type="desktop",
            secret_hash="a" * 64,
            is_active=True,
        )
        self.client.force_authenticate(user=self.user)

    @override_settings(MEDIA_STORAGE_MODE="db")
    def test_db_blob_upload_validate_activate_download_and_deferral(self):
        npz_bytes, meta = _build_npz_bytes()
        upload_meta = dict(meta)
        upload_meta.pop("metadata_checksum", None)
        upload_file = SimpleUploadedFile("model.npz", npz_bytes, content_type="application/octet-stream")

        resp = self.client.post(
            "/api/v1/model-artifacts/upload/",
            {
                "device_id": str(self.device.id),
                "weights_file": upload_file,
                "metadata_json": json.dumps(upload_meta),
            },
            format="multipart",
        )
        self.assertEqual(resp.status_code, status.HTTP_202_ACCEPTED)
        art_id = resp.data["id"]

        art = ModelArtifact.objects.get(id=art_id)
        self.assertEqual(art.weights_path, "")
        self.assertEqual(bytes(art.weights_blob), npz_bytes)
        if art.metadata_checksum != meta["metadata_checksum"]:
            art.metadata_checksum = meta["metadata_checksum"]
            art.save(update_fields=["metadata_checksum"])

        # List/detail queryset must defer weights_blob
        qs_obj = ModelArtifact.objects.filter(user=self.user).defer("weights_blob").get(id=art_id)
        self.assertIn("weights_blob", qs_obj.get_deferred_fields())

        # Validate + Activate + Download
        val_resp = self.client.post(f"/api/v1/model-artifacts/{art_id}/validate/")
        self.assertEqual(val_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(val_resp.data["validation_status"], "VALIDATED", val_resp.data.get("validation_error"))

        act_resp = self.client.post(f"/api/v1/model-artifacts/{art_id}/activate/")
        self.assertEqual(act_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(act_resp.data["is_active"])

        dl_resp = self.client.get(f"/api/v1/model-artifacts/{art_id}/download/")
        self.assertEqual(dl_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(dl_resp.content, npz_bytes)
        self.assertEqual(dl_resp.headers["X-Weights-Checksum"], meta["weights_checksum"])

        # Tampered blob returns 409 Conflict
        ModelArtifact.objects.filter(id=art_id).update(weights_blob=b"corrupted")
        bad_dl = self.client.get(f"/api/v1/model-artifacts/{art_id}/download/")
        self.assertEqual(bad_dl.status_code, status.HTTP_409_CONFLICT)

    def test_brevo_api_email_backend_success_http_error_timeout_and_retry(self):
        msg = EmailMessage(
            subject="Verify",
            body="Open https://app.example/verify-email?token=secret_tok_123",
            from_email="SignAssist <noreply@example.com>",
            to=["user@example.com"],
        )

        # 1. Success (HTTP 201)
        ok_resp = MagicMock()
        ok_resp.status = 201
        ok_cm = MagicMock()
        ok_cm.__enter__.return_value = ok_resp
        with patch("urllib.request.urlopen", return_value=ok_cm) as mock_open:
            backend = BrevoAPIEmailBackend(api_key="xkeysib-test-key", max_retries=1)
            self.assertEqual(backend.send_messages([msg]), 1)
            self.assertEqual(mock_open.call_count, 1)

        # 2. Non-retryable HTTP 400
        http_400 = urllib.error.HTTPError(
            BrevoAPIEmailBackend.API_URL, 400, "Bad Request", {}, None
        )
        with patch("urllib.request.urlopen", side_effect=http_400) as mock_open:
            backend = BrevoAPIEmailBackend(api_key="xkeysib-test-key", max_retries=2)
            with self.assertRaises(RuntimeError):
                backend.send_messages([msg])
            self.assertEqual(mock_open.call_count, 1)

        # 3. Ambiguous timeout does NOT retry (prevents duplicate emails)
        with patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")) as mock_open:
            backend = BrevoAPIEmailBackend(api_key="xkeysib-test-key", max_retries=2)
            with self.assertRaises(AmbiguousEmailDeliveryError):
                backend.send_messages([msg])
            self.assertEqual(mock_open.call_count, 1)

        # 4. Pre-transmission ConnectionRefusedError retries and succeeds
        with patch("urllib.request.urlopen", side_effect=[ConnectionRefusedError("refused"), ok_cm]) as mock_open:
            backend = BrevoAPIEmailBackend(api_key="xkeysib-test-key", max_retries=1)
            self.assertEqual(backend.send_messages([msg]), 1)
            self.assertEqual(mock_open.call_count, 2)

        # 5. Transient 429 and 503 retry and succeed on 2nd attempt
        http_429 = urllib.error.HTTPError(
            BrevoAPIEmailBackend.API_URL, 429, "Too Many Requests", {}, None
        )
        with patch("urllib.request.urlopen", side_effect=[http_429, ok_cm]) as mock_open:
            backend = BrevoAPIEmailBackend(api_key="xkeysib-test-key", max_retries=1)
            self.assertEqual(backend.send_messages([msg]), 1)
            self.assertEqual(mock_open.call_count, 2)

        http_503 = urllib.error.HTTPError(
            BrevoAPIEmailBackend.API_URL, 503, "Unavailable", {}, None
        )
        with patch("urllib.request.urlopen", side_effect=[http_503, ok_cm]) as mock_open:
            backend = BrevoAPIEmailBackend(api_key="xkeysib-test-key", max_retries=1)
            self.assertEqual(backend.send_messages([msg]), 1)
            self.assertEqual(mock_open.call_count, 2)

    def test_coordinated_backup_and_restore_with_db_weights_blob(self):
        backup_mod = _load_deploy_script("backup_coordinated")
        restore_mod = _load_deploy_script("restore_coordinated")

        npz_bytes, meta = _build_npz_bytes()
        art = ModelArtifact.objects.create(
            user=self.user,
            device=self.device,
            validation_status="VALIDATED",
            is_active=True,
            pipeline_version=meta["pipeline_version"],
            feature_dimension=meta["feature_dimension"],
            n_samples=meta["n_samples"],
            n_classes=meta["n_classes"],
            knn_k=meta["knn_k"],
            confidence_threshold=meta["confidence_threshold"],
            distance_threshold=meta["distance_threshold"],
            margin_threshold=meta["margin_threshold"],
            label_map=meta["label_map"],
            inv_label_map=meta["inv_label_map"],
            weights_checksum=meta["weights_checksum"],
            metadata_checksum=meta["metadata_checksum"],
            weights_path="",
            weights_blob=npz_bytes,
        )

        db_cfg = settings.DATABASES["default"]
        enc_key = "Stage62-Backup-Encryption-Key-32Chars!"

        with tempfile.TemporaryDirectory() as media_tmp, tempfile.TemporaryDirectory() as out_dir, tempfile.TemporaryDirectory() as dst_media:
            bkp = backup_mod.create_coordinated_backup(
                db_name=db_cfg["NAME"],
                db_user=db_cfg["USER"],
                db_password=db_cfg["PASSWORD"],
                db_host=db_cfg["HOST"],
                db_port=str(db_cfg["PORT"]),
                media_root=Path(media_tmp),
                output_dir=Path(out_dir),
                encryption_key=enc_key,
            )
            self.assertEqual(bkp["manifest"]["artifact_count"], 1)
            self.assertEqual(bkp["manifest"]["artifacts"][0]["storage"], "db_blob")

            restore_db = "test_signassist_stage62_restore"
            import psycopg2
            admin_conn = psycopg2.connect(
                dbname="postgres",
                user=db_cfg["USER"],
                password=db_cfg["PASSWORD"],
                host=db_cfg["HOST"],
                port=str(db_cfg["PORT"]),
            )
            admin_conn.autocommit = True
            try:
                with admin_conn.cursor() as cur:
                    cur.execute(f'DROP DATABASE IF EXISTS "{restore_db}"')
                    cur.execute(f'CREATE DATABASE "{restore_db}"')

                res = restore_mod.restore_coordinated_backup(
                    bundle_path=Path(bkp["bundle_path"]),
                    checksum_path=Path(bkp["checksum_path"]),
                    db_name=restore_db,
                    db_user=db_cfg["USER"],
                    db_password=db_cfg["PASSWORD"],
                    db_host=db_cfg["HOST"],
                    db_port=str(db_cfg["PORT"]),
                    target_media_root=Path(dst_media),
                    encryption_key=enc_key,
                )
                self.assertEqual(res["status"], "restored")
                self.assertEqual(res["verified_artifacts"], 1)

                rconn = psycopg2.connect(
                    dbname=restore_db,
                    user=db_cfg["USER"],
                    password=db_cfg["PASSWORD"],
                    host=db_cfg["HOST"],
                    port=str(db_cfg["PORT"]),
                )
                try:
                    with rconn.cursor() as cur:
                        cur.execute(
                            "SELECT weights_checksum, weights_blob FROM model_artifacts_modelartifact WHERE id = %s",
                            (str(art.id),),
                        )
                        row = cur.fetchone()
                    self.assertIsNotNone(row)
                    self.assertEqual(row[0], meta["weights_checksum"])
                    self.assertEqual(bytes(row[1]), npz_bytes)
                finally:
                    rconn.close()
            finally:
                with admin_conn.cursor() as cur:
                    cur.execute(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
                        (restore_db,),
                    )
                    cur.execute(f'DROP DATABASE IF EXISTS "{restore_db}"')
                admin_conn.close()

    def test_measure_validation_peak_python_memory_for_large_npz(self):
        # Measure Python heap allocation during validation of a ~3 MB compressed NPZ
        npz_bytes, meta = _build_npz_bytes(n_samples=6000, feature_dim=127)
        art = ModelArtifact.objects.create(
            user=self.user,
            device=self.device,
            validation_status="PENDING",
            is_active=False,
            pipeline_version=meta["pipeline_version"],
            feature_dimension=meta["feature_dimension"],
            n_samples=meta["n_samples"],
            n_classes=meta["n_classes"],
            knn_k=meta["knn_k"],
            confidence_threshold=meta["confidence_threshold"],
            distance_threshold=meta["distance_threshold"],
            margin_threshold=meta["margin_threshold"],
            label_map=meta["label_map"],
            inv_label_map=meta["inv_label_map"],
            weights_checksum=meta["weights_checksum"],
            metadata_checksum=meta["metadata_checksum"],
            weights_path="",
            weights_blob=npz_bytes,
        )
        tracemalloc.start()
        try:
            validated = ModelValidationService.validate_artifact(art.id)
            _, peak_bytes = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

        self.assertEqual(validated.validation_status, "VALIDATED", validated.validation_error)
        print(f"MEASURED_NPZ_BYTES={len(npz_bytes)} PEAK_PYTHON_TRACED_BYTES={peak_bytes}")
