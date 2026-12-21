import io
import threading
import uuid
from datetime import timedelta
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import InterfaceError, connection, connections
from django.urls import reverse
from django.utils import timezone
from django.test import TransactionTestCase
from rest_framework import status
from rest_framework.test import APIClient, APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import User
from devices.models import Device
from gestures.models import Gesture, GestureSample, GestureMapping
from gestures.views import GestureMappingViewSet
from idempotency.management.commands.process_outbox import Command as ProcessOutboxCommand
from idempotency.models import IdempotencyRecord, OutboxMessage
from model_artifacts.models import ModelArtifact
from tests.e2e.client import AuthenticatedDeviceClient


class _StopPolling(Exception):
    """Dedicated test sentinel exception to terminate continuous polling cleanly."""


class GestureSampleDetailApiTests(APITestCase):
    """Coverage-gap tests for api/v1/gestures/samples/<pk>/."""

    def setUp(self):
        self.user1 = User.objects.create_user(
            email="sample_detail_u1@example.com",
            password="SecurePassword123!",
            display_name="Sample User One",
        )
        self.user2 = User.objects.create_user(
            email="sample_detail_u2@example.com",
            password="SecurePassword123!",
            display_name="Sample User Two",
        )
        token1 = str(RefreshToken.for_user(self.user1).access_token)
        token2 = str(RefreshToken.for_user(self.user2).access_token)
        self.auth1 = {"HTTP_AUTHORIZATION": f"Bearer {token1}"}
        self.auth2 = {"HTTP_AUTHORIZATION": f"Bearer {token2}"}

        self.gesture1 = Gesture.objects.create(user=self.user1, name="Wave")
        self.landmarks = [[[0.5, 0.5, 0.0] for _ in range(21)]]
        self.sample1 = GestureSample.objects.create(
            gesture=self.gesture1,
            user=self.user1,
            landmarks_json=self.landmarks,
            image_path="frames/wave_001.jpg",
        )
        self.sample2 = GestureSample.objects.create(
            gesture=self.gesture1,
            user=self.user1,
            landmarks_json=self.landmarks,
            image_path="frames/wave_002.jpg",
        )

    def test_owner_get_sample_detail(self):
        url = reverse("gestures:gesture-sample-detail", kwargs={"pk": self.sample1.id})
        res = self.client.get(url, **self.auth1)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["id"], self.sample1.id)
        self.assertEqual(res.data["uuid"], str(self.sample1.uuid))
        self.assertEqual(res.data["gesture_id"], self.gesture1.id)
        self.assertEqual(res.data["landmarks_json"], self.landmarks)
        self.assertEqual(res.data["image_path"], "frames/wave_001.jpg")
        self.assertIn("created_at", res.data)

    def test_unauthenticated_and_cross_user_access_blocked(self):
        url = reverse("gestures:gesture-sample-detail", kwargs={"pk": self.sample1.id})

        self.assertEqual(self.client.get(url).status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self.client.delete(url).status_code, status.HTTP_401_UNAUTHORIZED)

        self.assertEqual(self.client.get(url, **self.auth2).status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self.client.delete(url, **self.auth2).status_code, status.HTTP_404_NOT_FOUND)

        self.assertTrue(GestureSample.objects.filter(id=self.sample1.id).exists())
        self.assertEqual(OutboxMessage.objects.filter(event_type="sample.deleted").count(), 0)

    def test_non_existent_sample_returns_404(self):
        url = reverse("gestures:gesture-sample-detail", kwargs={"pk": 999999})
        self.assertEqual(self.client.get(url, **self.auth1).status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self.client.delete(url, **self.auth1).status_code, status.HTTP_404_NOT_FOUND)

    def test_put_and_patch_unsupported(self):
        url = reverse("gestures:gesture-sample-detail", kwargs={"pk": self.sample1.id})
        payload = {"image_path": "frames/tampered.jpg"}

        put_res = self.client.put(url, payload, format="json", **self.auth1)
        self.assertEqual(put_res.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

        patch_res = self.client.patch(url, payload, format="json", **self.auth1)
        self.assertEqual(patch_res.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

        self.sample1.refresh_from_db()
        self.assertEqual(self.sample1.image_path, "frames/wave_001.jpg")

    def test_owner_delete_sample_emits_outbox_tombstone(self):
        dev_client = AuthenticatedDeviceClient(user=self.user1)
        reg_res = dev_client.post(
            reverse("devices:device-list"),
            {"device_name": "Pull Verifier", "device_type": "desktop"},
            format="json",
        )
        self.assertEqual(reg_res.status_code, status.HTTP_201_CREATED)
        device = Device.objects.get(id=reg_res.data["id"])
        dev_client.set_device(device, device_secret=reg_res.data["raw_secret"])

        url = reverse("gestures:gesture-sample-detail", kwargs={"pk": self.sample1.id})
        sample_uuid = str(self.sample1.uuid)
        gesture_uuid = str(self.gesture1.uuid)

        res = self.client.delete(url, **self.auth1)
        self.assertEqual(res.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(res.content, b"")
        self.assertFalse(GestureSample.objects.filter(id=self.sample1.id).exists())

        tombstone = OutboxMessage.objects.filter(
            user=self.user1,
            event_type="sample.deleted",
            payload__uuid=sample_uuid,
        ).first()
        self.assertIsNotNone(tombstone)
        self.assertEqual(tombstone.status, "PENDING")
        self.assertEqual(
            tombstone.payload,
            {"uuid": sample_uuid, "gesture_uuid": gesture_uuid},
        )

        # Sync Pull returns the sample deletion tombstone
        pull_res = dev_client.signed_get(
            reverse("sync:sync-pull"),
            data={"device_id": str(device.id)},
        )
        self.assertEqual(pull_res.status_code, status.HTTP_200_OK)
        self.assertIn(sample_uuid, pull_res.data["deleted_samples"])

    def test_delete_idempotency_replay_and_mismatched_key(self):
        url = reverse("gestures:gesture-sample-detail", kwargs={"pk": self.sample2.id})
        key = f"sample-del-{uuid.uuid4()}"
        headers = {**self.auth1, "HTTP_X_IDEMPOTENCY_KEY": key}

        res1 = self.client.delete(url, **headers)
        self.assertEqual(res1.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(res1.content, b"")
        self.assertFalse(GestureSample.objects.filter(id=self.sample2.id).exists())

        # Replay returns cached 204 with empty body and Idempotent-Replay header instead of 404
        res2 = self.client.delete(url, **headers)
        self.assertEqual(res2.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(res2.get("Idempotent-Replay"), "true")
        self.assertIsNone(res2.data)
        self.assertEqual(res2.content, b"")

        self.assertEqual(
            OutboxMessage.objects.filter(
                event_type="sample.deleted",
                payload__uuid=str(self.sample2.uuid),
            ).count(),
            1,
        )

        # Same idempotency key with a different payload on the same endpoint -> 422
        res_mismatch = self.client.delete(url, {"unexpected": "payload"}, format="json", **headers)
        self.assertEqual(res_mismatch.status_code, status.HTTP_422_UNPROCESSABLE_ENTITY)

    def test_invalid_gesture_id_query_param_returns_controlled_error(self):
        list_url = reverse("gestures:gesture-sample-list")
        detail_url = reverse("gestures:gesture-sample-detail", kwargs={"pk": self.sample1.id})

        for bad_val in ("not-an-int", "-5", "0", "9999999999999999999999999"):
            res_list = self.client.get(f"{list_url}?gesture_id={bad_val}", **self.auth1)
            self.assertEqual(res_list.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn("gesture_id", res_list.data)

            res_detail = self.client.get(f"{detail_url}?gesture_id={bad_val}", **self.auth1)
            self.assertEqual(res_detail.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn("gesture_id", res_detail.data)

        g_other = Gesture.objects.create(user=self.user2, name="Other User Gesture")
        res_cross = self.client.get(f"{list_url}?gesture_id={g_other.id}", **self.auth1)
        self.assertEqual(res_cross.status_code, status.HTTP_404_NOT_FOUND)


class GestureMappingDetailApiTests(APITestCase):
    """Coverage-gap tests for api/v1/gestures/mappings/<pk>/."""

    def setUp(self):
        self.user1 = User.objects.create_user(
            email="mapping_detail_u1@example.com",
            password="SecurePassword123!",
            display_name="Mapping User One",
        )
        self.user2 = User.objects.create_user(
            email="mapping_detail_u2@example.com",
            password="SecurePassword123!",
            display_name="Mapping User Two",
        )
        token1 = str(RefreshToken.for_user(self.user1).access_token)
        token2 = str(RefreshToken.for_user(self.user2).access_token)
        self.auth1 = {"HTTP_AUTHORIZATION": f"Bearer {token1}"}
        self.auth2 = {"HTTP_AUTHORIZATION": f"Bearer {token2}"}

        self.gesture1 = Gesture.objects.create(user=self.user1, name="Thumbs Up")
        self.gesture2 = Gesture.objects.create(user=self.user1, name="Open Palm")
        self.gesture_u2 = Gesture.objects.create(user=self.user2, name="User2 Gesture")

        self.mapping1 = GestureMapping.objects.create(
            gesture=self.gesture1,
            user=self.user1,
            action_type="keyboard_shortcut",
            action_param="Ctrl+C",
            is_active=True,
        )

    def test_owner_get_mapping_detail(self):
        url = reverse("gestures:gesture-mapping-detail", kwargs={"pk": self.mapping1.id})
        res = self.client.get(url, **self.auth1)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["id"], self.mapping1.id)
        self.assertEqual(res.data["uuid"], str(self.mapping1.uuid))
        self.assertEqual(res.data["gesture_id"], self.gesture1.id)
        self.assertEqual(res.data["action_type"], "keyboard_shortcut")
        self.assertEqual(res.data["action_param"], "Ctrl+C")
        self.assertTrue(res.data["is_active"])

    def test_unauthenticated_and_cross_user_access_blocked(self):
        url = reverse("gestures:gesture-mapping-detail", kwargs={"pk": self.mapping1.id})

        self.assertEqual(self.client.get(url).status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self.client.patch(url, {"action_param": "X"}, format="json").status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self.client.delete(url).status_code, status.HTTP_401_UNAUTHORIZED)

        self.assertEqual(self.client.get(url, **self.auth2).status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(
            self.client.put(
                url,
                {
                    "gesture_id": self.gesture_u2.id,
                    "action_type": "none",
                    "action_param": "",
                    "is_active": False,
                },
                format="json",
                **self.auth2,
            ).status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertEqual(
            self.client.patch(url, {"action_param": "Hacked"}, format="json", **self.auth2).status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertEqual(self.client.delete(url, **self.auth2).status_code, status.HTTP_404_NOT_FOUND)

        self.mapping1.refresh_from_db()
        self.assertEqual(self.mapping1.action_param, "Ctrl+C")

    def test_non_existent_mapping_returns_404(self):
        url = reverse("gestures:gesture-mapping-detail", kwargs={"pk": 999999})
        self.assertEqual(self.client.get(url, **self.auth1).status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self.client.patch(url, {"action_param": "X"}, format="json", **self.auth1).status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self.client.delete(url, **self.auth1).status_code, status.HTTP_404_NOT_FOUND)

    def test_owner_patch_and_put_updates(self):
        url = reverse("gestures:gesture-mapping-detail", kwargs={"pk": self.mapping1.id})

        patch_res = self.client.patch(
            url,
            {"action_param": "Ctrl+V", "is_active": False},
            format="json",
            **self.auth1,
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.mapping1.refresh_from_db()
        self.assertEqual(self.mapping1.action_param, "Ctrl+V")
        self.assertFalse(self.mapping1.is_active)

        put_res = self.client.put(
            url,
            {
                "gesture_id": self.gesture2.id,
                "action_type": "mouse_click",
                "action_param": "double_left",
                "is_active": True,
            },
            format="json",
            **self.auth1,
        )
        self.assertEqual(put_res.status_code, status.HTTP_200_OK)
        self.mapping1.refresh_from_db()
        self.assertEqual(self.mapping1.gesture_id, self.gesture2.id)
        self.assertEqual(self.mapping1.action_type, "mouse_click")
        self.assertEqual(self.mapping1.action_param, "double_left")
        self.assertTrue(self.mapping1.is_active)

    def test_invalid_updates_and_active_mapping_invariant(self):
        url = reverse("gestures:gesture-mapping-detail", kwargs={"pk": self.mapping1.id})

        bad_action = self.client.patch(url, {"action_type": "unsupported_action"}, format="json", **self.auth1)
        self.assertEqual(bad_action.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("action_type", bad_action.data)

        bad_gesture = self.client.patch(url, {"gesture_id": self.gesture_u2.id}, format="json", **self.auth1)
        self.assertEqual(bad_gesture.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("gesture_id", bad_gesture.data)

        # Second inactive mapping on gesture1 cannot become active while mapping1 is active
        mapping2 = GestureMapping.objects.create(
            gesture=self.gesture1,
            user=self.user1,
            action_type="volume_control",
            action_param="up",
            is_active=False,
        )
        url2 = reverse("gestures:gesture-mapping-detail", kwargs={"pk": mapping2.id})

        conflict_res = self.client.patch(url2, {"is_active": True}, format="json", **self.auth1)
        self.assertEqual(conflict_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(
            "is_active" in conflict_res.data or "non_field_errors" in conflict_res.data,
            f"Unexpected 400 payload: {conflict_res.data}",
        )
        mapping2.refresh_from_db()
        self.assertFalse(mapping2.is_active)

        # Deactivating mapping1 then activating mapping2 succeeds
        self.assertEqual(
            self.client.patch(url, {"is_active": False}, format="json", **self.auth1).status_code,
            status.HTTP_200_OK,
        )
        activate_res = self.client.patch(url2, {"is_active": True}, format="json", **self.auth1)
        self.assertEqual(activate_res.status_code, status.HTTP_200_OK)
        mapping2.refresh_from_db()
        self.assertTrue(mapping2.is_active)

    def test_put_idempotency_replay_and_mismatched_key(self):
        url = reverse("gestures:gesture-mapping-detail", kwargs={"pk": self.mapping1.id})
        put_key = f"map-put-{uuid.uuid4()}"
        put_headers = {**self.auth1, "HTTP_X_IDEMPOTENCY_KEY": put_key}
        put_body = {
            "gesture_id": self.gesture1.id,
            "action_type": "volume_control",
            "action_param": "mute",
            "is_active": True,
        }

        r1 = self.client.put(url, put_body, format="json", **put_headers)
        self.assertEqual(r1.status_code, status.HTTP_200_OK)
        self.assertEqual(r1.data["action_param"], "mute")

        r2 = self.client.put(url, put_body, format="json", **put_headers)
        self.assertEqual(r2.status_code, status.HTTP_200_OK)
        self.assertEqual(r2.get("Idempotent-Replay"), "true")
        self.assertEqual(r2.data["action_param"], "mute")

        r_mismatch = self.client.put(
            url,
            {**put_body, "action_param": "unmute"},
            format="json",
            **put_headers,
        )
        self.assertEqual(r_mismatch.status_code, status.HTTP_422_UNPROCESSABLE_ENTITY)

    def test_patch_idempotency_replay_and_mismatched_key(self):
        url = reverse("gestures:gesture-mapping-detail", kwargs={"pk": self.mapping1.id})
        patch_key = f"map-patch-{uuid.uuid4()}"
        patch_headers = {**self.auth1, "HTTP_X_IDEMPOTENCY_KEY": patch_key}
        patch_body = {"action_param": "Alt+Tab"}

        p1 = self.client.patch(url, patch_body, format="json", **patch_headers)
        self.assertEqual(p1.status_code, status.HTTP_200_OK)
        self.assertEqual(p1.data["action_param"], "Alt+Tab")

        p2 = self.client.patch(url, patch_body, format="json", **patch_headers)
        self.assertEqual(p2.status_code, status.HTTP_200_OK)
        self.assertEqual(p2.get("Idempotent-Replay"), "true")
        self.assertEqual(p2.data["action_param"], "Alt+Tab")

        p_mismatch = self.client.patch(url, {"action_param": "Alt+F4"}, format="json", **patch_headers)
        self.assertEqual(p_mismatch.status_code, status.HTTP_422_UNPROCESSABLE_ENTITY)
        self.mapping1.refresh_from_db()
        self.assertEqual(self.mapping1.action_param, "Alt+Tab")

    def test_delete_idempotency_replay_and_mismatched_key(self):
        url = reverse("gestures:gesture-mapping-detail", kwargs={"pk": self.mapping1.id})
        del_key = f"map-del-{uuid.uuid4()}"
        del_headers = {**self.auth1, "HTTP_X_IDEMPOTENCY_KEY": del_key}

        d1 = self.client.delete(url, **del_headers)
        self.assertEqual(d1.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(d1.content, b"")
        self.assertFalse(GestureMapping.objects.filter(id=self.mapping1.id).exists())

        d2 = self.client.delete(url, **del_headers)
        self.assertEqual(d2.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(d2.get("Idempotent-Replay"), "true")
        self.assertIsNone(d2.data)
        self.assertEqual(d2.content, b"")
        self.assertEqual(
            OutboxMessage.objects.filter(
                event_type="mapping.deleted",
                payload__uuid=str(self.mapping1.uuid),
            ).count(),
            1,
        )

        d_mismatch = self.client.delete(url, {"unexpected": "payload"}, format="json", **del_headers)
        self.assertEqual(d_mismatch.status_code, status.HTTP_422_UNPROCESSABLE_ENTITY)

    def test_other_inherited_viewsets_post_and_patch_idempotency(self):
        # 1. GestureViewSet: POST and PATCH with X-Idempotency-Key
        g_list_url = reverse("gestures:gesture-list")
        g_post_key = f"g-post-{uuid.uuid4()}"
        g_post_headers = {**self.auth1, "HTTP_X_IDEMPOTENCY_KEY": g_post_key}
        g_post_body = {"name": "Pinch", "description": "Initial"}

        gp1 = self.client.post(g_list_url, g_post_body, format="json", **g_post_headers)
        self.assertEqual(gp1.status_code, status.HTTP_201_CREATED)
        gp2 = self.client.post(g_list_url, g_post_body, format="json", **g_post_headers)
        self.assertEqual(gp2.status_code, status.HTTP_201_CREATED)
        self.assertEqual(gp2.get("Idempotent-Replay"), "true")
        self.assertEqual(gp2.data["id"], gp1.data["id"])
        self.assertEqual(
            self.client.post(g_list_url, {"name": "Other"}, format="json", **g_post_headers).status_code,
            status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

        g_detail_url = reverse("gestures:gesture-detail", kwargs={"pk": gp1.data["id"]})
        g_patch_key = f"g-patch-{uuid.uuid4()}"
        g_patch_headers = {**self.auth1, "HTTP_X_IDEMPOTENCY_KEY": g_patch_key}
        g_patch_body = {"description": "Patched Description"}

        g1 = self.client.patch(g_detail_url, g_patch_body, format="json", **g_patch_headers)
        self.assertEqual(g1.status_code, status.HTTP_200_OK)
        self.assertEqual(g1.data["description"], "Patched Description")
        g2 = self.client.patch(g_detail_url, g_patch_body, format="json", **g_patch_headers)
        self.assertEqual(g2.status_code, status.HTTP_200_OK)
        self.assertEqual(g2.get("Idempotent-Replay"), "true")
        self.assertEqual(
            self.client.patch(g_detail_url, {"description": "Tampered"}, format="json", **g_patch_headers).status_code,
            status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

        # 2. DeviceViewSet: POST and PATCH with X-Idempotency-Key
        d_list_url = reverse("devices:device-list")
        d_post_key = f"d-post-{uuid.uuid4()}"
        d_post_headers = {**self.auth1, "HTTP_X_IDEMPOTENCY_KEY": d_post_key}
        d_post_body = {"device_name": "Desktop One", "device_type": "desktop"}

        dp1 = self.client.post(d_list_url, d_post_body, format="json", **d_post_headers)
        self.assertEqual(dp1.status_code, status.HTTP_201_CREATED)
        dp2 = self.client.post(d_list_url, d_post_body, format="json", **d_post_headers)
        self.assertEqual(dp2.status_code, status.HTTP_201_CREATED)
        self.assertEqual(dp2.get("Idempotent-Replay"), "true")
        self.assertEqual(dp2.data["id"], dp1.data["id"])

        d_detail_url = reverse("devices:device-detail", kwargs={"pk": dp1.data["id"]})
        d_patch_key = f"d-patch-{uuid.uuid4()}"
        d_patch_headers = {**self.auth1, "HTTP_X_IDEMPOTENCY_KEY": d_patch_key}
        d_patch_body = {"device_name": "Desktop Renamed"}

        dv1 = self.client.patch(d_detail_url, d_patch_body, format="json", **d_patch_headers)
        self.assertEqual(dv1.status_code, status.HTTP_200_OK)
        self.assertEqual(dv1.data["device_name"], "Desktop Renamed")
        dv2 = self.client.patch(d_detail_url, d_patch_body, format="json", **d_patch_headers)
        self.assertEqual(dv2.status_code, status.HTTP_200_OK)
        self.assertEqual(dv2.get("Idempotent-Replay"), "true")
        self.assertEqual(
            self.client.patch(d_detail_url, {"device_name": "Tampered"}, format="json", **d_patch_headers).status_code,
            status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    def test_owner_delete_mapping_emits_outbox_tombstone(self):
        url = reverse("gestures:gesture-mapping-detail", kwargs={"pk": self.mapping1.id})
        mapping_uuid = str(self.mapping1.uuid)

        res = self.client.delete(url, **self.auth1)
        self.assertEqual(res.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(GestureMapping.objects.filter(id=self.mapping1.id).exists())

        tombstone = OutboxMessage.objects.filter(
            user=self.user1,
            event_type="mapping.deleted",
            payload__uuid=mapping_uuid,
        ).first()
        self.assertIsNotNone(tombstone)
        self.assertEqual(tombstone.status, "PENDING")
        self.assertEqual(tombstone.payload, {"uuid": mapping_uuid})


class ModelArtifactDetailApiTests(APITestCase):
    """Coverage-gap tests for api/v1/model-artifacts/<pk>/."""

    def setUp(self):
        self.user1 = User.objects.create_user(
            email="artifact_detail_u1@example.com",
            password="SecurePassword123!",
            display_name="Artifact User One",
        )
        self.user2 = User.objects.create_user(
            email="artifact_detail_u2@example.com",
            password="SecurePassword123!",
            display_name="Artifact User Two",
        )
        token1 = str(RefreshToken.for_user(self.user1).access_token)
        token2 = str(RefreshToken.for_user(self.user2).access_token)
        self.auth1 = {"HTTP_AUTHORIZATION": f"Bearer {token1}"}
        self.auth2 = {"HTTP_AUTHORIZATION": f"Bearer {token2}"}

        self.device1 = Device.objects.create(
            user=self.user1,
            device_name="Training Workstation",
            device_type="desktop",
            secret_hash="a" * 64,
            is_active=True,
        )

        common = {
            "user": self.user1,
            "pipeline_version": "v1-127d",
            "feature_dimension": 127,
            "n_samples": 50,
            "n_classes": 2,
            "knn_k": 5,
            "confidence_threshold": 0.8,
            "distance_threshold": 1.5,
            "margin_threshold": 0.2,
            "label_map": {"a": 0, "b": 1},
            "inv_label_map": {"0": "a", "1": "b"},
            "weights_checksum": "w" * 64,
            "metadata_checksum": "m" * 64,
        }

        self.pending_art = ModelArtifact.objects.create(
            device=self.device1,
            trained_on_device_name=self.device1.device_name,
            trained_on_device_uuid=self.device1.id,
            validation_status="PENDING",
            is_active=False,
            weights_path="/var/signassist/internal/pending.npz",
            **common,
        )
        self.failed_art = ModelArtifact.objects.create(
            device=self.device1,
            trained_on_device_name=self.device1.device_name,
            trained_on_device_uuid=self.device1.id,
            validation_status="FAILED",
            validation_error="Corrupted archive",
            is_active=False,
            weights_path="/var/signassist/internal/failed.npz",
            **common,
        )
        self.validated_inactive_art = ModelArtifact.objects.create(
            device=self.device1,
            trained_on_device_name=self.device1.device_name,
            trained_on_device_uuid=self.device1.id,
            validation_status="VALIDATED",
            validated_at=timezone.now(),
            is_active=False,
            weights_path="/var/signassist/internal/validated.npz",
            **common,
        )
        self.active_art = ModelArtifact.objects.create(
            device=self.device1,
            trained_on_device_name=self.device1.device_name,
            trained_on_device_uuid=self.device1.id,
            validation_status="VALIDATED",
            validated_at=timezone.now(),
            is_active=True,
            activated_at=timezone.now(),
            weights_path="/var/signassist/internal/active.npz",
            **common,
        )
        self.null_device_art = ModelArtifact.objects.create(
            device=None,
            trained_on_device_name="Deleted Device",
            trained_on_device_uuid=uuid.uuid4(),
            validation_status="VALIDATED",
            validated_at=timezone.now(),
            is_active=False,
            weights_path="/var/signassist/internal/nulldev.npz",
            **common,
        )

    def test_owner_get_artifact_detail_all_states_and_hides_weights_path(self):
        artifacts = [
            self.pending_art,
            self.failed_art,
            self.validated_inactive_art,
            self.active_art,
            self.null_device_art,
        ]
        for art in artifacts:
            url = reverse("model_artifacts:model-artifact-detail", kwargs={"pk": str(art.id)})
            res = self.client.get(url, **self.auth1)
            self.assertEqual(res.status_code, status.HTTP_200_OK)
            self.assertEqual(res.data["id"], str(art.id))
            self.assertEqual(res.data["validation_status"], art.validation_status)
            self.assertEqual(res.data["is_active"], art.is_active)
            self.assertEqual(res.data["weights_checksum"], art.weights_checksum)
            self.assertEqual(res.data["metadata_checksum"], art.metadata_checksum)
            self.assertNotIn("weights_path", res.data)

            if art.device is None:
                self.assertIsNone(res.data["device_id"])
            else:
                self.assertEqual(res.data["device_id"], str(art.device.id))

    def test_unauthenticated_and_cross_user_access_blocked(self):
        url = reverse("model_artifacts:model-artifact-detail", kwargs={"pk": str(self.active_art.id)})
        self.assertEqual(self.client.get(url).status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self.client.get(url, **self.auth2).status_code, status.HTTP_404_NOT_FOUND)

    def test_non_existent_uuid_returns_404(self):
        url = reverse("model_artifacts:model-artifact-detail", kwargs={"pk": str(uuid.uuid4())})
        res = self.client.get(url, **self.auth1)
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)

    def test_malformed_uuid_rejected_with_client_error(self):
        detail_url = reverse("model_artifacts:model-artifact-detail", kwargs={"pk": "not-a-valid-uuid"})
        validate_url = reverse("model_artifacts:model-artifact-validate", kwargs={"pk": "not-a-valid-uuid"})
        activate_url = reverse("model_artifacts:model-artifact-activate", kwargs={"pk": "not-a-valid-uuid"})

        res = self.client.get(detail_url, **self.auth1)
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self.client.post(validate_url, {}, format="json", **self.auth1).status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self.client.post(activate_url, {}, format="json", **self.auth1).status_code, status.HTTP_404_NOT_FOUND)

    def test_unsupported_write_methods_return_405(self):
        url = reverse("model_artifacts:model-artifact-detail", kwargs={"pk": str(self.pending_art.id)})
        payload = {"validation_status": "VALIDATED", "is_active": True}

        self.assertEqual(self.client.post(url, payload, format="json", **self.auth1).status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
        self.assertEqual(self.client.put(url, payload, format="json", **self.auth1).status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
        self.assertEqual(self.client.patch(url, payload, format="json", **self.auth1).status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
        self.assertEqual(self.client.delete(url, **self.auth1).status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

        self.pending_art.refresh_from_db()
        self.assertEqual(self.pending_art.validation_status, "PENDING")
        self.assertFalse(self.pending_art.is_active)


class OutboxContinuousPollingTests(TransactionTestCase):
    """
    Synchronous, bounded coverage-gap tests for process_outbox.Command.handle()
    continuous polling mode (without --once).
    """

    def setUp(self):
        self.user = User.objects.create_user(
            email="outbox_poll@example.com",
            password="SecurePassword123!",
            display_name="Outbox Polling User",
        )

    def _create_msg(self, suffix=None):
        return OutboxMessage.objects.create(
            user=self.user,
            event_type="gesture.upserted",
            payload={"id": suffix or uuid.uuid4().hex},
            dedup_key=f"poll_{suffix or uuid.uuid4().hex}",
            status="PENDING",
            process_after=timezone.now() - timedelta(seconds=5),
        )

    def test_continuous_polling_drains_multiple_batches_without_unnecessary_sleep(self):
        messages = [self._create_msg(f"batch_{i}") for i in range(5)]
        batch_results = []
        sleep_calls = []

        orig_process_batch = ProcessOutboxCommand.process_batch

        def spy_process_batch(cmd_self, batch_size):
            count = orig_process_batch(cmd_self, batch_size)
            batch_results.append((batch_size, count))
            return count

        def fake_sleep(seconds):
            sleep_calls.append(seconds)
            raise _StopPolling("Stop after idle poll")

        out = io.StringIO()
        with (
            mock.patch.object(ProcessOutboxCommand, "process_batch", autospec=True, side_effect=spy_process_batch),
            mock.patch("idempotency.management.commands.process_outbox.time.sleep", side_effect=fake_sleep),
        ):
            with self.assertRaises(_StopPolling):
                call_command("process_outbox", "--batch-size=2", "--poll-interval=7", stdout=out)

        self.assertEqual(batch_results, [(2, 2), (2, 2), (2, 1), (2, 0)])
        self.assertEqual(sleep_calls, [7])
        self.assertIn("Starting Outbox Processor (batch_size=2)...", out.getvalue())

        for msg in messages:
            msg.refresh_from_db()
            self.assertEqual(msg.status, "SENT")
            self.assertEqual(msg.attempts, 1)
            self.assertIsNotNone(msg.sent_at)

    def test_continuous_polling_idle_then_new_work_then_stop(self):
        batch_results = []
        sleep_calls = []
        created_messages = []

        orig_process_batch = ProcessOutboxCommand.process_batch

        def spy_process_batch(cmd_self, batch_size):
            count = orig_process_batch(cmd_self, batch_size)
            batch_results.append((batch_size, count))
            return count

        def fake_sleep(seconds):
            sleep_calls.append(seconds)
            if len(sleep_calls) == 1:
                created_messages.append(self._create_msg("arrived_during_sleep"))
                return
            raise _StopPolling("Stop after draining arrived work")

        out = io.StringIO()
        with (
            mock.patch.object(ProcessOutboxCommand, "process_batch", autospec=True, side_effect=spy_process_batch),
            mock.patch("idempotency.management.commands.process_outbox.time.sleep", side_effect=fake_sleep),
        ):
            with self.assertRaises(_StopPolling):
                call_command("process_outbox", "--batch-size=10", "--poll-interval=3", stdout=out)

        self.assertEqual(batch_results, [(10, 0), (10, 1), (10, 0)])
        self.assertEqual(sleep_calls, [3, 3])
        self.assertEqual(len(created_messages), 1)
        created_messages[0].refresh_from_db()
        self.assertEqual(created_messages[0].status, "SENT")
        self.assertEqual(created_messages[0].attempts, 1)

    def test_continuous_polling_connection_failure_stops_worker_and_propagates(self):
        msg = self._create_msg("conn_fail")
        out = io.StringIO()

        with (
            mock.patch.object(OutboxMessage, "save", side_effect=InterfaceError("Lost PostgreSQL connection")),
            mock.patch("idempotency.management.commands.process_outbox.time.sleep") as sleep_mock,
        ):
            with self.assertRaises(InterfaceError):
                call_command("process_outbox", "--batch-size=5", "--poll-interval=5", stdout=out)

        sleep_mock.assert_not_called()
        msg.refresh_from_db()
        self.assertEqual(msg.status, "PENDING")
        self.assertEqual(msg.attempts, 0)
        self.assertIsNone(msg.sent_at)

    def test_outbox_command_argument_validation(self):
        with self.assertRaises(CommandError):
            call_command("process_outbox", "--batch-size=0", "--once")
        with self.assertRaises(CommandError):
            call_command("process_outbox", "--batch-size=-3", "--once")
        with self.assertRaises(CommandError):
            call_command("process_outbox", "--poll-interval=-1")


class PatchAndMappingConcurrencyTests(TransactionTestCase):
    """Real PostgreSQL concurrency tests for PATCH idempotency and mapping activation."""

    def setUp(self):
        self.user = User.objects.create_user(
            email="conc_stage2@example.com",
            password="SecurePassword123!",
            display_name="Concurrency Stage2 User",
        )
        self.token = str(RefreshToken.for_user(self.user).access_token)
        self.auth = {"HTTP_AUTHORIZATION": f"Bearer {self.token}"}
        self.gesture = Gesture.objects.create(user=self.user, name="Concurrent Gesture")

    def tearDown(self):
        connections.close_all()

    def test_concurrent_duplicate_patch_idempotency_returns_409_for_second_request(self):
        mapping = GestureMapping.objects.create(
            gesture=self.gesture,
            user=self.user,
            action_type="keyboard_shortcut",
            action_param="Ctrl+A",
            is_active=True,
        )
        url = reverse("gestures:gesture-mapping-detail", kwargs={"pk": mapping.id})
        key = f"conc-patch-{uuid.uuid4()}"
        body = {"action_param": "Ctrl+Z"}
        headers = {**self.auth, "HTTP_X_IDEMPOTENCY_KEY": key}

        entered_first = threading.Event()
        second_done = threading.Event()
        orig_perform_update = GestureMappingViewSet.perform_update

        def paused_perform_update(view_self, serializer):
            if not entered_first.is_set():
                entered_first.set()
                second_done.wait(timeout=5)
            return orig_perform_update(view_self, serializer)

        outcomes = []
        errors = []

        def worker(is_first):
            connection.close()
            try:
                client = APIClient()
                if not is_first:
                    entered_first.wait(timeout=5)
                res = client.patch(url, body, format="json", **headers)
                outcomes.append(res.status_code)
            except Exception as exc:
                errors.append(exc)
            finally:
                if is_first:
                    entered_first.set()
                else:
                    second_done.set()
                connection.close()

        with mock.patch.object(GestureMappingViewSet, "perform_update", paused_perform_update):
            t1 = threading.Thread(target=worker, args=(True,))
            t2 = threading.Thread(target=worker, args=(False,))
            t1.start()
            t2.start()
            t1.join(timeout=10)
            t2.join(timeout=10)

        self.assertEqual(errors, [])
        self.assertEqual(sorted(outcomes), [status.HTTP_200_OK, status.HTTP_409_CONFLICT])
        mapping.refresh_from_db()
        self.assertEqual(mapping.action_param, "Ctrl+Z")

        # Subsequent replay succeeds with cached 200 and Idempotent-Replay header
        replay = APIClient().patch(url, body, format="json", **headers)
        self.assertEqual(replay.status_code, status.HTTP_200_OK)
        self.assertEqual(replay.get("Idempotent-Replay"), "true")

    def test_concurrent_mapping_activation_prevents_500_and_enforces_single_active(self):
        m1 = GestureMapping.objects.create(
            gesture=self.gesture,
            user=self.user,
            action_type="keyboard_shortcut",
            action_param="Ctrl+1",
            is_active=False,
        )
        m2 = GestureMapping.objects.create(
            gesture=self.gesture,
            user=self.user,
            action_type="keyboard_shortcut",
            action_param="Ctrl+2",
            is_active=False,
        )

        barrier = threading.Barrier(2)
        outcomes = []
        errors = []

        def activate_worker(mapping_id):
            connection.close()
            try:
                client = APIClient()
                url = reverse("gestures:gesture-mapping-detail", kwargs={"pk": mapping_id})
                barrier.wait(timeout=5)
                res = client.patch(url, {"is_active": True}, format="json", **self.auth)
                outcomes.append(res.status_code)
            except Exception as exc:
                errors.append(exc)
            finally:
                connection.close()

        t1 = threading.Thread(target=activate_worker, args=(m1.id,))
        t2 = threading.Thread(target=activate_worker, args=(m2.id,))
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)

        self.assertEqual(errors, [], f"Unexpected unhandled exceptions: {errors}")
        self.assertEqual(len(outcomes), 2)
        for code in outcomes:
            self.assertIn(code, (status.HTTP_200_OK, status.HTTP_400_BAD_REQUEST, status.HTTP_409_CONFLICT))
        self.assertIn(status.HTTP_200_OK, outcomes)
        self.assertEqual(GestureMapping.objects.filter(gesture=self.gesture, is_active=True).count(), 1)
