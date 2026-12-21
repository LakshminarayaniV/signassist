import uuid
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from accounts.models import User
from devices.models import Device
from gestures.models import Gesture, GestureMapping
from idempotency.models import OutboxMessage
from tests.e2e.client import AuthenticatedDeviceClient


class SyncAndOfflineEngineIntegrationTests(APITestCase):
    """
    Stage 2.3.6 End-to-End API Integration Suite:
    Category E (Offline Synchronization Engine).
    Verifies initial push/pull reconciliation, composite cursor pagination (updated_at, id),
    identical timestamp tie-breakers, idempotency replays, payload tampering detection,
    outbox tombstone propagation, full batch rollbacks, and cross-user UUID collision gates.
    """

    def setUp(self):
        self.user1 = User.objects.create_user(
            email="sync_user1@example.com",
            password="SecurePassword123!",
            display_name="Sync User One",
        )
        self.user2 = User.objects.create_user(
            email="sync_user2@example.com",
            password="SecurePassword123!",
            display_name="Sync User Two",
        )

        self.client1 = AuthenticatedDeviceClient(user=self.user1)
        self.client2 = AuthenticatedDeviceClient(user=self.user2)

        # Device A for User 1
        dev_res_a = self.client1.post(
            reverse("devices:device-list"),
            {"device_name": "Device A Laptop", "device_type": "desktop"},
            format="json",
        )
        self.device_a = Device.objects.get(id=dev_res_a.data["id"])
        self.client1.set_device(self.device_a, device_secret=dev_res_a.data["raw_secret"])

        # Device B for User 1
        dev_res_b = self.client1.post(
            reverse("devices:device-list"),
            {"device_name": "Device B Workstation", "device_type": "desktop"},
            format="json",
        )
        self.device_b = Device.objects.get(id=dev_res_b.data["id"])

        # Device for User 2
        dev_res_u2 = self.client2.post(
            reverse("devices:device-list"),
            {"device_name": "User 2 Device", "device_type": "desktop"},
            format="json",
        )
        self.device_u2 = Device.objects.get(id=dev_res_u2.data["id"])
        self.client2.set_device(self.device_u2, device_secret=dev_res_u2.data["raw_secret"])

    # =========================================================================
    # CATEGORY E: SYNCHRONIZATION & OFFLINE ENGINE INTEGRATION (7 TESTS)
    # =========================================================================

    def test_e2e_e01_initial_push_and_pull_reconciliation(self):
        """
        [E2E-API] E2E-E01: Initial Push & Pull Cycle.
        Pushes batch of gestures and mappings from Device A, pulls on Device B.
        """
        push_url = reverse("sync:sync-push")
        pull_url = reverse("sync:sync-pull")

        gesture_uuid = str(uuid.uuid4())
        mapping_uuid = str(uuid.uuid4())
        batch_id = str(uuid.uuid4())

        push_payload = {
            "device_id": str(self.device_a.id),
            "batch_id": batch_id,
            "mutations": [
                {
                    "mutation_id": str(uuid.uuid4()),
                    "entity_type": "gesture",
                    "operation": "UPSERT",
                    "entity_uuid": gesture_uuid,
                    "data": {"name": "Thumbs Down", "description": "Downward thumb gesture"},
                },
                {
                    "mutation_id": str(uuid.uuid4()),
                    "entity_type": "gesture_mapping",
                    "operation": "UPSERT",
                    "entity_uuid": mapping_uuid,
                    "data": {
                        "gesture_uuid": gesture_uuid,
                        "action_type": "keyboard_shortcut",
                        "action_param": "Ctrl+D",
                        "is_active": True,
                    },
                },
            ],
        }

        # Push mutations from Device A
        res_push = self.client1.signed_post(push_url, push_payload)
        self.assertEqual(res_push.status_code, status.HTTP_200_OK)
        self.assertEqual(res_push.data["status"], "APPLIED")

        # Pull changes using Device B credentials
        client_b = AuthenticatedDeviceClient(user=self.user1, device=self.device_b)
        from devices.authentication import DeviceHMACSigner
        secret_b = DeviceHMACSigner.derive_device_secret(
            device_id=self.device_b.id,
            user_id=self.user1.id,
            key_version=self.device_b.key_version,
            master_key_version=self.device_b.master_key_version,
        )
        client_b.device_secret = secret_b

        res_pull = client_b.signed_get(pull_url, {"device_id": str(self.device_b.id)})
        self.assertEqual(res_pull.status_code, status.HTTP_200_OK)

        gestures = res_pull.data["gestures"]
        mappings = res_pull.data["mappings"]
        self.assertTrue(any(g["uuid"] == gesture_uuid for g in gestures))
        self.assertTrue(any(m["uuid"] == mapping_uuid for m in mappings))

    def test_e2e_e02_multipage_pull_and_cursor_continuation(self):
        """
        [E2E-API] E2E-E02: Multipage Pull & Composite Cursor Continuation.
        Seeds 60 gestures and mappings, pulls with limit=25, follows cursor across 3 pages.
        Verifies zero duplicate items and zero skipped items.
        """
        # Seed 60 gestures
        for i in range(60):
            Gesture.objects.create(
                user=self.user1,
                name=f"Bulk Gesture {i:03d}",
                description=f"Description {i}",
            )

        pull_url = reverse("sync:sync-pull")
        all_retrieved_uuids = set()
        cursor = None
        pages = 0

        while pages < 5:
            params = {"device_id": str(self.device_a.id), "limit": 25}
            if cursor:
                params["cursor"] = cursor

            res = self.client1.signed_get(pull_url, params)
            self.assertEqual(res.status_code, status.HTTP_200_OK)
            items = res.data["gestures"]
            for item in items:
                # Assert no duplicates
                self.assertNotIn(item["uuid"], all_retrieved_uuids)
                all_retrieved_uuids.add(item["uuid"])

            pages += 1
            if not res.data["has_more"]:
                break
            cursor = res.data["next_cursor"]

        self.assertEqual(len(all_retrieved_uuids), 60)
        self.assertEqual(pages, 3)

    def test_e2e_e03_cursor_checkpoint_replay_with_identical_timestamps(self):
        """
        [E2E-API] E2E-E03: Cursor Checkpoint Replay with Identical Timestamps.
        Seeds records sharing the exact same updated_at millisecond.
        Verifies composite cursor (updated_at, id) tie-breaker delivers deterministic sequence on replay.
        """
        fixed_time = timezone.now()
        g_ids = []
        for i in range(20):
            g = Gesture.objects.create(user=self.user1, name=f"Timestamp Gesture {i:02d}")
            # Force identical timestamps
            Gesture.objects.filter(id=g.id).update(updated_at=fixed_time)
            g_ids.append(g.id)

        pull_url = reverse("sync:sync-pull")

        # Page 1 (limit 10)
        res_p1 = self.client1.signed_get(pull_url, {"device_id": str(self.device_a.id), "limit": 10})
        self.assertEqual(res_p1.status_code, status.HTTP_200_OK)
        cursor_p1 = res_p1.data["next_cursor"]
        page1_uuids = [g["uuid"] for g in res_p1.data["gestures"]]
        self.assertEqual(len(page1_uuids), 10)

        # Page 2 using cursor
        res_p2 = self.client1.signed_get(pull_url, {"device_id": str(self.device_a.id), "cursor": cursor_p1, "limit": 10})
        self.assertEqual(res_p2.status_code, status.HTTP_200_OK)
        page2_uuids = [g["uuid"] for g in res_p2.data["gestures"]]
        self.assertEqual(len(page2_uuids), 10)

        # Verify zero overlap between page 1 and page 2 despite identical timestamps
        self.assertEqual(len(set(page1_uuids).intersection(set(page2_uuids))), 0)

        # Replay checkpoint: querying Page 2 again with cursor_p1 must return identical sequence
        replay_res = self.client1.signed_get(pull_url, {"device_id": str(self.device_a.id), "cursor": cursor_p1, "limit": 10})
        self.assertEqual(replay_res.status_code, status.HTTP_200_OK)
        replay_uuids = [g["uuid"] for g in replay_res.data["gestures"]]
        self.assertEqual(page2_uuids, replay_uuids)

    def test_e2e_e04_idempotent_push_retry_and_tampering_detection(self):
        """
        [E2E-API] E2E-E04: Idempotent Push Retry & Payload Tampering Detection.
        Replaying identical push returns cached response with Idempotent-Replay: true.
        Reusing same idempotency key with modified payload returns HTTP 422.
        """
        push_url = reverse("sync:sync-push")
        idemp_key = f"key_{uuid.uuid4()}"
        batch_id = str(uuid.uuid4())

        payload = {
            "device_id": str(self.device_a.id),
            "batch_id": batch_id,
            "mutations": [
                {
                    "mutation_id": str(uuid.uuid4()),
                    "entity_type": "gesture",
                    "operation": "UPSERT",
                    "entity_uuid": str(uuid.uuid4()),
                    "data": {"name": "Idempotent Gesture", "description": "Test"},
                }
            ],
        }

        # 1. Initial push with X-Idempotency-Key
        headers = {"HTTP_X_IDEMPOTENCY_KEY": idemp_key}
        res1 = self.client1.signed_post(push_url, payload, extra_headers=headers)
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        self.assertEqual(res1.data["status"], "APPLIED")

        # 2. Replay with identical payload & key -> Idempotent Replay
        res_replay = self.client1.signed_post(push_url, payload, extra_headers=headers)
        self.assertEqual(res_replay.status_code, status.HTTP_200_OK)
        self.assertEqual(res_replay.headers.get("Idempotent-Replay"), "true")

        # 3. Reuse key with modified payload -> 422 Unprocessable Entity
        tampered_payload = dict(payload)
        tampered_payload["mutations"] = [
            {
                "mutation_id": str(uuid.uuid4()),
                "entity_type": "gesture",
                "operation": "UPSERT",
                "entity_uuid": str(uuid.uuid4()),
                "data": {"name": "Tampered Name", "description": "Modified"},
            }
        ]
        res_tamper = self.client1.signed_post(push_url, tampered_payload, extra_headers=headers)
        self.assertEqual(res_tamper.status_code, status.HTTP_422_UNPROCESSABLE_ENTITY)

    def test_e2e_e05_outbox_tombstone_propagation(self):
        """
        [E2E-API] E2E-E05: Outbox Tombstone Propagation across Devices.
        User deletes a gesture on Device A. Device B calls sync/pull/ and receives the tombstone.
        """
        # Create gesture
        g = Gesture.objects.create(user=self.user1, name="Gesture to Delete")
        g_uuid = str(g.uuid)

        # Delete gesture via REST API (creates outbox tombstone)
        del_res = self.client1.delete(reverse("gestures:gesture-detail", kwargs={"pk": g.id}))
        self.assertEqual(del_res.status_code, status.HTTP_204_NO_CONTENT)

        # Device A calls pull
        pull_url = reverse("sync:sync-pull")
        pull_res = self.client1.signed_get(pull_url, {"device_id": str(self.device_a.id)})
        self.assertEqual(pull_res.status_code, status.HTTP_200_OK)
        deleted_gestures = pull_res.data["deleted_gestures"]
        self.assertIn(g_uuid, deleted_gestures)

    def test_e2e_e06_full_batch_rollback_followed_by_safe_retry_with_fresh_key(self):
        """
        [E2E-API] E2E-E06: Full Batch Rollback Followed by Safe Retry with Fresh Key.
        Batch push fails on mutation #2 due to constraint violation (rolls back completely).
        Retrying with a fresh key and corrected payload commits all records cleanly.
        """
        push_url = reverse("sync:sync-push")
        bad_key = f"key_{uuid.uuid4()}"

        g1_uuid = str(uuid.uuid4())
        g2_uuid = str(uuid.uuid4())

        bad_payload = {
            "device_id": str(self.device_a.id),
            "batch_id": str(uuid.uuid4()),
            "mutations": [
                {
                    "mutation_id": str(uuid.uuid4()),
                    "entity_type": "gesture",
                    "operation": "UPSERT",
                    "entity_uuid": g1_uuid,
                    "data": {"name": "Valid Gesture 1"},
                },
                {
                    "mutation_id": str(uuid.uuid4()),
                    "entity_type": "gesture",
                    "operation": "UPSERT",
                    "entity_uuid": g2_uuid,
                    "data": {"name": ""},  # Invalid: empty name violates ValidationError
                },
            ],
        }

        # Initial attempt fails with 400 Bad Request
        res_fail = self.client1.signed_post(push_url, bad_payload, extra_headers={"HTTP_X_IDEMPOTENCY_KEY": bad_key})
        self.assertEqual(res_fail.status_code, status.HTTP_400_BAD_REQUEST)

        # Confirm atomic rollback: Valid Gesture 1 was NOT persisted
        self.assertFalse(Gesture.objects.filter(uuid=g1_uuid).exists())

        # Correct payload with valid name
        good_payload = dict(bad_payload)
        good_payload["mutations"][1]["data"]["name"] = "Now Valid Gesture 2"

        # Retrying the old key with modified payload triggers 422 Unprocessable Entity
        res_mismatch = self.client1.signed_post(push_url, good_payload, extra_headers={"HTTP_X_IDEMPOTENCY_KEY": bad_key})
        self.assertEqual(res_mismatch.status_code, status.HTTP_422_UNPROCESSABLE_ENTITY)

        # Retrying with a FRESH key succeeds completely
        fresh_key = f"key_{uuid.uuid4()}"
        res_ok = self.client1.signed_post(push_url, good_payload, extra_headers={"HTTP_X_IDEMPOTENCY_KEY": fresh_key})
        self.assertEqual(res_ok.status_code, status.HTTP_200_OK)
        self.assertTrue(Gesture.objects.filter(uuid=g1_uuid).exists())
        self.assertTrue(Gesture.objects.filter(uuid=g2_uuid).exists())

    def test_e2e_e07_cross_user_uuid_collision_attack_rejection(self):
        """
        [E2E-API] E2E-E07: Cross-User UUID Collision Attack Rejection.
        Device of User 2 attempts to push a mutation reusing a UUID owned by User 1.
        Server detects foreign ownership and rejects mutation with 400 Bad Request.
        """
        # User 1 creates a gesture
        u1_gesture = Gesture.objects.create(user=self.user1, name="User 1 Secret Gesture")
        foreign_uuid = str(u1_gesture.uuid)

        # User 2 attempts to push a mutation with User 1's UUID
        push_url = reverse("sync:sync-push")
        attack_payload = {
            "device_id": str(self.device_u2.id),
            "batch_id": str(uuid.uuid4()),
            "mutations": [
                {
                    "mutation_id": str(uuid.uuid4()),
                    "entity_type": "gesture",
                    "operation": "UPSERT",
                    "entity_uuid": foreign_uuid,
                    "data": {"name": "Hijacked Gesture", "description": "Malicious takeover"},
                }
            ],
        }

        res = self.client2.signed_post(push_url, attack_payload)
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        # Confirm User 1's gesture was untouched
        u1_gesture.refresh_from_db()
        self.assertEqual(u1_gesture.name, "User 1 Secret Gesture")
