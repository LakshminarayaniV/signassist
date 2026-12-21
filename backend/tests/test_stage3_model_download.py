import hashlib
import io
import json
import os
import shutil
import tempfile
import uuid

import numpy as np
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken
from sklearn.neighbors import KNeighborsClassifier

from devices.models import Device
from model_artifacts.models import ModelArtifact
from model_artifacts.services import ModelActivationService, ModelValidationService

User = get_user_model()


class ModelArtifactDownloadTests(APITestCase):
    """
    Security and functional tests for GET /api/v1/model-artifacts/<pk>/download/.
    """

    def setUp(self):
        self.media_dir = tempfile.mkdtemp(prefix="signassist_dl_media_")
        self._override = override_settings(MEDIA_ROOT=self.media_dir)
        self._override.enable()

        self.user1 = User.objects.create_user(
            email="dl_user1@signassist.local",
            password="StrongPassword123!",
            display_name="Download User One",
        )
        self.user2 = User.objects.create_user(
            email="dl_user2@signassist.local",
            password="StrongPassword123!",
            display_name="Download User Two",
        )
        self.token1 = str(RefreshToken.for_user(self.user1).access_token)
        self.token2 = str(RefreshToken.for_user(self.user2).access_token)
        self.auth1 = {"HTTP_AUTHORIZATION": f"Bearer {self.token1}"}
        self.auth2 = {"HTTP_AUTHORIZATION": f"Bearer {self.token2}"}

        self.device1 = Device.objects.create(
            user=self.user1,
            device_name="DL Desktop 1",
            device_type="desktop",
            secret_hash="a" * 64,
            is_active=True,
        )
        self.device2 = Device.objects.create(
            user=self.user2,
            device_name="DL Desktop 2",
            device_type="desktop",
            secret_hash="b" * 64,
            is_active=True,
        )

    def tearDown(self):
        self._override.disable()
        if os.path.exists(self.media_dir):
            shutil.rmtree(self.media_dir, ignore_errors=True)

    def _build_npz_and_meta(self, n_samples=24, n_classes=3, knn_k=3):
        rng = np.random.RandomState(7)
        X = rng.randn(n_samples, 127).astype(np.float32)
        y = np.array([i % n_classes for i in range(n_samples)], dtype=np.int32)
        buf = io.BytesIO()
        np.savez(buf, X=X, y=y)
        npz_bytes = buf.getvalue()

        meta = {
            "pipeline_version": "v1-127d",
            "feature_dimension": 127,
            "n_samples": n_samples,
            "n_classes": n_classes,
            "knn_k": knn_k,
            "knn_weights": "distance",
            "knn_metric": "euclidean",
            "confidence_threshold": 0.80,
            "distance_threshold": 0.55,
            "margin_threshold": 0.15,
            "label_map": {f"gesture_{c}": c for c in range(n_classes)},
            "inv_label_map": {str(c): f"gesture_{c}" for c in range(n_classes)},
        }
        canonical_meta = json.dumps(meta, sort_keys=True, separators=(",", ":"))
        return X, y, npz_bytes, meta, hashlib.sha256(npz_bytes).hexdigest(), hashlib.sha256(canonical_meta.encode("utf-8")).hexdigest()

    def _create_artifact(
        self,
        user=None,
        device=None,
        validation_status="VALIDATED",
        is_active=True,
        write_to_user_dir=True,
        custom_weights_path=None,
        override_bytes=None,
    ):
        user = user or self.user1
        device = device if device is not None else self.device1
        X, y, npz_bytes, meta, w_hash, m_hash = self._build_npz_and_meta()
        artifact = ModelArtifact.objects.create(
            user=user,
            device=device,
            trained_on_device_name=device.device_name if device else "Removed",
            trained_on_device_uuid=device.id if device else uuid.uuid4(),
            validation_status=validation_status,
            is_active=is_active,
            pipeline_version=meta["pipeline_version"],
            feature_dimension=meta["feature_dimension"],
            n_samples=meta["n_samples"],
            n_classes=meta["n_classes"],
            knn_k=meta["knn_k"],
            knn_weights=meta["knn_weights"],
            knn_metric=meta["knn_metric"],
            confidence_threshold=meta["confidence_threshold"],
            distance_threshold=meta["distance_threshold"],
            margin_threshold=meta["margin_threshold"],
            label_map=meta["label_map"],
            inv_label_map=meta["inv_label_map"],
            weights_checksum=w_hash,
            metadata_checksum=m_hash,
        )
        if write_to_user_dir:
            user_dir = os.path.join(self.media_dir, "artifacts", f"user_{user.id}")
            os.makedirs(user_dir, exist_ok=True)
            file_path = os.path.join(user_dir, f"{artifact.id}.npz")
            with open(file_path, "wb") as fh:
                fh.write(override_bytes if override_bytes is not None else npz_bytes)
            artifact.weights_path = file_path
        elif custom_weights_path is not None:
            artifact.weights_path = custom_weights_path
        artifact.save(update_fields=["weights_path"])
        return artifact, X, y, npz_bytes

    def _download_url(self, pk):
        return reverse("model_artifacts:model-artifact-download", kwargs={"pk": str(pk)})

    def test_download_active_validated_artifact_success_and_parity(self):
        artifact, X, y, expected_bytes = self._create_artifact(
            user=self.user1, device=self.device1, validation_status="VALIDATED", is_active=True
        )
        res = self.client.get(self._download_url(artifact.id), **self.auth1)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res["Content-Type"], "application/octet-stream")
        self.assertEqual(res["Content-Disposition"], f'attachment; filename="{artifact.id}.npz"')
        self.assertEqual(res["X-Content-Type-Options"], "nosniff")
        self.assertEqual(res["Cache-Control"], "no-store")
        self.assertEqual(res["X-Artifact-Id"], str(artifact.id))
        self.assertEqual(res["X-Weights-Checksum"], artifact.weights_checksum)
        self.assertEqual(res["X-Metadata-Checksum"], artifact.metadata_checksum)

        downloaded = res.content
        self.assertEqual(downloaded, expected_bytes)
        self.assertEqual(hashlib.sha256(downloaded).hexdigest(), artifact.weights_checksum)

        # Safe NPZ load with allow_pickle=False & KNN parity
        with np.load(io.BytesIO(downloaded), allow_pickle=False) as data:
            X_dl = data["X"]
            y_dl = data["y"]
        np.testing.assert_array_equal(X_dl, X)
        np.testing.assert_array_equal(y_dl, y)
        clf = KNeighborsClassifier(n_neighbors=3, weights="distance", metric="euclidean")
        clf.fit(X_dl, y_dl)
        self.assertEqual(len(clf.predict(X[:5])), 5)

    def test_end_to_end_upload_validate_activate_download(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        X, y, npz_bytes, meta, w_hash, m_hash = self._build_npz_and_meta()
        uploaded = SimpleUploadedFile("model.npz", npz_bytes, content_type="application/octet-stream")
        up_res = self.client.post(
            reverse("model_artifacts:model-artifact-upload"),
            {
                "device_id": str(self.device1.id),
                "weights_file": uploaded,
                "metadata_json": json.dumps(meta),
            },
            format="multipart",
            **self.auth1,
        )
        self.assertEqual(up_res.status_code, status.HTTP_202_ACCEPTED)
        art_id = up_res.data["id"]

        # Unvalidated/inactive upload cannot be downloaded yet
        self.assertEqual(self.client.get(self._download_url(art_id), **self.auth1).status_code, status.HTTP_400_BAD_REQUEST)

        ModelValidationService.validate_artifact(art_id)
        # Validated but still inactive -> 409 Conflict
        self.assertEqual(self.client.get(self._download_url(art_id), **self.auth1).status_code, status.HTTP_409_CONFLICT)

        ModelActivationService.activate_artifact(self.user1, art_id)
        dl_res = self.client.get(self._download_url(art_id), **self.auth1)
        self.assertEqual(dl_res.status_code, status.HTTP_200_OK)
        body = dl_res.content
        self.assertEqual(body, npz_bytes)

    def test_unauthenticated_and_cross_user_rejected(self):
        artifact, _, _, _ = self._create_artifact()
        url = self._download_url(artifact.id)
        self.assertEqual(self.client.get(url).status_code, status.HTTP_401_UNAUTHORIZED)
        cross_res = self.client.get(url, **self.auth2)
        self.assertEqual(cross_res.status_code, status.HTTP_404_NOT_FOUND)
        self.assertNotIn(self.media_dir, json.dumps(cross_res.data))

    def test_missing_and_malformed_uuid_rejected(self):
        self.assertEqual(self.client.get(self._download_url(uuid.uuid4()), **self.auth1).status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self.client.get(self._download_url("not-a-uuid"), **self.auth1).status_code, status.HTTP_404_NOT_FOUND)

    def test_invalid_validation_status_rejected(self):
        pending_art, _, _, _ = self._create_artifact(validation_status="PENDING", is_active=False)
        failed_art, _, _, _ = self._create_artifact(validation_status="FAILED", is_active=False)
        self.assertEqual(self.client.get(self._download_url(pending_art.id), **self.auth1).status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.client.get(self._download_url(failed_art.id), **self.auth1).status_code, status.HTTP_400_BAD_REQUEST)

    def test_inactive_artifact_rejected(self):
        inactive_art, _, _, _ = self._create_artifact(validation_status="VALIDATED", is_active=False)
        res = self.client.get(self._download_url(inactive_art.id), **self.auth1)
        self.assertEqual(res.status_code, status.HTTP_409_CONFLICT)

    def test_revoked_device_rejected(self):
        artifact, _, _, _ = self._create_artifact(validation_status="VALIDATED", is_active=True)
        self.device1.is_active = False
        self.device1.save(update_fields=["is_active"])
        res = self.client.get(self._download_url(artifact.id), **self.auth1)
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    def test_missing_file_on_disk_does_not_leak_path(self):
        artifact, _, _, _ = self._create_artifact(write_to_user_dir=False)
        expected_path = os.path.join(self.media_dir, "artifacts", f"user_{self.user1.id}", f"{artifact.id}.npz")
        artifact.weights_path = expected_path
        artifact.save(update_fields=["weights_path"])

        res = self.client.get(self._download_url(artifact.id), **self.auth1)
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)
        self.assertNotIn(self.media_dir, json.dumps(res.data))
        self.assertNotIn("weights_path", json.dumps(res.data))

    def test_path_traversal_and_arbitrary_file_blocked_without_path_leak(self):
        outside_secret = os.path.join(self.media_dir, "secret_config.txt")
        with open(outside_secret, "w", encoding="utf-8") as fh:
            fh.write("TOP_SECRET_VALUE")

        other_user_file = os.path.join(self.media_dir, "artifacts", f"user_{self.user2.id}", "evil.npz")
        os.makedirs(os.path.dirname(other_user_file), exist_ok=True)
        with open(other_user_file, "wb") as fh:
            fh.write(b"other-user-bytes")

        traversal_path = os.path.join(
            self.media_dir, "artifacts", f"user_{self.user1.id}", "..", "..", "secret_config.txt"
        )

        for bad_path in [outside_secret, other_user_file, traversal_path]:
            ModelArtifact.objects.filter(user=self.user1, is_active=True).update(is_active=False)
            art, _, _, _ = self._create_artifact(write_to_user_dir=False, custom_weights_path=bad_path)
            res = self.client.get(self._download_url(art.id), **self.auth1)
            self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN, f"Failed to block path: {bad_path}")
            body_text = json.dumps(res.data)
            self.assertNotIn(self.media_dir, body_text)
            self.assertNotIn("secret_config", body_text)

    def test_tampered_file_checksum_rejected(self):
        artifact, _, _, _ = self._create_artifact(override_bytes=b"tampered-not-matching-checksum")
        res = self.client.get(self._download_url(artifact.id), **self.auth1)
        self.assertEqual(res.status_code, status.HTTP_409_CONFLICT)

    def test_write_methods_not_allowed_on_download(self):
        artifact, _, _, _ = self._create_artifact()
        url = self._download_url(artifact.id)
        for method_fn in (self.client.post, self.client.put, self.client.patch, self.client.delete):
            res = method_fn(url, {}, format="json", **self.auth1)
            self.assertEqual(res.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
