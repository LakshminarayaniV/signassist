import hashlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import uuid
import zipfile
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.core.cache import caches
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.db import connection
from django.test import TransactionTestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import User
from config.settings import (
    DEV_FALLBACK_DEVICE_MASTER_KEY,
    build_caches,
    validate_production_secrets,
)
from devices.models import Device
from model_artifacts.models import ModelArtifact
from model_artifacts.snapshot_lock import backup_quiesce_lock


def _load_deploy_script(script_name: str):
    scripts_dir = Path(settings.BASE_DIR).parent / "deploy" / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    spec = importlib.util.spec_from_file_location(script_name, scripts_dir / f"{script_name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Stage53ProductionReadinessTests(TransactionTestCase):
    def setUp(self):
        self.client = APIClient()

    def test_validate_production_secrets_rejects_locmem_cache_and_weak_keys(self):
        strong_sk = "s" * 48
        strong_dmk = "d" * 48

        with self.assertRaises(ImproperlyConfigured):
            validate_production_secrets(
                debug=False,
                testing=False,
                secret_key=strong_sk,
                device_master_key=strong_dmk,
                allowed_hosts=["api.signassist.example"],
                caches={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
            )

        with self.assertRaises(ImproperlyConfigured):
            validate_production_secrets(
                debug=False,
                testing=False,
                secret_key=strong_sk,
                device_master_key=DEV_FALLBACK_DEVICE_MASTER_KEY,
                allowed_hosts=["api.signassist.example"],
                caches={"default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache"}},
            )

        # Passes when secrets, explicit host, and shared DatabaseCache are provided
        validate_production_secrets(
            debug=False,
            testing=False,
            secret_key=strong_sk,
            device_master_key=strong_dmk,
            allowed_hosts=["api.signassist.example"],
            caches={"default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache"}},
        )

        # build_caches selects shared DatabaseCache in production without Redis
        prod_caches = build_caches(debug=False, testing=False, redis_url="", cache_mode="")
        self.assertEqual(
            prod_caches["default"]["BACKEND"],
            "django.core.cache.backends.db.DatabaseCache",
        )

    def test_postgresql_serializable_isolation_and_connection_health_checks(self):
        db_cfg = settings.DATABASES["default"]
        self.assertTrue(db_cfg.get("CONN_HEALTH_CHECKS"))
        self.assertGreaterEqual(db_cfg.get("CONN_MAX_AGE", 0), 0)

        with connection.cursor() as cursor:
            cursor.execute("SHOW transaction_isolation")
            iso = cursor.fetchone()[0].strip().lower()
        self.assertEqual(iso, "serializable")

    def test_liveness_and_readiness_health_endpoints_and_no_secret_leakage(self):
        live = self.client.get("/api/v1/health/live/")
        self.assertEqual(live.status_code, status.HTTP_200_OK)
        self.assertEqual(live.data, {"status": "ok"})

        ready = self.client.get("/api/v1/health/ready/")
        self.assertEqual(ready.status_code, status.HTTP_200_OK)
        self.assertEqual(ready.data["status"], "ready")
        self.assertEqual(ready.data["checks"]["database"], "ok")
        self.assertEqual(ready.data["checks"]["cache"], "ok")
        self.assertEqual(ready.data["checks"]["media"], "ok")

        # Simulated DB failure returns 503 without exposing host, password, or exception details
        with patch("config.health.connection.cursor", side_effect=RuntimeError("db password=secret host=10.0.0.9")):
            unhealthy = self.client.get("/api/v1/health/ready/")
        self.assertEqual(unhealthy.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(unhealthy.data["status"], "unavailable")
        self.assertEqual(unhealthy.data["checks"]["database"], "error")
        serialized = json.dumps(unhealthy.data)
        self.assertNotIn("secret", serialized)
        self.assertNotIn("10.0.0.9", serialized)
        self.assertNotIn("RuntimeError", serialized)

    def test_database_cache_and_multi_worker_shared_rate_limiting(self):
        table_name = "signassist_stage53_test_cache"
        with connection.cursor() as cursor:
            cursor.execute(f"DROP TABLE IF EXISTS {table_name}")

        try:
            call_command("createcachetable", table_name, verbosity=0)
            shared_cache_cfg = {
                "default": {
                    "BACKEND": "django.core.cache.backends.db.DatabaseCache",
                    "LOCATION": table_name,
                }
            }
            with override_settings(CACHES=shared_cache_cfg):
                caches["default"].clear()
                # Verify two distinct cache wrappers (simulating separate Gunicorn workers)
                # share rate-limit state through PostgreSQL DatabaseCache.
                caches["default"].set("stage53:probe", "shared-val", timeout=30)
                self.assertEqual(caches["default"].get("stage53:probe"), "shared-val")

                worker_a = APIClient(REMOTE_ADDR="198.51.100.77")
                worker_b = APIClient(REMOTE_ADDR="198.51.100.77")

                # forgot_password limit is 5/hour: 3 via Worker A + 2 via Worker B -> 6th via Worker B is 429
                statuses_a = [
                    worker_a.post(
                        "/api/v1/accounts/forgot-password/",
                        {"email": "sharedthrottle@example.com"},
                        format="json",
                    ).status_code
                    for _ in range(3)
                ]
                statuses_b = [
                    worker_b.post(
                        "/api/v1/accounts/forgot-password/",
                        {"email": "sharedthrottle@example.com"},
                        format="json",
                    ).status_code
                    for _ in range(3)
                ]

                self.assertEqual(statuses_a, [200, 200, 200])
                self.assertEqual(statuses_b, [200, 200, 429])
        finally:
            with connection.cursor() as cursor:
                cursor.execute(f"DROP TABLE IF EXISTS {table_name}")

    def test_upload_blocked_with_503_during_coordinated_backup_quiesce(self):
        user = User.objects.create_user(
            email="quiesce@example.com",
            password="StrongPassword!2026",
            email_verified=True,
        )
        self.client.force_authenticate(user=user)
        with tempfile.TemporaryDirectory() as media_tmp:
            with override_settings(MEDIA_ROOT=Path(media_tmp)):
                with backup_quiesce_lock(Path(media_tmp)):
                    resp = self.client.post("/api/v1/model-artifacts/upload/", {}, format="multipart")
                    self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
                    self.assertEqual(resp.headers.get("Retry-After"), "5")

    def test_coordinated_encrypted_backup_and_verified_restore_e2e(self):
        backup_mod = _load_deploy_script("backup_coordinated")
        restore_mod = _load_deploy_script("restore_coordinated")

        user = User.objects.create_user(
            email="backupuser@example.com",
            password="StrongPassword!2026",
            email_verified=True,
        )
        device = Device.objects.create(
            user=user,
            device_name="Backup-Test-PC",
            device_type="desktop",
            secret_hash="a" * 64,
            is_active=True,
        )

        with tempfile.TemporaryDirectory() as src_media, tempfile.TemporaryDirectory() as out_dir, tempfile.TemporaryDirectory() as dst_media:
            src_media_path = Path(src_media)
            user_dir = src_media_path / "artifacts" / f"user_{user.id}"
            user_dir.mkdir(parents=True, exist_ok=True)

            # Decoy secret files that MUST be excluded from MEDIA_ROOT backup archive
            (src_media_path / ".env").write_text("SECRET_KEY=topsecret\n", encoding="utf-8")
            (src_media_path / "private.key").write_text("PRIVATE-KEY-MATERIAL\n", encoding="utf-8")

            npz_buf = io.BytesIO()
            with zipfile.ZipFile(npz_buf, "w") as zf:
                zf.writestr("X.npy", b"NUMPY_DATA")
                zf.writestr("y.npy", b"LABELS_DATA")
            npz_bytes = npz_buf.getvalue()
            weights_sha = hashlib.sha256(npz_bytes).hexdigest()

            art_id = uuid.uuid4()
            artifact_file = user_dir / f"{art_id}.npz"
            artifact_file.write_bytes(npz_bytes)

            ModelArtifact.objects.create(
                id=art_id,
                user=user,
                device=device,
                validation_status="VALIDATED",
                is_active=True,
                pipeline_version="v1-127d",
                feature_dimension=127,
                n_samples=20,
                n_classes=2,
                knn_k=3,
                confidence_threshold=0.8,
                distance_threshold=0.55,
                margin_threshold=0.15,
                label_map={"Wave": 0, "Fist": 1},
                inv_label_map={"0": "Wave", "1": "Fist"},
                weights_checksum=weights_sha,
                metadata_checksum="b" * 64,
                weights_path=str(artifact_file),
            )

            db_cfg = settings.DATABASES["default"]
            enc_key = "Stage53-Backup-Encryption-Key-32Chars!"

            backup_res = backup_mod.create_coordinated_backup(
                db_name=db_cfg["NAME"],
                db_user=db_cfg["USER"],
                db_password=db_cfg["PASSWORD"],
                db_host=db_cfg["HOST"],
                db_port=str(db_cfg["PORT"]),
                media_root=src_media_path,
                output_dir=Path(out_dir),
                encryption_key=enc_key,
            )

            enc_bundle = Path(backup_res["bundle_path"])
            checksum_file = Path(backup_res["checksum_path"])
            self.assertTrue(enc_bundle.is_file())
            self.assertTrue(checksum_file.is_file())
            self.assertEqual(backup_res["manifest"]["artifact_count"], 1)
            self.assertEqual(backup_res["manifest"]["archived_file_count"], 1)

            # Encrypted bundle must start with AEAD backup header SABKP01\x00 (not plaintext tar/json)
            raw_prefix = enc_bundle.read_bytes()[:8]
            self.assertEqual(raw_prefix, b"SABKP01\x00")

            # Wrong key must fail GCM tag verification
            with self.assertRaises(RuntimeError):
                restore_mod.restore_coordinated_backup(
                    bundle_path=enc_bundle,
                    checksum_path=checksum_file,
                    db_name=db_cfg["NAME"],
                    db_user=db_cfg["USER"],
                    db_password=db_cfg["PASSWORD"],
                    db_host=db_cfg["HOST"],
                    db_port=str(db_cfg["PORT"]),
                    target_media_root=Path(dst_media),
                    encryption_key="Wrong-Encryption-Key-32-Chars-XYZ!",
                )

            # Restore into an isolated scratch PostgreSQL database
            restore_db = "test_signassist_stage53_restore"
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

                restore_res = restore_mod.restore_coordinated_backup(
                    bundle_path=enc_bundle,
                    checksum_path=checksum_file,
                    db_name=restore_db,
                    db_user=db_cfg["USER"],
                    db_password=db_cfg["PASSWORD"],
                    db_host=db_cfg["HOST"],
                    db_port=str(db_cfg["PORT"]),
                    target_media_root=Path(dst_media),
                    encryption_key=enc_key,
                )

                self.assertEqual(restore_res["status"], "restored")
                self.assertEqual(restore_res["verified_artifacts"], 1)
                self.assertEqual(restore_res["db_artifact_count"], 1)

                restored_npz = Path(dst_media) / "artifacts" / f"user_{user.id}" / f"{art_id}.npz"
                self.assertTrue(restored_npz.is_file())
                self.assertEqual(hashlib.sha256(restored_npz.read_bytes()).hexdigest(), weights_sha)
                self.assertFalse((Path(dst_media) / ".env").exists())
                self.assertFalse((Path(dst_media) / "private.key").exists())

                # Verify tampered checksum rejects restore before decryption
                checksum_file.write_text("0" * 64 + "  tampered.tar.enc\n", encoding="utf-8")
                with self.assertRaises(RuntimeError):
                    restore_mod.restore_coordinated_backup(
                        bundle_path=enc_bundle,
                        checksum_path=checksum_file,
                        db_name=restore_db,
                        db_user=db_cfg["USER"],
                        db_password=db_cfg["PASSWORD"],
                        db_host=db_cfg["HOST"],
                        db_port=str(db_cfg["PORT"]),
                        target_media_root=Path(dst_media),
                        encryption_key=enc_key,
                    )
            finally:
                with admin_conn.cursor() as cur:
                    cur.execute(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
                        (restore_db,),
                    )
                    cur.execute(f'DROP DATABASE IF EXISTS "{restore_db}"')
                admin_conn.close()

    def test_frontend_source_and_dist_contain_no_backend_secrets(self):
        project_root = Path(settings.BASE_DIR).parent
        forbidden = [DEV_FALLBACK_DEVICE_MASTER_KEY, "DEVICE_MASTER_KEY", "SIGNASSIST_BKP_KEY"]
        for rel_dir in ("frontend/src", "frontend/dist"):
            target = project_root / rel_dir
            if not target.exists():
                continue
            for file_path in target.rglob("*"):
                if file_path.is_file() and file_path.suffix in (".js", ".jsx", ".ts", ".tsx", ".html", ".css"):
                    text = file_path.read_text(encoding="utf-8", errors="ignore")
                    for token in forbidden:
                        self.assertNotIn(token, text, f"Forbidden secret token '{token}' found in {file_path}")
