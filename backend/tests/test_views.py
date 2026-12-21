import os
import json
import uuid
import shutil
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import User
from devices.models import Device
from gestures.models import Gesture, GestureSample, GestureMapping
from model_artifacts.models import ModelArtifact


class ApiViewsAndPermissionsTestCase(APITestCase):
    def setUp(self):
        # Create User 1 & User 2
        self.user1 = User.objects.create_user(
            email="user1@example.com",
            password="Password123!",
            display_name="User One",
        )
        self.user2 = User.objects.create_user(
            email="user2@example.com",
            password="Password123!",
            display_name="User Two",
        )

        # Generate JWT tokens
        self.token1 = str(RefreshToken.for_user(self.user1).access_token)
        self.token2 = str(RefreshToken.for_user(self.user2).access_token)

        # Auth headers
        self.auth_headers1 = {"HTTP_AUTHORIZATION": f"Bearer {self.token1}"}
        self.auth_headers2 = {"HTTP_AUTHORIZATION": f"Bearer {self.token2}"}

    def tearDown(self):
        # Clean media directory after tests
        test_media = str(settings.MEDIA_ROOT)
        if os.path.exists(test_media):
            shutil.rmtree(test_media, ignore_errors=True)

    # -------------------------------------------------------------------------
    # 1. Unauthenticated Requests Blocked (401)
    # -------------------------------------------------------------------------
    def test_unauthenticated_requests_return_401(self):
        urls = [
            reverse("accounts:user_profile"),
            reverse("devices:device-list"),
            reverse("gestures:gesture-list"),
            reverse("gestures:gesture-sample-list"),
            reverse("gestures:gesture-mapping-list"),
            reverse("model_artifacts:model-artifact-list"),
            reverse("model_artifacts:model-artifact-active"),
            reverse("model_artifacts:model-artifact-upload"),
        ]
        for url in urls:
            response = self.client.get(url)
            self.assertEqual(
                response.status_code,
                status.HTTP_401_UNAUTHORIZED,
                f"URL {url} failed to reject unauthenticated GET",
            )

    # -------------------------------------------------------------------------
    # 2. User Profile Retrieval & Read-Only Invariants
    # -------------------------------------------------------------------------
    def test_user_profile_retrieval(self):
        url = reverse("accounts:user_profile")
        response = self.client.get(url, **self.auth_headers1)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["email"], "user1@example.com")
        self.assertEqual(response.data["display_name"], "User One")
        self.assertIn("uuid", response.data)
        self.assertIn("local_user_id", response.data)

    def test_user_profile_update_only_display_name_editable(self):
        url = reverse("accounts:user_profile")
        old_uuid = self.user1.uuid
        patch_data = {
            "display_name": "Updated Name",
            "email": "hacked@example.com",
            "local_user_id": 9999,
            "uuid": str(uuid.uuid4()),
        }
        response = self.client.patch(url, patch_data, **self.auth_headers1)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.user1.refresh_from_db()
        self.assertEqual(self.user1.display_name, "Updated Name")
        # Assert read-only fields were not modified
        self.assertEqual(self.user1.email, "user1@example.com")
        self.assertEqual(self.user1.uuid, old_uuid)
        self.assertIsNone(self.user1.local_user_id)

    # -------------------------------------------------------------------------
    # 3. Device Registration, Secret Masking, and Revocation
    # -------------------------------------------------------------------------
    def test_device_registration_secret_returned_once_and_never_again(self):
        url = reverse("devices:device-list")
        reg_data = {
            "device_name": "Workstation Alpha",
            "device_type": "desktop",
            "os_info": "Windows 11",
            "raw_secret": "my-secure-long-device-secret-12345",
        }
        response = self.client.post(url, reg_data, **self.auth_headers1)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        device_id = response.data["id"]

        # 1. On creation, raw_secret is returned once
        self.assertEqual(response.data["raw_secret"], "my-secure-long-device-secret-12345")
        self.assertNotIn("secret_hash", response.data)
        self.assertTrue(response.data["is_active"])

        # 2. Subsequent GET list must NOT contain raw_secret or secret_hash
        list_response = self.client.get(url, **self.auth_headers1)
        self.assertEqual(list_response.status_code, status.HTTP_200_OK)
        item = list_response.data["results"][0]
        self.assertNotIn("raw_secret", item)
        self.assertNotIn("secret_hash", item)

        # 3. Subsequent GET detail must NOT contain raw_secret or secret_hash
        detail_url = reverse("devices:device-detail", kwargs={"pk": device_id})
        detail_response = self.client.get(detail_url, **self.auth_headers1)
        self.assertEqual(detail_response.status_code, status.HTTP_200_OK)
        self.assertNotIn("raw_secret", detail_response.data)
        self.assertNotIn("secret_hash", detail_response.data)

        # 4. Revocation toggles is_active=False and masks secret
        revoke_url = reverse("devices:device-revoke", kwargs={"pk": device_id})
        revoke_response = self.client.post(revoke_url, **self.auth_headers1)
        self.assertEqual(revoke_response.status_code, status.HTTP_200_OK)
        self.assertFalse(revoke_response.data["is_active"])
        self.assertNotIn("raw_secret", revoke_response.data)
        self.assertNotIn("secret_hash", revoke_response.data)

    def test_device_cross_user_isolation(self):
        dev1 = Device.objects.create(
            user=self.user1,
            device_name="Laptop 1",
            device_type="desktop",
            secret_hash="a" * 64,
        )
        detail_url = reverse("devices:device-detail", kwargs={"pk": dev1.id})

        # User 2 attempting to view or revoke User 1's device gets 404
        get_res = self.client.get(detail_url, **self.auth_headers2)
        self.assertEqual(get_res.status_code, status.HTTP_404_NOT_FOUND)

        revoke_url = reverse("devices:device-revoke", kwargs={"pk": dev1.id})
        revoke_res = self.client.post(revoke_url, **self.auth_headers2)
        self.assertEqual(revoke_res.status_code, status.HTTP_404_NOT_FOUND)

    # -------------------------------------------------------------------------
    # 4. Gestures, Nested Samples, and Pagination
    # -------------------------------------------------------------------------
    def test_gesture_crud_and_cross_user_isolation(self):
        url = reverse("gestures:gesture-list")
        create_res = self.client.post(url, {"name": "Thumbs Up", "description": "Good"}, **self.auth_headers1)
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        g1_id = create_res.data["id"]

        # Duplicate gesture name for same user returns 400
        dup_res = self.client.post(url, {"name": "Thumbs Up"}, **self.auth_headers1)
        self.assertEqual(dup_res.status_code, status.HTTP_400_BAD_REQUEST)

        # User 2 can create same name independently
        u2_res = self.client.post(url, {"name": "Thumbs Up"}, **self.auth_headers2)
        self.assertEqual(u2_res.status_code, status.HTTP_201_CREATED)

        # User 2 accessing User 1's gesture gets 404
        u2_get = self.client.get(reverse("gestures:gesture-detail", kwargs={"pk": g1_id}), **self.auth_headers2)
        self.assertEqual(u2_get.status_code, status.HTTP_404_NOT_FOUND)

    def test_gesture_deletion_cascades_samples_and_mappings(self):
        g = Gesture.objects.create(user=self.user1, name="Peace")
        s = GestureSample.objects.create(gesture=g, user=self.user1, landmarks_json=[[[0.5, 0.5, 0.0]] * 21])
        m = GestureMapping.objects.create(gesture=g, user=self.user1, action_type="mouse_click")

        g_id = g.id
        s_id = s.id
        m_id = m.id

        del_res = self.client.delete(reverse("gestures:gesture-detail", kwargs={"pk": g_id}), **self.auth_headers1)
        self.assertEqual(del_res.status_code, status.HTTP_204_NO_CONTENT)

        self.assertFalse(Gesture.objects.filter(id=g_id).exists())
        self.assertFalse(GestureSample.objects.filter(id=s_id).exists(), "Sample was not cascaded!")
        self.assertFalse(GestureMapping.objects.filter(id=m_id).exists(), "Mapping was not cascaded!")

    def test_gesture_samples_pagination_and_max_page_size(self):
        g = Gesture.objects.create(user=self.user1, name="Wave")
        sample_objs = [
            GestureSample(gesture=g, user=self.user1, landmarks_json=[[[0.1, 0.1, 0.0]] * 21])
            for _ in range(120)
        ]
        GestureSample.objects.bulk_create(sample_objs)

        # 1. Default page size (50)
        url = reverse("gestures:gesture-samples", kwargs={"pk": g.id})
        res = self.client.get(url, **self.auth_headers1)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(res.data["results"]), 50)
        self.assertEqual(res.data["count"], 120)

        # 2. Clamped by max_page_size (100) when requesting page_size=200
        res_large = self.client.get(f"{url}?page_size=200", **self.auth_headers1)
        self.assertEqual(res_large.status_code, status.HTTP_200_OK)
        self.assertEqual(len(res_large.data["results"]), 100)

        # 3. Cross-user access to samples returns 404
        u2_res = self.client.get(url, **self.auth_headers2)
        self.assertEqual(u2_res.status_code, status.HTTP_404_NOT_FOUND)

    def test_cross_user_gesture_sample_creation_rejected(self):
        g1 = Gesture.objects.create(user=self.user1, name="Fist")
        url = reverse("gestures:gesture-sample-list")
        sample_data = {
            "gesture_id": g1.id,
            "landmarks_json": [[[0.5, 0.5, 0.0]] * 21],
        }
        # User 2 attempts to insert sample referencing User 1's gesture
        res = self.client.post(url, sample_data, **self.auth_headers2)
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("gesture_id", res.data)

    # -------------------------------------------------------------------------
    # 5. Gesture Mappings & Invariant Enforcement
    # -------------------------------------------------------------------------
    def test_gesture_mapping_one_active_invariant(self):
        g = Gesture.objects.create(user=self.user1, name="Point")
        url = reverse("gestures:gesture-mapping-list")

        m1_data = {
            "gesture_id": g.id,
            "action_type": "cursor_move",
            "is_active": True,
        }
        res1 = self.client.post(url, m1_data, **self.auth_headers1)
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)

        # Second active mapping for same gesture must be rejected
        m2_data = {
            "gesture_id": g.id,
            "action_type": "mouse_click",
            "is_active": True,
        }
        res2 = self.client.post(url, m2_data, **self.auth_headers1)
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)

    # -------------------------------------------------------------------------
    # 6. Model Artifact Upload & Status Lifecycle
    # -------------------------------------------------------------------------
    def test_model_artifact_upload_success_and_storage(self):
        dev = Device.objects.create(
            user=self.user1,
            device_name="Training Rig",
            device_type="desktop",
            secret_hash="c" * 64,
            is_active=True,
        )

        dummy_meta = {
            "pipeline_version": "v1-127d",
            "feature_dimension": 127,
            "n_samples": 500,
            "n_classes": 5,
            "knn_k": 5,
            "knn_weights": "distance",
            "knn_metric": "euclidean",
            "confidence_threshold": 0.85,
            "distance_threshold": 1.5,
            "margin_threshold": 0.2,
            "label_map": {"g1": 0, "g2": 1, "g3": 2, "g4": 3, "g5": 4},
            "inv_label_map": {"0": "g1", "1": "g2", "2": "g3", "3": "g4", "4": "g5"},
        }

        weights_file = SimpleUploadedFile("model.npz", b"fake_npz_archive_bytes", content_type="application/octet-stream")

        url = reverse("model_artifacts:model-artifact-upload")
        data = {
            "device_id": str(dev.id),
            "weights_file": weights_file,
            "metadata_json": json.dumps(dummy_meta),
        }

        response = self.client.post(url, data, format="multipart", **self.auth_headers1)
        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)

        # Verify initial status invariants
        self.assertEqual(response.data["validation_status"], "PENDING")
        self.assertFalse(response.data["is_active"])
        self.assertEqual(response.data["trained_on_device_name"], "Training Rig")
        self.assertEqual(response.data["trained_on_device_uuid"], str(dev.id))

        # Verify physical file storage on disk
        artifact_id = response.data["id"]
        artifact = ModelArtifact.objects.get(id=artifact_id)
        self.assertTrue(os.path.exists(artifact.weights_path))
        self.assertTrue(artifact.weights_path.endswith(f"{artifact.id}.npz"))

    def test_model_artifact_upload_fails_on_revoked_device(self):
        dev_revoked = Device.objects.create(
            user=self.user1,
            device_name="Old Rig",
            device_type="desktop",
            secret_hash="d" * 64,
            is_active=False,  # Revoked!
        )
        url = reverse("model_artifacts:model-artifact-upload")
        data = {
            "device_id": str(dev_revoked.id),
            "weights_file": SimpleUploadedFile("model.npz", b"bytes"),
            "metadata_json": json.dumps({}),
        }
        res = self.client.post(url, data, format="multipart", **self.auth_headers1)
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_model_artifact_upload_cleanup_on_failure(self):
        dev = Device.objects.create(
            user=self.user1,
            device_name="Rig Fail Test",
            device_type="desktop",
            secret_hash="f" * 64,
            is_active=True,
        )

        dummy_meta = {
            "pipeline_version": "v1-127d",
            "feature_dimension": 127,
            "n_samples": 500,
            "n_classes": 5,
            "knn_k": 5,
            "knn_weights": "distance",
            "knn_metric": "euclidean",
            "confidence_threshold": 0.85,
            "distance_threshold": 1.5,
            "margin_threshold": 0.2,
            "label_map": {"g1": 0, "g2": 1, "g3": 2, "g4": 3, "g5": 4},
            "inv_label_map": {"0": "g1", "1": "g2", "2": "g3", "3": "g4", "4": "g5"},
        }

        weights_file = SimpleUploadedFile("model.npz", b"fake_npz_bytes", content_type="application/octet-stream")
        url = reverse("model_artifacts:model-artifact-upload")
        data = {
            "device_id": str(dev.id),
            "weights_file": weights_file,
            "metadata_json": json.dumps(dummy_meta),
        }

        from unittest.mock import patch
        # Simulate disk failure while writing file
        with patch("builtins.open", side_effect=IOError("Disk write simulated failure")):
            with self.assertRaises(IOError):
                self.client.post(url, data, format="multipart", **self.auth_headers1)

        # Confirm 0 artifacts were committed
        self.assertEqual(ModelArtifact.objects.filter(device=dev).count(), 0)
        # Confirm no orphaned file remains on disk
        user_artifact_dir = os.path.join(str(settings.MEDIA_ROOT), "artifacts", f"user_{self.user1.id}")
        if os.path.exists(user_artifact_dir):
            self.assertEqual(len(os.listdir(user_artifact_dir)), 0)

    def test_active_model_retrieval(self):
        active_url = reverse("model_artifacts:model-artifact-active")

        # 1. No active model returns 404
        res_none = self.client.get(active_url, **self.auth_headers1)
        self.assertEqual(res_none.status_code, status.HTTP_404_NOT_FOUND)

        # 2. When active model exists for user 1
        dev = Device.objects.create(
            user=self.user1,
            device_name="D",
            device_type="desktop",
            secret_hash="x",
            is_active=True,
        )
        art = ModelArtifact.objects.create(
            user=self.user1,
            device=dev,
            validation_status="VALIDATED",
            is_active=True,
            pipeline_version="v1-127d",
            feature_dimension=127,
            n_samples=100,
            n_classes=2,
            knn_k=5,
            confidence_threshold=0.8,
            distance_threshold=1.5,
            margin_threshold=0.2,
            label_map={"a": 0, "b": 1},
            inv_label_map={"0": "a", "1": "b"},
            weights_checksum="w",
            metadata_checksum="m",
        )

        res_active = self.client.get(active_url, **self.auth_headers1)
        self.assertEqual(res_active.status_code, status.HTTP_200_OK)
        self.assertEqual(res_active.data["id"], str(art.id))

        # User 2 still gets 404
        res_u2 = self.client.get(active_url, **self.auth_headers2)
        self.assertEqual(res_u2.status_code, status.HTTP_404_NOT_FOUND)
