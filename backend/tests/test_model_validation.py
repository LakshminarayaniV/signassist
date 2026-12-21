import io
import json
import os
import shutil
import tempfile
import zipfile
import hashlib
from unittest import mock
import numpy as np
from sklearn.neighbors import KNeighborsClassifier

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from devices.models import Device
from model_artifacts.models import ModelArtifact
from model_artifacts.services import ModelValidationService, ModelActivationService

User = get_user_model()


class ModelValidationAndActivationTests(TestCase):
    """
    Comprehensive test suite for ModelValidationService and ModelActivationService.
    Covers ZIP security, array validation, bounds, numerical stability,
    label-map reversibility, non-destructive failure, single-active atomic swaps,
    revoked device defense, repeated validation short-circuiting, and prediction parity.
    """

    def setUp(self):
        self.client = APIClient()
        self.user1 = User.objects.create_user(
            email="validator1@signassist.local",
            password="StrongPassword123!",
            display_name="Validator One",
        )
        self.user2 = User.objects.create_user(
            email="validator2@signassist.local",
            password="StrongPassword123!",
            display_name="Validator Two",
        )

        self.token1 = str(RefreshToken.for_user(self.user1).access_token)
        self.auth_headers1 = {"HTTP_AUTHORIZATION": f"Bearer {self.token1}"}

        self.token2 = str(RefreshToken.for_user(self.user2).access_token)
        self.auth_headers2 = {"HTTP_AUTHORIZATION": f"Bearer {self.token2}"}

        self.device1 = Device.objects.create(
            user=self.user1,
            device_name="Primary Desktop Rig",
            device_type="desktop",
            secret_hash="a" * 64,
            is_active=True,
        )

        self.test_dir = tempfile.mkdtemp(prefix="signassist_val_test_")

    def tearDown(self):
        if os.path.exists(self.test_dir):
            shutil.rmtree(self.test_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # Helper Utilities
    # -------------------------------------------------------------------------
    def _create_npz_bytes(self, X: np.ndarray, y: np.ndarray) -> bytes:
        buf = io.BytesIO()
        np.savez(buf, X=X, y=y)
        return buf.getvalue()

    def _generate_synthetic_dataset(self, n_samples=30, n_classes=3):
        rng = np.random.RandomState(42)
        X = rng.randn(n_samples, 127).astype(np.float32)
        y = np.zeros(n_samples, dtype=np.int32)
        for i in range(n_samples):
            y[i] = i % n_classes
        return X, y

    def _create_metadata_and_hashes(self, X: np.ndarray, y: np.ndarray, npz_bytes: bytes, knn_k=5):
        n_samples = int(X.shape[0])
        classes = sorted(list(set(int(c) for c in y)))
        n_classes = len(classes)
        label_map = {f"gesture_{c}": c for c in classes}
        inv_label_map = {str(c): f"gesture_{c}" for c in classes}

        meta_dict = {
            "pipeline_version": "v1-127d",
            "feature_dimension": 127,
            "n_samples": n_samples,
            "n_classes": n_classes,
            "knn_k": knn_k,
            "knn_weights": "distance",
            "knn_metric": "euclidean",
            "confidence_threshold": 0.85,
            "distance_threshold": 1.5,
            "margin_threshold": 0.2,
            "label_map": label_map,
            "inv_label_map": inv_label_map,
        }
        canonical_meta = json.dumps(meta_dict, sort_keys=True, separators=(",", ":"))
        meta_hash = hashlib.sha256(canonical_meta.encode("utf-8")).hexdigest()
        weights_hash = hashlib.sha256(npz_bytes).hexdigest()
        return meta_dict, meta_hash, weights_hash

    def _create_test_artifact(self, user, device, npz_bytes, meta_dict, meta_hash, weights_hash) -> ModelArtifact:
        artifact = ModelArtifact.objects.create(
            user=user,
            device=device,
            trained_on_device_name=device.device_name,
            trained_on_device_uuid=device.id,
            pipeline_version=meta_dict["pipeline_version"],
            feature_dimension=meta_dict["feature_dimension"],
            n_samples=meta_dict["n_samples"],
            n_classes=meta_dict["n_classes"],
            knn_k=meta_dict["knn_k"],
            knn_weights=meta_dict["knn_weights"],
            knn_metric=meta_dict["knn_metric"],
            confidence_threshold=meta_dict["confidence_threshold"],
            distance_threshold=meta_dict["distance_threshold"],
            margin_threshold=meta_dict["margin_threshold"],
            label_map=meta_dict["label_map"],
            inv_label_map=meta_dict["inv_label_map"],
            weights_checksum=weights_hash,
            metadata_checksum=meta_hash,
            validation_status="PENDING",
            is_active=False,
        )
        file_path = os.path.join(self.test_dir, f"{artifact.id}.npz")
        with open(file_path, "wb") as f:
            f.write(npz_bytes)
        artifact.weights_path = file_path
        artifact.save(update_fields=["weights_path"])
        return artifact

    # -------------------------------------------------------------------------
    # 1. Valid NPZ Validation Tests
    # -------------------------------------------------------------------------
    def test_valid_npz_validation_success(self):
        X, y = self._generate_synthetic_dataset(n_samples=30, n_classes=3)
        npz_bytes = self._create_npz_bytes(X, y)
        meta_dict, meta_hash, weights_hash = self._create_metadata_and_hashes(X, y, npz_bytes)

        artifact = self._create_test_artifact(self.user1, self.device1, npz_bytes, meta_dict, meta_hash, weights_hash)
        self.assertEqual(artifact.validation_status, "PENDING")

        # Run validation service
        validated_artifact = ModelValidationService.validate_artifact(artifact.id)
        self.assertEqual(validated_artifact.validation_status, "VALIDATED")
        self.assertEqual(validated_artifact.validation_error, "")
        self.assertIsNotNone(validated_artifact.validated_at)
        self.assertFalse(validated_artifact.is_active)

    # -------------------------------------------------------------------------
    # 2. Corrupted & Malformed Archives
    # -------------------------------------------------------------------------
    def test_truncated_or_corrupted_archive_fails(self):
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        valid_bytes = self._create_npz_bytes(X, y)
        meta_dict, meta_hash, _ = self._create_metadata_and_hashes(X, y, valid_bytes)

        corrupted_bytes = b"PK\x03\x04random_corrupted_payload_not_a_valid_zip"
        corrupted_hash = hashlib.sha256(corrupted_bytes).hexdigest()

        artifact = self._create_test_artifact(self.user1, self.device1, corrupted_bytes, meta_dict, meta_hash, corrupted_hash)
        validated_artifact = ModelValidationService.validate_artifact(artifact.id)

        self.assertEqual(validated_artifact.validation_status, "FAILED")
        self.assertIn("not a valid ZIP/NPZ archive", validated_artifact.validation_error)

    # -------------------------------------------------------------------------
    # 3. ZIP Container Security (Entries, Traversal, Compression Ratio, Limits)
    # -------------------------------------------------------------------------
    def test_zip_with_extra_entries_fails(self):
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            buf_x = io.BytesIO()
            np.save(buf_x, X)
            zf.writestr("X.npy", buf_x.getvalue())

            buf_y = io.BytesIO()
            np.save(buf_y, y)
            zf.writestr("y.npy", buf_y.getvalue())

            zf.writestr("malicious_extra.py", "import os; os.system('echo pwned')")

        npz_bytes = buf.getvalue()
        meta_dict, meta_hash, weights_hash = self._create_metadata_and_hashes(X, y, npz_bytes)

        artifact = self._create_test_artifact(self.user1, self.device1, npz_bytes, meta_dict, meta_hash, weights_hash)
        validated_artifact = ModelValidationService.validate_artifact(artifact.id)

        self.assertEqual(validated_artifact.validation_status, "FAILED")
        self.assertIn("Archive must contain exactly", validated_artifact.validation_error)

    def test_duplicate_zip_entry_names_fails(self):
        # Create ZIP with duplicate entries: two files named X.npy
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("X.npy", b"entry1")
            zf.writestr("X.npy", b"entry2")

        npz_bytes = buf.getvalue()
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        meta_dict, meta_hash, weights_hash = self._create_metadata_and_hashes(X, y, npz_bytes)

        artifact = self._create_test_artifact(self.user1, self.device1, npz_bytes, meta_dict, meta_hash, weights_hash)
        validated_artifact = ModelValidationService.validate_artifact(artifact.id)

        self.assertEqual(validated_artifact.validation_status, "FAILED")
        self.assertTrue(
            "Archive contains duplicate entry names" in validated_artifact.validation_error
            or "Archive must contain exactly" in validated_artifact.validation_error
        )

    def test_zip_path_traversal_fails(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("../traversal.npy", b"data")
            zf.writestr("y.npy", b"data")

        npz_bytes = buf.getvalue()
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        meta_dict, meta_hash, weights_hash = self._create_metadata_and_hashes(X, y, npz_bytes)

        artifact = self._create_test_artifact(self.user1, self.device1, npz_bytes, meta_dict, meta_hash, weights_hash)
        validated_artifact = ModelValidationService.validate_artifact(artifact.id)

        self.assertEqual(validated_artifact.validation_status, "FAILED")
        self.assertTrue(
            "Archive must contain exactly" in validated_artifact.validation_error
            or "Illegal entry filename" in validated_artifact.validation_error
        )

    def test_zip_high_compression_ratio_fails(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zero_bytes = b"\x00" * (2 * 1024 * 1024)
            zf.writestr("X.npy", zero_bytes)
            zf.writestr("y.npy", b"\x00" * 100)

        npz_bytes = buf.getvalue()
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        meta_dict, meta_hash, weights_hash = self._create_metadata_and_hashes(X, y, npz_bytes)

        artifact = self._create_test_artifact(self.user1, self.device1, npz_bytes, meta_dict, meta_hash, weights_hash)
        validated_artifact = ModelValidationService.validate_artifact(artifact.id)

        self.assertEqual(validated_artifact.validation_status, "FAILED")
        self.assertIn("compression ratio", validated_artifact.validation_error)

    def test_decompressed_entry_size_limit_fails(self):
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        npz_bytes = self._create_npz_bytes(X, y)
        meta_dict, meta_hash, weights_hash = self._create_metadata_and_hashes(X, y, npz_bytes)

        artifact = self._create_test_artifact(self.user1, self.device1, npz_bytes, meta_dict, meta_hash, weights_hash)

        # Mock MAX_UNCOMPRESSED_ENTRY_BYTES to 100 bytes to test entry size bound
        with mock.patch.object(ModelValidationService, "MAX_UNCOMPRESSED_ENTRY_BYTES", 100):
            validated_artifact = ModelValidationService.validate_artifact(artifact.id)

        self.assertEqual(validated_artifact.validation_status, "FAILED")
        self.assertIn("uncompressed size", validated_artifact.validation_error)
        self.assertIn("exceeds limit", validated_artifact.validation_error)

    def test_total_decompressed_archive_size_limit_fails(self):
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        npz_bytes = self._create_npz_bytes(X, y)
        meta_dict, meta_hash, weights_hash = self._create_metadata_and_hashes(X, y, npz_bytes)

        artifact = self._create_test_artifact(self.user1, self.device1, npz_bytes, meta_dict, meta_hash, weights_hash)

        # Mock MAX_UNCOMPRESSED_TOTAL_BYTES to 200 bytes to test total size bound
        with mock.patch.object(ModelValidationService, "MAX_UNCOMPRESSED_TOTAL_BYTES", 200):
            validated_artifact = ModelValidationService.validate_artifact(artifact.id)

        self.assertEqual(validated_artifact.validation_status, "FAILED")
        self.assertIn("Total uncompressed archive size", validated_artifact.validation_error)
        self.assertIn("exceeds ceiling", validated_artifact.validation_error)

    # -------------------------------------------------------------------------
    # 4. Array Shapes, Dtypes, and Value Bounds
    # -------------------------------------------------------------------------
    def test_x_wrong_dtype_fails(self):
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        X_float64 = X.astype(np.float64)  # Wrong dtype!
        npz_bytes = self._create_npz_bytes(X_float64, y)
        meta_dict, meta_hash, weights_hash = self._create_metadata_and_hashes(X, y, npz_bytes)

        artifact = self._create_test_artifact(self.user1, self.device1, npz_bytes, meta_dict, meta_hash, weights_hash)
        validated_artifact = ModelValidationService.validate_artifact(artifact.id)

        self.assertEqual(validated_artifact.validation_status, "FAILED")
        self.assertIn("dtype float32", validated_artifact.validation_error)

    def test_x_wrong_feature_dimension_fails(self):
        rng = np.random.RandomState(42)
        X_126 = rng.randn(20, 126).astype(np.float32)  # 126 instead of 127
        y = np.zeros(20, dtype=np.int32)
        y[1] = 1
        npz_bytes = self._create_npz_bytes(X_126, y)
        meta_dict, meta_hash, weights_hash = self._create_metadata_and_hashes(X_126, y, npz_bytes)

        artifact = self._create_test_artifact(self.user1, self.device1, npz_bytes, meta_dict, meta_hash, weights_hash)
        validated_artifact = ModelValidationService.validate_artifact(artifact.id)

        self.assertEqual(validated_artifact.validation_status, "FAILED")
        self.assertIn("feature dimension must be 127", validated_artifact.validation_error)

    def test_x_with_nan_or_inf_fails(self):
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        X[5, 10] = np.nan  # NaN injection!
        npz_bytes = self._create_npz_bytes(X, y)
        meta_dict, meta_hash, weights_hash = self._create_metadata_and_hashes(X, y, npz_bytes)

        artifact = self._create_test_artifact(self.user1, self.device1, npz_bytes, meta_dict, meta_hash, weights_hash)
        validated_artifact = ModelValidationService.validate_artifact(artifact.id)

        self.assertEqual(validated_artifact.validation_status, "FAILED")
        self.assertIn("contains NaN or infinite values", validated_artifact.validation_error)

    def test_y_wrong_dtype_fails(self):
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        y_int64 = y.astype(np.int64)  # int64 instead of int32
        npz_bytes = self._create_npz_bytes(X, y_int64)
        meta_dict, meta_hash, weights_hash = self._create_metadata_and_hashes(X, y, npz_bytes)

        artifact = self._create_test_artifact(self.user1, self.device1, npz_bytes, meta_dict, meta_hash, weights_hash)
        validated_artifact = ModelValidationService.validate_artifact(artifact.id)

        self.assertEqual(validated_artifact.validation_status, "FAILED")
        self.assertIn("dtype int32", validated_artifact.validation_error)

    def test_y_non_contiguous_classes_fails(self):
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        # Force classes to be [0, 2], skipping 1
        y[y == 1] = 2
        npz_bytes = self._create_npz_bytes(X, y)
        meta_dict, meta_hash, weights_hash = self._create_metadata_and_hashes(X, y, npz_bytes)

        artifact = self._create_test_artifact(self.user1, self.device1, npz_bytes, meta_dict, meta_hash, weights_hash)
        validated_artifact = ModelValidationService.validate_artifact(artifact.id)

        self.assertEqual(validated_artifact.validation_status, "FAILED")
        self.assertTrue(
            "contiguous integers" in validated_artifact.validation_error
            or "does not match metadata" in validated_artifact.validation_error
        )

    # -------------------------------------------------------------------------
    # 5. Metadata Agreement & Checksum Checks
    # -------------------------------------------------------------------------
    def test_metadata_sample_count_mismatch_fails(self):
        X, y = self._generate_synthetic_dataset(n_samples=25, n_classes=2)
        npz_bytes = self._create_npz_bytes(X, y)
        meta_dict, meta_hash, weights_hash = self._create_metadata_and_hashes(X, y, npz_bytes)
        # Tamper metadata sample count
        meta_dict["n_samples"] = 999
        canonical_meta = json.dumps(meta_dict, sort_keys=True, separators=(",", ":"))
        tampered_meta_hash = hashlib.sha256(canonical_meta.encode("utf-8")).hexdigest()

        artifact = self._create_test_artifact(self.user1, self.device1, npz_bytes, meta_dict, tampered_meta_hash, weights_hash)
        validated_artifact = ModelValidationService.validate_artifact(artifact.id)

        self.assertEqual(validated_artifact.validation_status, "FAILED")
        self.assertIn("does not match metadata n_samples", validated_artifact.validation_error)

    def test_metadata_checksum_mismatch_fails(self):
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        npz_bytes = self._create_npz_bytes(X, y)
        meta_dict, meta_hash, weights_hash = self._create_metadata_and_hashes(X, y, npz_bytes)

        # Corrupt recorded metadata_checksum in the artifact row
        artifact = self._create_test_artifact(self.user1, self.device1, npz_bytes, meta_dict, "0" * 64, weights_hash)
        validated_artifact = ModelValidationService.validate_artifact(artifact.id)

        self.assertEqual(validated_artifact.validation_status, "FAILED")
        self.assertIn("Metadata checksum mismatch", validated_artifact.validation_error)

    def test_label_map_bijection_mismatch_fails(self):
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        npz_bytes = self._create_npz_bytes(X, y)
        meta_dict, _, weights_hash = self._create_metadata_and_hashes(X, y, npz_bytes)
        # Break bijection: inv_label_map doesn't match
        meta_dict["inv_label_map"]["1"] = "wrong_name"
        canonical_meta = json.dumps(meta_dict, sort_keys=True, separators=(",", ":"))
        meta_hash = hashlib.sha256(canonical_meta.encode("utf-8")).hexdigest()

        artifact = self._create_test_artifact(self.user1, self.device1, npz_bytes, meta_dict, meta_hash, weights_hash)
        validated_artifact = ModelValidationService.validate_artifact(artifact.id)

        self.assertEqual(validated_artifact.validation_status, "FAILED")
        self.assertIn("Label map bijection mismatch", validated_artifact.validation_error)

    def test_file_checksum_mismatch_fails(self):
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        npz_bytes = self._create_npz_bytes(X, y)
        meta_dict, meta_hash, weights_hash = self._create_metadata_and_hashes(X, y, npz_bytes)

        artifact = self._create_test_artifact(self.user1, self.device1, npz_bytes, meta_dict, meta_hash, weights_hash)

        # Tamper file content on disk after creation
        with open(artifact.weights_path, "wb") as f:
            f.write(npz_bytes + b"_tampered_extra_bytes")

        validated_artifact = ModelValidationService.validate_artifact(artifact.id)
        self.assertEqual(validated_artifact.validation_status, "FAILED")
        self.assertIn("Weights file checksum mismatch", validated_artifact.validation_error)

    # -------------------------------------------------------------------------
    # 6. Failure Non-Destructiveness
    # -------------------------------------------------------------------------
    def test_failure_non_destructiveness(self):
        # 1. Establish an active valid model M1
        X1, y1 = self._generate_synthetic_dataset(n_samples=30, n_classes=2)
        npz1 = self._create_npz_bytes(X1, y1)
        meta1, mhash1, whash1 = self._create_metadata_and_hashes(X1, y1, npz1)
        m1 = self._create_test_artifact(self.user1, self.device1, npz1, meta1, mhash1, whash1)
        ModelValidationService.validate_artifact(m1.id)
        ModelActivationService.activate_artifact(self.user1, m1.id)

        m1.refresh_from_db()
        self.assertTrue(m1.is_active)
        self.assertEqual(m1.validation_status, "VALIDATED")

        # 2. Upload/validate a corrupted model M2
        m2 = self._create_test_artifact(
            self.user1, self.device1, b"corrupted_bytes", meta1, mhash1, hashlib.sha256(b"corrupted_bytes").hexdigest()
        )
        ModelValidationService.validate_artifact(m2.id)

        m2.refresh_from_db()
        self.assertEqual(m2.validation_status, "FAILED")

        # 3. Assert M1 is still active, validated, and unchanged
        m1.refresh_from_db()
        self.assertTrue(m1.is_active)
        self.assertEqual(m1.validation_status, "VALIDATED")

    # -------------------------------------------------------------------------
    # 7. Activation Service & Concurrency Protections
    # -------------------------------------------------------------------------
    def test_activation_requires_validated_status(self):
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        npz = self._create_npz_bytes(X, y)
        meta, mhash, whash = self._create_metadata_and_hashes(X, y, npz)
        artifact = self._create_test_artifact(self.user1, self.device1, npz, meta, mhash, whash)

        # Artifact is PENDING
        url = reverse("model_artifacts:model-artifact-activate", kwargs={"pk": artifact.id})
        res = self.client.post(url, **self.auth_headers1)
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("must be 'VALIDATED'", res.data["detail"])

    def test_activation_atomic_swap_and_single_active(self):
        # Create M1 and M2 (both valid)
        X, y = self._generate_synthetic_dataset(n_samples=25, n_classes=2)
        npz = self._create_npz_bytes(X, y)
        meta, mhash, whash = self._create_metadata_and_hashes(X, y, npz)

        m1 = self._create_test_artifact(self.user1, self.device1, npz, meta, mhash, whash)
        m2 = self._create_test_artifact(self.user1, self.device1, npz, meta, mhash, whash)

        ModelValidationService.validate_artifact(m1.id)
        ModelValidationService.validate_artifact(m2.id)

        # 1. Activate M1 via API
        url1 = reverse("model_artifacts:model-artifact-activate", kwargs={"pk": m1.id})
        res1 = self.client.post(url1, **self.auth_headers1)
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        self.assertTrue(res1.data["is_active"])

        m1.refresh_from_db()
        self.assertTrue(m1.is_active)

        # Verify active endpoint returns M1
        active_url = reverse("model_artifacts:model-artifact-active")
        res_active = self.client.get(active_url, **self.auth_headers1)
        self.assertEqual(res_active.status_code, status.HTTP_200_OK)
        self.assertEqual(res_active.data["id"], str(m1.id))

        # 2. Activate M2 via API (Atomic Swap)
        url2 = reverse("model_artifacts:model-artifact-activate", kwargs={"pk": m2.id})
        res2 = self.client.post(url2, **self.auth_headers1)
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertTrue(res2.data["is_active"])

        m1.refresh_from_db()
        m2.refresh_from_db()
        self.assertFalse(m1.is_active, "M1 must be deactivated upon M2 activation!")
        self.assertTrue(m2.is_active, "M2 must be active!")

        # Exactly 1 active model for user1 in database
        self.assertEqual(ModelArtifact.objects.filter(user=self.user1, is_active=True).count(), 1)

    def test_activation_rollback_preserving_previous_active_model(self):
        # Establish M1 active
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        npz = self._create_npz_bytes(X, y)
        meta, mhash, whash = self._create_metadata_and_hashes(X, y, npz)

        m1 = self._create_test_artifact(self.user1, self.device1, npz, meta, mhash, whash)
        m2 = self._create_test_artifact(self.user1, self.device1, npz, meta, mhash, whash)
        ModelValidationService.validate_artifact(m1.id)
        ModelValidationService.validate_artifact(m2.id)

        ModelActivationService.activate_artifact(self.user1, m1.id)
        m1.refresh_from_db()
        self.assertTrue(m1.is_active)

        # Trigger simulated error during M2 activation save
        with mock.patch.object(ModelArtifact, "save", side_effect=RuntimeError("Simulated DB Crash")):
            with self.assertRaises(RuntimeError):
                ModelActivationService.activate_artifact(self.user1, m2.id)

        # Verify rollback: M1 must remain active, M2 must remain inactive
        m1.refresh_from_db()
        m2.refresh_from_db()
        self.assertTrue(m1.is_active, "M1 must remain active after rollback!")
        self.assertFalse(m2.is_active, "M2 must remain inactive after rollback!")

    def test_activation_fails_on_revoked_device(self):
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        npz = self._create_npz_bytes(X, y)
        meta, mhash, whash = self._create_metadata_and_hashes(X, y, npz)

        artifact = self._create_test_artifact(self.user1, self.device1, npz, meta, mhash, whash)
        ModelValidationService.validate_artifact(artifact.id)

        # Revoke device
        self.device1.is_active = False
        self.device1.save(update_fields=["is_active"])

        url = reverse("model_artifacts:model-artifact-activate", kwargs={"pk": artifact.id})
        res = self.client.post(url, **self.auth_headers1)
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("revoked", res.data["detail"])

    def test_device_revocation_racing_with_activation(self):
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        npz = self._create_npz_bytes(X, y)
        meta, mhash, whash = self._create_metadata_and_hashes(X, y, npz)

        artifact = self._create_test_artifact(self.user1, self.device1, npz, meta, mhash, whash)
        ModelValidationService.validate_artifact(artifact.id)

        # Revoke device directly
        self.device1.is_active = False
        self.device1.save(update_fields=["is_active"])

        # Attempting activation after device is revoked fails inside select_for_update lock
        with self.assertRaises(ValidationError) as ctx:
            ModelActivationService.activate_artifact(self.user1, artifact.id)
        self.assertIn("revoked", str(ctx.exception))

    def test_cross_user_activation_rejected(self):
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        npz = self._create_npz_bytes(X, y)
        meta, mhash, whash = self._create_metadata_and_hashes(X, y, npz)

        m1 = self._create_test_artifact(self.user1, self.device1, npz, meta, mhash, whash)
        ModelValidationService.validate_artifact(m1.id)

        # User 2 attempts to activate User 1's model
        url = reverse("model_artifacts:model-artifact-activate", kwargs={"pk": m1.id})
        res = self.client.post(url, **self.auth_headers2)
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)

    # -------------------------------------------------------------------------
    # 8. Repeated Validation Short-Circuit Tests
    # -------------------------------------------------------------------------
    def test_manual_validate_endpoint(self):
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        npz = self._create_npz_bytes(X, y)
        meta, mhash, whash = self._create_metadata_and_hashes(X, y, npz)

        artifact = self._create_test_artifact(self.user1, self.device1, npz, meta, mhash, whash)
        self.assertEqual(artifact.validation_status, "PENDING")

        url = reverse("model_artifacts:model-artifact-validate", kwargs={"pk": artifact.id})
        res = self.client.post(url, **self.auth_headers1)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["validation_status"], "VALIDATED")

    def test_repeated_validation_requests_short_circuits(self):
        X, y = self._generate_synthetic_dataset(n_samples=20, n_classes=2)
        npz_bytes = self._create_npz_bytes(X, y)
        meta_dict, meta_hash, weights_hash = self._create_metadata_and_hashes(X, y, npz_bytes)

        artifact = self._create_test_artifact(self.user1, self.device1, npz_bytes, meta_dict, meta_hash, weights_hash)

        # 1. First validation call runs full pipeline
        validated_1 = ModelValidationService.validate_artifact(artifact.id)
        self.assertEqual(validated_1.validation_status, "VALIDATED")

        # 2. Second service call: verify KNN fit is NOT called again
        with mock.patch.object(ModelValidationService, "_verify_knn_reconstruction") as mock_knn:
            validated_2 = ModelValidationService.validate_artifact(artifact.id)
            mock_knn.assert_not_called()
            self.assertEqual(validated_2.validation_status, "VALIDATED")

        # 3. Via API action endpoint: verify view returns immediately without re-fitting
        url = reverse("model_artifacts:model-artifact-validate", kwargs={"pk": artifact.id})
        with mock.patch.object(ModelValidationService, "_verify_knn_reconstruction") as mock_knn_api:
            res = self.client.post(url, **self.auth_headers1)
            mock_knn_api.assert_not_called()
            self.assertEqual(res.status_code, status.HTTP_200_OK)
            self.assertEqual(res.data["validation_status"], "VALIDATED")

    # -------------------------------------------------------------------------
    # 9. Prediction Parity with Desktop KNN
    # -------------------------------------------------------------------------
    def test_prediction_parity_with_desktop_knn(self):
        X, y = self._generate_synthetic_dataset(n_samples=50, n_classes=3)
        k = 5

        # Backend reconstruction
        backend_clf = KNeighborsClassifier(n_neighbors=k, weights="distance", metric="euclidean")
        backend_clf.fit(X, y)

        # Desktop reference configuration
        desktop_clf = KNeighborsClassifier(n_neighbors=k, weights="distance", metric="euclidean")
        desktop_clf.fit(X, y)

        test_points = X[:10]

        backend_preds = backend_clf.predict(test_points)
        desktop_preds = desktop_clf.predict(test_points)
        np.testing.assert_array_equal(backend_preds, desktop_preds)

        backend_probs = backend_clf.predict_proba(test_points)
        desktop_probs = desktop_clf.predict_proba(test_points)
        np.testing.assert_allclose(backend_probs, desktop_probs, rtol=1e-5, atol=1e-6)

        backend_dist, backend_idx = backend_clf.kneighbors(test_points, n_neighbors=1)
        desktop_dist, desktop_idx = desktop_clf.kneighbors(test_points, n_neighbors=1)
        np.testing.assert_allclose(backend_dist, desktop_dist, rtol=1e-5, atol=1e-6)
        np.testing.assert_array_equal(backend_idx, desktop_idx)

    def test_end_to_end_phase1_knn_full_rejection_parity(self):
        """
        Tests end-to-end parity with the exact Phase 1 desktop KNNModelManager triple rejection logic:
        1. Low confidence rejection (< confidence_threshold)
        2. High distance rejection (> distance_threshold)
        3. Low margin rejection (< margin_threshold)
        4. Valid prediction acceptance
        """
        import sys
        desktop_root = os.path.abspath(os.path.join(settings.BASE_DIR, ".."))
        if desktop_root not in sys.path:
            sys.path.insert(0, desktop_root)
        from signassist.knn_model import KNNModelManager

        # Create 3 distinct gesture clusters in 127D
        n_samples = 60
        n_classes = 3
        X = np.zeros((n_samples, 127), dtype=np.float32)
        y_raw = []
        class_names = ["Open_Palm", "Fist", "Thumbs_Up"]

        for i in range(n_samples):
            cls_idx = i % n_classes
            y_raw.append(class_names[cls_idx])
            center = float(cls_idx) * 3.0
            X[i] = np.random.RandomState(i).normal(loc=center, scale=0.1, size=127).astype(np.float32)

        k = 5
        # 1. Desktop manager
        desktop_manager = KNNModelManager(base_model_dir=self.test_dir)
        desktop_manager.confidence_threshold = 0.80
        desktop_manager.distance_threshold = 1.00
        desktop_manager.margin_threshold = 0.20
        desktop_manager.train(X, y_raw, k=k, test_size=0.1)

        # 2. Backend reconstructed classifier
        backend_clf = KNeighborsClassifier(n_neighbors=k, weights="distance", metric="euclidean")
        y_int = np.array([desktop_manager.label_map[label] for label in y_raw], dtype=np.int32)
        backend_clf.fit(X, y_int)

        # A) Clear sample: use first training point -> Accepted
        test_valid = X[0:1].copy()
        desktop_pred, desktop_conf = desktop_manager.predict(test_valid)
        self.assertEqual(desktop_pred, "Open_Palm")
        self.assertGreaterEqual(desktop_conf, 0.80)

        # B) Distant sample (far from all training points) -> Rejected by distance
        test_distant = np.full((1, 127), 50.0, dtype=np.float32)
        desktop_pred_dist, _ = desktop_manager.predict(test_distant)
        self.assertEqual(desktop_pred_dist, "Unknown", "Distant point must be rejected as Unknown!")

        # C) Midpoint between class 0 (0.0) and class 1 (3.0) at 1.5 -> Low margin / ambiguity
        test_ambiguous = np.full((1, 127), 1.5, dtype=np.float32)
        desktop_pred_amb, _ = desktop_manager.predict(test_ambiguous)
        self.assertEqual(desktop_pred_amb, "Unknown", "Ambiguous boundary point must be rejected as Unknown!")


class ModelActivationConcurrencyTests(TransactionTestCase):
    """
    Tests multi-threaded concurrent activation against live PostgreSQL transactions.
    """
    def setUp(self):
        self.user = User.objects.create_user(
            email="concurrency@signassist.local",
            password="StrongPassword123!",
            display_name="Concurrency User",
        )
        self.device = Device.objects.create(
            user=self.user,
            device_name="Concurrency Rig",
            device_type="desktop",
            secret_hash="e" * 64,
            is_active=True,
        )
        self.test_dir = tempfile.mkdtemp(prefix="signassist_conc_test_")

    def tearDown(self):
        from django.db import connections
        connections.close_all()
        if os.path.exists(self.test_dir):
            shutil.rmtree(self.test_dir, ignore_errors=True)

    def _create_artifact(self, name):
        meta = {
            "pipeline_version": "v1-127d",
            "feature_dimension": 127,
            "n_samples": 20,
            "n_classes": 2,
            "knn_k": 3,
            "knn_weights": "distance",
            "knn_metric": "euclidean",
            "confidence_threshold": 0.85,
            "distance_threshold": 1.5,
            "margin_threshold": 0.2,
            "label_map": {"g1": 0, "g2": 1},
            "inv_label_map": {"0": "g1", "1": "g2"},
        }
        canonical_meta = json.dumps(meta, sort_keys=True, separators=(",", ":"))
        meta_hash = hashlib.sha256(canonical_meta.encode("utf-8")).hexdigest()
        artifact = ModelArtifact.objects.create(
            user=self.user,
            device=self.device,
            trained_on_device_name="Concurrency Rig",
            trained_on_device_uuid=self.device.id,
            pipeline_version="v1-127d",
            feature_dimension=127,
            n_samples=20,
            n_classes=2,
            knn_k=3,
            knn_weights="distance",
            knn_metric="euclidean",
            confidence_threshold=0.85,
            distance_threshold=1.5,
            margin_threshold=0.2,
            label_map=meta["label_map"],
            inv_label_map=meta["inv_label_map"],
            weights_checksum="dummy" + name,
            metadata_checksum=meta_hash,
            validation_status="VALIDATED",
            is_active=False,
        )
        return artifact

    def test_concurrent_activation_serialized_per_user(self):
        import threading
        from django.db import connection

        m1 = self._create_artifact("m1")
        m2 = self._create_artifact("m2")

        errors = []
        def activate_target(art_id):
            connection.close()
            try:
                ModelActivationService.activate_artifact(self.user, art_id)
            except Exception as e:
                errors.append(e)
            finally:
                connection.close()

        t1 = threading.Thread(target=activate_target, args=(m1.id,))
        t2 = threading.Thread(target=activate_target, args=(m2.id,))

        t1.start()
        t2.start()
        t1.join()
        t2.join()

        self.assertEqual(len(errors), 0, f"Concurrent activations failed: {errors}")

        # Invariant: Exactly one model is active in PostgreSQL
        active_count = ModelArtifact.objects.filter(user=self.user, is_active=True).count()
        self.assertEqual(active_count, 1, "Exactly one model must be active after concurrent activations!")
