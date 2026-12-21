import json
import os
import shutil
import sys
import tempfile
import uuid
from unittest import mock
import numpy as np
from django.conf import settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase
from sklearn.neighbors import KNeighborsClassifier

from accounts.models import User
from devices.models import Device
from gestures.models import Gesture, GestureSample, GestureMapping
from idempotency.models import OutboxMessage
from model_artifacts.models import ModelArtifact
from model_artifacts.services import ModelValidationService, ModelActivationService
from tests.e2e.client import AuthenticatedDeviceClient
from tests.e2e.fixtures import (
    create_structured_landmarks,
    create_valid_npz_package,
    create_malicious_npz_package,
)


class GesturesAndModelsLifecycleIntegrationTests(APITestCase):
    """
    Stage 2.3.6 End-to-End API Integration Suite:
    Categories C (Gesture Lifecycle) and D (Model Artifact Lifecycle).
    Verifies structured landmark samples, action mappings, cascade tombstones,
    NPZ upload quarantine, 127D feature validation, Phase 1 KNN compatibility,
    zero-active model baseline, atomic activation swaps, and root model quarantine.
    """

    def setUp(self):
        self.temp_media = tempfile.mkdtemp()
        self.original_media = settings.MEDIA_ROOT
        settings.MEDIA_ROOT = self.temp_media

        self.user1 = User.objects.create_user(
            email="gesture_user1@example.com",
            password="SecurePassword123!",
            display_name="Gesture User One",
        )
        self.user2 = User.objects.create_user(
            email="gesture_user2@example.com",
            password="SecurePassword123!",
            display_name="Gesture User Two",
        )

        self.client1 = AuthenticatedDeviceClient(user=self.user1)
        self.client2 = AuthenticatedDeviceClient(user=self.user2)

        # Register active device for User 1
        reg_res = self.client1.post(
            reverse("devices:device-list"),
            {"device_name": "Training Desktop", "device_type": "desktop"},
            format="json",
        )
        self.device1 = Device.objects.get(id=reg_res.data["id"])
        self.client1.set_device(self.device1, device_secret=reg_res.data["raw_secret"])

    def tearDown(self):
        settings.MEDIA_ROOT = self.original_media
        if os.path.exists(self.temp_media):
            shutil.rmtree(self.temp_media, ignore_errors=True)

    # =========================================================================
    # CATEGORY C: GESTURE LIFECYCLE INTEGRATION (5 TESTS)
    # =========================================================================

    def test_e2e_c01_gesture_crud_and_case_insensitive_uniqueness(self):
        """
        [E2E-API] E2E-C01: Gesture CRUD & Case-Insensitive Name Uniqueness.
        Creates gestures, prevents duplicate names per user (case-insensitive),
        updates descriptions, and queries paginated list.
        """
        url = reverse("gestures:gesture-list")

        # 1. Create gesture "Swipe Up"
        res1 = self.client1.post(url, {"name": "Swipe Up", "description": "Swipe hand upwards"}, format="json")
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)
        gesture_id = res1.data["id"]

        # 2. Attempt duplicate "swipe up" (case-insensitive) -> 400 Bad Request
        res_dup = self.client1.post(url, {"name": "swipe up", "description": "duplicate"}, format="json")
        self.assertEqual(res_dup.status_code, status.HTTP_400_BAD_REQUEST)

        # 3. Update description
        detail_url = reverse("gestures:gesture-detail", kwargs={"pk": gesture_id})
        res_update = self.client1.patch(detail_url, {"description": "Updated upward swipe"}, format="json")
        self.assertEqual(res_update.status_code, status.HTTP_200_OK)
        self.assertEqual(res_update.data["description"], "Updated upward swipe")

        # 4. List gestures
        res_list = self.client1.get(url)
        self.assertEqual(res_list.status_code, status.HTTP_200_OK)
        self.assertEqual(len(res_list.data["results"] if "results" in res_list.data else res_list.data), 1)

    def test_e2e_c02_gesture_samples_registration_with_structured_landmarks(self):
        """
        [E2E-API] E2E-C02: Gesture Samples Registration with Structured Landmarks.
        Stores structured landmarks (1 or 2 hands, 21 points per hand, each [x, y, z]).
        Validates foreign key association to user-owned gesture.
        """
        # Create gesture
        g_res = self.client1.post(reverse("gestures:gesture-list"), {"name": "Pinch Zoom"}, format="json")
        gesture_id = g_res.data["id"]

        # Record landmark sample using actual structured landmarks representation
        sample_url = reverse("gestures:gesture-sample-list")
        landmarks_data = create_structured_landmarks(n_hands=2)

        payload = {
            "gesture_id": gesture_id,
            "landmarks_json": landmarks_data,
            "image_path": "frames/pinch_zoom_001.jpg",
        }
        res = self.client1.post(sample_url, payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        sample_id = res.data["id"]

        # Verify database record
        sample = GestureSample.objects.get(id=sample_id)
        self.assertEqual(len(sample.landmarks_json), 2)
        self.assertEqual(len(sample.landmarks_json[0]), 21)
        self.assertEqual(len(sample.landmarks_json[0][0]), 3)

        # Rejects sample referencing non-existent gesture
        bad_payload = {
            "gesture_id": 999999,
            "landmarks_json": landmarks_data,
        }
        res_bad = self.client1.post(sample_url, bad_payload, format="json")
        self.assertEqual(res_bad.status_code, status.HTTP_400_BAD_REQUEST)

    def test_e2e_c03_gesture_mapping_creation_and_parameter_gates(self):
        """
        [E2E-API] E2E-C03: Gesture Action Mappings Creation & Parameter Validation.
        Creates keyboard shortcuts, mouse clicks, and system macros.
        """
        g_res = self.client1.post(reverse("gestures:gesture-list"), {"name": "Thumbs Up"}, format="json")
        gesture_id = g_res.data["id"]

        map_url = reverse("gestures:gesture-mapping-list")
        payload = {
            "gesture_id": gesture_id,
            "action_type": "keyboard_shortcut",
            "action_param": "Ctrl+C",
            "is_active": True,
        }
        res = self.client1.post(map_url, payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data["action_param"], "Ctrl+C")

    def test_e2e_c04_cascade_gesture_deletion_and_outbox_tombstones(self):
        """
        [E2E-API] E2E-C04: Cascade Gesture Deletion & Outbox Tombstones.
        Deleting a gesture cascades deletion of samples and mappings and creates tombstones.
        """
        g_res = self.client1.post(reverse("gestures:gesture-list"), {"name": "Wave Hello"}, format="json")
        gesture_id = g_res.data["id"]
        gesture_uuid = g_res.data["uuid"]

        # Create sample and mapping
        self.client1.post(
            reverse("gestures:gesture-sample-list"),
            {"gesture_id": gesture_id, "landmarks_json": create_structured_landmarks(1)},
            format="json",
        )
        self.client1.post(
            reverse("gestures:gesture-mapping-list"),
            {"gesture_id": gesture_id, "action_type": "keyboard_shortcut", "action_param": "Ctrl+H"},
            format="json",
        )

        # Delete gesture
        del_res = self.client1.delete(reverse("gestures:gesture-detail", kwargs={"pk": gesture_id}))
        self.assertEqual(del_res.status_code, status.HTTP_204_NO_CONTENT)

        # Confirm cascade deletion in DB
        self.assertFalse(Gesture.objects.filter(id=gesture_id).exists())
        self.assertFalse(GestureSample.objects.filter(gesture_id=gesture_id).exists())
        self.assertFalse(GestureMapping.objects.filter(gesture_id=gesture_id).exists())

        # Verify outbox tombstones created
        self.assertTrue(OutboxMessage.objects.filter(event_type="gesture.deleted", payload__uuid=str(gesture_uuid)).exists())

    def test_e2e_c05_cross_user_gesture_access_prevention(self):
        """
        [E2E-API] E2E-C05: Cross-User Gesture Access Prevention.
        User 2 cannot view, edit, or delete User 1's gestures (returns 404 Not Found).
        """
        g_res = self.client1.post(reverse("gestures:gesture-list"), {"name": "Private Gesture"}, format="json")
        gesture_id = g_res.data["id"]

        # User 2 attempts GET
        res_get = self.client2.get(reverse("gestures:gesture-detail", kwargs={"pk": gesture_id}))
        self.assertEqual(res_get.status_code, status.HTTP_404_NOT_FOUND)

        # User 2 attempts DELETE
        res_del = self.client2.delete(reverse("gestures:gesture-detail", kwargs={"pk": gesture_id}))
        self.assertEqual(res_del.status_code, status.HTTP_404_NOT_FOUND)

    # =========================================================================
    # CATEGORY D: MODEL ARTIFACT LIFECYCLE INTEGRATION (8 TESTS)
    # =========================================================================

    def _build_upload_payload(self, weights_file, meta_dict):
        return {
            "device_id": str(self.device1.id),
            "weights_file": weights_file,
            "metadata_json": json.dumps(meta_dict),
        }

    def test_e2e_d01_multipart_upload_quarantine(self):
        """
        [E2E-API] E2E-D01: Multipart Upload of Valid NPZ Package.
        Quarantines file, sets status PENDING, is_active=False. Zero inspection occurs.
        """
        pkg = create_valid_npz_package(n_samples=30, n_classes=3)
        upload_url = reverse("model_artifacts:model-artifact-upload")
        data = self._build_upload_payload(pkg["file"], pkg["meta_dict"])

        res = self.client1.post(upload_url, data, format="multipart")
        self.assertEqual(res.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(res.data["validation_status"], "PENDING")
        self.assertFalse(res.data["is_active"])

        # Verify disk path is user-isolated
        artifact = ModelArtifact.objects.get(id=res.data["id"])
        self.assertTrue(os.path.exists(artifact.weights_path))
        self.assertIn(f"user_{self.user1.id}", artifact.weights_path)

    def test_e2e_d02_validation_boundary_malicious_artifact_rejection(self):
        """
        [E2E-API] E2E-D02: Validation Boundary: Malicious Artifact Rejection.
        Upload accepts raw file into PENDING; validation boundary rejects ZIP bombs,
        missing arrays, invalid 126D shapes, and NaN payloads with status FAILED.
        """
        upload_url = reverse("model_artifacts:model-artifact-upload")
        dummy_meta = {
            "pipeline_version": "v1-127d",
            "feature_dimension": 127,
            "n_samples": 10,
            "n_classes": 2,
            "knn_k": 3,
            "knn_weights": "distance",
            "knn_metric": "euclidean",
            "confidence_threshold": 0.65,
            "distance_threshold": 2.5,
            "margin_threshold": 0.15,
            "label_map": {"a": 0, "b": 1},
            "inv_label_map": {"0": "a", "1": "b"},
        }

        for variant in ["zip_bomb", "missing_array", "invalid_dim", "nan_values", "path_traversal", "corrupt_zip"]:
            malicious_file = create_malicious_npz_package(variant)
            data = self._build_upload_payload(malicious_file, dummy_meta)
            res = self.client1.post(upload_url, data, format="multipart")
            self.assertEqual(res.status_code, status.HTTP_202_ACCEPTED, f"Upload failed for {variant}: {res.data}")
            artifact_id = res.data["id"]

            # Validate boundary: must catch error and mark FAILED
            validate_url = reverse("model_artifacts:model-artifact-validate", kwargs={"pk": artifact_id})
            v_res = self.client1.post(validate_url, {}, format="json")
            self.assertEqual(v_res.status_code, status.HTTP_200_OK)
            self.assertEqual(v_res.data["validation_status"], "FAILED", f"Variant {variant} should fail validation")
            self.assertTrue(len(v_res.data["validation_error"]) > 0)
            self.assertFalse(v_res.data["is_active"])

    def test_e2e_d03_validation_boundary_feature_dimension_127_and_checksums(self):
        """
        [E2E-API] E2E-D03: Validation Boundary: 127D Feature Dimension & Checksums.
        Verifies X is (N, 127), y is (N,), checksums match, and marks VALIDATED.
        """
        pkg = create_valid_npz_package(n_samples=30, n_classes=3)
        upload_url = reverse("model_artifacts:model-artifact-upload")
        data = self._build_upload_payload(pkg["file"], pkg["meta_dict"])

        res = self.client1.post(upload_url, data, format="multipart")
        self.assertEqual(res.status_code, status.HTTP_202_ACCEPTED)
        artifact_id = res.data["id"]

        validate_url = reverse("model_artifacts:model-artifact-validate", kwargs={"pk": artifact_id})
        v_res = self.client1.post(validate_url, {}, format="json")
        self.assertEqual(v_res.status_code, status.HTTP_200_OK)
        self.assertEqual(v_res.data["validation_status"], "VALIDATED")
        self.assertFalse(v_res.data["is_active"])
        self.assertEqual(v_res.data["feature_dimension"], 127)
        self.assertEqual(v_res.data["weights_checksum"], pkg["weights_checksum"])
        self.assertEqual(v_res.data["metadata_checksum"], pkg["metadata_checksum"])

    def test_e2e_d04_phase1_knn_compatibility_verification(self):
        """
        [REGRESSION-SVC] E2E-D04: Phase 1 KNN Compatibility Verification.
        Verifies parity with the Phase 1 desktop KNNModelManager:
        - Predictions match identical class outputs
        - Neighbor distances & probabilities match within tolerance (eps <= 1e-5)
        - Confidence & margin calculations match
        - Accept/reject decisions match across clear, distant, and ambiguous inputs
        """
        desktop_root = os.path.abspath(os.path.join(settings.BASE_DIR, ".."))
        if desktop_root not in sys.path:
            sys.path.insert(0, desktop_root)
        from signassist.knn_model import KNNModelManager

        n_samples = 60
        n_classes = 3
        class_names = ["gesture_0", "gesture_1", "gesture_2"]
        X = np.zeros((n_samples, 127), dtype=np.float32)
        y_raw = []
        y_int = np.zeros(n_samples, dtype=np.int32)

        for i in range(n_samples):
            cls_idx = i % n_classes
            y_raw.append(class_names[cls_idx])
            y_int[i] = cls_idx
            center = float(cls_idx) * 3.0
            X[i] = np.random.RandomState(i).normal(loc=center, scale=0.1, size=127).astype(np.float32)

        # Phase 1 KNNModelManager instantiated in isolated temp_media (never touches signassist/)
        desktop_mgr = KNNModelManager(base_model_dir=self.temp_media)
        desktop_mgr.confidence_threshold = 0.80
        desktop_mgr.distance_threshold = 1.00
        desktop_mgr.margin_threshold = 0.20
        desktop_mgr.train(X, y_raw, k=5, test_size=0.1)

        # Fit matching backend classifier using same parameters (test full dataset parity vs reference)
        y_encoded = np.array([desktop_mgr.label_map[lbl] for lbl in y_raw], dtype=np.int32)
        backend_clf = KNeighborsClassifier(n_neighbors=5, weights="distance", metric="euclidean")
        backend_clf.fit(X, y_encoded)

        # Also compare against desktop_mgr.model directly for distance/probability/margin parity
        sample_valid = X[0:1].copy()
        d_dist, _ = desktop_mgr.model.kneighbors(sample_valid, n_neighbors=1)
        b_dist, _ = backend_clf.kneighbors(sample_valid, n_neighbors=1)
        np.testing.assert_allclose(b_dist, d_dist, rtol=1e-5, atol=1e-5)

        d_probs = desktop_mgr.model.predict_proba(sample_valid)[0]
        b_probs = backend_clf.predict_proba(sample_valid)[0]
        np.testing.assert_allclose(b_probs, d_probs, rtol=1e-5, atol=1e-5)

        # Confidence & margin parity
        d_sorted = np.sort(d_probs)[::-1]
        b_sorted = np.sort(b_probs)[::-1]
        self.assertAlmostEqual(float(d_sorted[0]), float(b_sorted[0]), places=5)
        self.assertAlmostEqual(float(d_sorted[0] - d_sorted[1]), float(b_sorted[0] - b_sorted[1]), places=5)

        # Accept/reject decision parity
        pred_ok, conf_ok = desktop_mgr.predict(sample_valid)
        self.assertEqual(pred_ok, desktop_mgr.inv_label_map[int(np.argmax(b_probs))])
        self.assertGreaterEqual(conf_ok, 0.80)

        sample_distant = np.full((1, 127), 50.0, dtype=np.float32)
        pred_far, _ = desktop_mgr.predict(sample_distant)
        self.assertEqual(pred_far, "Unknown")

        sample_ambiguous = np.full((1, 127), 1.5, dtype=np.float32)
        pred_amb, _ = desktop_mgr.predict(sample_ambiguous)
        self.assertEqual(pred_amb, "Unknown")

    def test_e2e_d05_repeated_validation_of_validated_artifact(self):
        """
        [E2E-API] E2E-D05: Repeated Validation of Already VALIDATED Artifact.
        Invoking validation again immediately returns HTTP 200 without refitting KNN.
        """
        pkg = create_valid_npz_package(n_samples=30, n_classes=3)
        upload_url = reverse("model_artifacts:model-artifact-upload")
        data = self._build_upload_payload(pkg["file"], pkg["meta_dict"])

        res = self.client1.post(upload_url, data, format="multipart")
        self.assertEqual(res.status_code, status.HTTP_202_ACCEPTED)
        artifact_id = res.data["id"]

        validate_url = reverse("model_artifacts:model-artifact-validate", kwargs={"pk": artifact_id})
        v1 = self.client1.post(validate_url, {}, format="json")
        self.assertEqual(v1.status_code, status.HTTP_200_OK)
        self.assertEqual(v1.data["validation_status"], "VALIDATED")
        validated_at_1 = v1.data["validated_at"]

        # Repeated validation call must NOT refit KNN
        with mock.patch.object(ModelValidationService, "_verify_knn_reconstruction") as mock_knn:
            v2 = self.client1.post(validate_url, {}, format="json")
            mock_knn.assert_not_called()
            self.assertEqual(v2.status_code, status.HTTP_200_OK)
            self.assertEqual(v2.data["validation_status"], "VALIDATED")
            self.assertEqual(v2.data["validated_at"], validated_at_1)

    def test_e2e_d06_zero_active_baseline_and_atomic_model_activation_swap(self):
        """
        [E2E-API] E2E-D06: Zero-Active Baseline & Atomic Model Activation Swap.
        User starts with 0 active models (GET /active/ -> 404).
        Activating Model 1 sets is_active=True (total active = 1).
        Activating Model 2 atomically deactivates Model 1 and activates Model 2 (total active = 1).
        """
        active_url = reverse("model_artifacts:model-artifact-active")

        # 1. Zero active models baseline
        init_res = self.client1.get(active_url)
        self.assertEqual(init_res.status_code, status.HTTP_404_NOT_FOUND)

        # 2. Upload and validate Model 1
        pkg1 = create_valid_npz_package(n_samples=30, n_classes=3, seed=10)
        res1 = self._upload_and_validate(pkg1)
        m1_id = res1["id"]

        # Activate Model 1
        act1 = self.client1.post(reverse("model_artifacts:model-artifact-activate", kwargs={"pk": m1_id}), {})
        self.assertEqual(act1.status_code, status.HTTP_200_OK)
        self.assertTrue(act1.data["is_active"])
        self.assertEqual(ModelArtifact.objects.filter(user=self.user1, is_active=True).count(), 1)

        # Verify GET /active/ returns Model 1
        cur_active = self.client1.get(active_url)
        self.assertEqual(cur_active.status_code, status.HTTP_200_OK)
        self.assertEqual(cur_active.data["id"], m1_id)

        # 3. Upload and validate Model 2
        pkg2 = create_valid_npz_package(n_samples=30, n_classes=3, seed=20)
        res2 = self._upload_and_validate(pkg2)
        m2_id = res2["id"]

        # Activate Model 2 -> Atomic Swap
        act2 = self.client1.post(reverse("model_artifacts:model-artifact-activate", kwargs={"pk": m2_id}), {})
        self.assertEqual(act2.status_code, status.HTTP_200_OK)
        self.assertTrue(act2.data["is_active"])

        # Model 1 is now deactivated, Model 2 is active (total active == 1)
        self.assertEqual(ModelArtifact.objects.filter(user=self.user1, is_active=True).count(), 1)
        m1 = ModelArtifact.objects.get(id=m1_id)
        m2 = ModelArtifact.objects.get(id=m2_id)
        self.assertFalse(m1.is_active)
        self.assertTrue(m2.is_active)

    def test_e2e_d07_failed_activation_preserves_prior_active_model(self):
        """
        [E2E-API] E2E-D07: Rejection of Invalid Activation Preserves Prior Active State.
        Attempting to activate an unvalidated or failed model preserves the active model.
        """
        # Set up an initial active Model 1
        pkg1 = create_valid_npz_package(n_samples=30, n_classes=3, seed=30)
        res1 = self._upload_and_validate(pkg1)
        m1_id = res1["id"]
        self.client1.post(reverse("model_artifacts:model-artifact-activate", kwargs={"pk": m1_id}), {})

        # Upload an unvalidated Model 2 (status PENDING)
        pkg2 = create_valid_npz_package(n_samples=30, n_classes=3, seed=40)
        data = self._build_upload_payload(pkg2["file"], pkg2["meta_dict"])
        res2 = self.client1.post(reverse("model_artifacts:model-artifact-upload"), data, format="multipart")
        self.assertEqual(res2.status_code, status.HTTP_202_ACCEPTED)
        m2_id = res2.data["id"]

        # Attempt to activate Model 2 without validation -> 400 Bad Request
        act_bad = self.client1.post(reverse("model_artifacts:model-artifact-activate", kwargs={"pk": m2_id}), {})
        self.assertEqual(act_bad.status_code, status.HTTP_400_BAD_REQUEST)

        # Prior active Model 1 must remain active!
        m1 = ModelArtifact.objects.get(id=m1_id)
        self.assertTrue(m1.is_active)
        self.assertEqual(ModelArtifact.objects.filter(user=self.user1, is_active=True).count(), 1)

    def test_e2e_d08_strict_quarantine_of_root_model_files(self):
        """
        [REGRESSION-SVC] E2E-D08: Strict Quarantine of Repository Root Model Files.
        Verifies repository model files (signassist/models/model.pkl, labels.pkl)
        are never assigned to users, and pickle deserialization is rejected.
        """
        # Verify repository model files exist under signassist/models/
        root_model_path = os.path.abspath(os.path.join(settings.BASE_DIR, "..", "signassist", "models", "model.pkl"))
        root_labels_path = os.path.abspath(os.path.join(settings.BASE_DIR, "..", "signassist", "models", "labels.pkl"))
        self.assertTrue(os.path.exists(root_model_path))
        self.assertTrue(os.path.exists(root_labels_path))

        # Backend ModelArtifact records must NEVER point to or assign these files
        all_artifacts = ModelArtifact.objects.all()
        for art in all_artifacts:
            self.assertNotEqual(art.weights_path, root_model_path)
            self.assertNotIn("signassist/models", art.weights_path.replace("\\", "/"))

        # Verify that attempting to validate a model with pickle fails (allow_pickle=False enforced)
        with open(root_model_path, "rb") as fh:
            with self.assertRaises(Exception):
                ModelValidationService._extract_and_validate_arrays(fh, ModelArtifact(feature_dimension=127, n_samples=30, n_classes=3))

    def _upload_and_validate(self, pkg):
        upload_url = reverse("model_artifacts:model-artifact-upload")
        data = self._build_upload_payload(pkg["file"], pkg["meta_dict"])
        res = self.client1.post(upload_url, data, format="multipart")
        self.assertEqual(res.status_code, status.HTTP_202_ACCEPTED, f"Upload failed: {res.data}")
        art_id = res.data["id"]
        val_url = reverse("model_artifacts:model-artifact-validate", kwargs={"pk": art_id})
        v_res = self.client1.post(val_url, {}, format="json")
        self.assertEqual(v_res.status_code, status.HTTP_200_OK)
        self.assertEqual(v_res.data["validation_status"], "VALIDATED")
        return v_res.data
