import json
import uuid
import threading
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection, connections, IntegrityError, transaction
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from devices.models import Device
from gestures.models import Gesture, GestureSample, GestureMapping
from idempotency.models import IdempotencyRecord, OutboxMessage
from idempotency.services import (
    IdempotencyService,
    MismatchedPayloadError,
    ConcurrentRequestError,
    StaleWorkerError,
)
from model_artifacts.models import ModelArtifact
from tests.helpers import generate_device_hmac_headers

User = get_user_model()


class AutoHmacAPIClient(APIClient):
    def post(self, path, data=None, format=None, content_type=None, follow=False, **extra):
        if path and "/api/v1/sync/push/" in path and "HTTP_X_DEVICE_ID" not in extra:
            if isinstance(data, dict) and "device_id" in data:
                try:
                    dev = Device.objects.get(id=data["device_id"])
                    hmac_headers = generate_device_hmac_headers(dev, "POST", path, body=data)
                    extra.update(hmac_headers)
                except Exception:
                    pass
        return super().post(path, data=data, format=format, content_type=content_type, follow=follow, **extra)

    def get(self, path, data=None, follow=False, **extra):
        if path and "/api/v1/sync/pull/" in path and "HTTP_X_DEVICE_ID" not in extra:
            if isinstance(data, dict) and "device_id" in data:
                try:
                    dev = Device.objects.get(id=data["device_id"])
                    hmac_headers = generate_device_hmac_headers(dev, "GET", path, query_params=data)
                    extra.update(hmac_headers)
                except Exception:
                    pass
        return super().get(path, data=data, follow=follow, **extra)



class SyncAndIdempotencyUnitTests(TestCase):
    """
    Comprehensive test suite covering unit behaviors of IdempotencyService,
    SyncEngineService, and Outbox event processing.
    """

    def setUp(self):
        self.client = AutoHmacAPIClient()
        self.user1 = User.objects.create_user(
            email="sync1@signassist.local",
            password="StrongPassword123!",
            display_name="Sync User 1",
        )
        self.user2 = User.objects.create_user(
            email="sync2@signassist.local",
            password="StrongPassword123!",
            display_name="Sync User 2",
        )

        self.token1 = str(RefreshToken.for_user(self.user1).access_token)
        self.auth_headers1 = {"HTTP_AUTHORIZATION": f"Bearer {self.token1}"}

        self.token2 = str(RefreshToken.for_user(self.user2).access_token)
        self.auth_headers2 = {"HTTP_AUTHORIZATION": f"Bearer {self.token2}"}

        self.device1 = Device.objects.create(
            user=self.user1,
            device_name="Primary Desktop",
            device_type="desktop",
            secret_hash="1" * 64,
            is_active=True,
            key_version=1,
            master_key_version="v1",
        )
        self.device2 = Device.objects.create(
            user=self.user2,
            device_name="Secondary Desktop",
            device_type="desktop",
            secret_hash="2" * 64,
            is_active=True,
            key_version=1,
            master_key_version="v1",
        )

    # -------------------------------------------------------------------------
    # Scenario 1: Same request submitted twice (Idempotent Replay)
    # -------------------------------------------------------------------------
    def test_same_request_submitted_twice(self):
        url = reverse("sync:sync-push")
        batch_id = str(uuid.uuid4())
        g_uuid = str(uuid.uuid4())

        payload = {
            "device_id": str(self.device1.id),
            "batch_id": batch_id,
            "mutations": [
                {
                    "mutation_id": "m1",
                    "entity_type": "gesture",
                    "operation": "UPSERT",
                    "entity_uuid": g_uuid,
                    "data": {"name": "Wave", "description": "Hand wave"},
                }
            ],
        }

        # 1. First submission
        res1 = self.client.post(url, payload, format="json", **self.auth_headers1)
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        self.assertEqual(res1.data["status"], "APPLIED")
        self.assertNotIn("Idempotent-Replay", res1.headers)

        # 2. Second submission with identical payload and key
        res2 = self.client.post(url, payload, format="json", **self.auth_headers1)
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertEqual(res2.headers.get("Idempotent-Replay"), "true")
        self.assertEqual(res2.data, res1.data)

        # Database invariant: Exactly 1 gesture created
        self.assertEqual(Gesture.objects.filter(user=self.user1, uuid=g_uuid).count(), 1)

    # -------------------------------------------------------------------------
    # Scenario 2: Same idempotency key with different payload
    # -------------------------------------------------------------------------
    def test_same_idempotency_key_with_different_payload(self):
        url = reverse("sync:sync-push")
        shared_key = str(uuid.uuid4())

        payload1 = {
            "device_id": str(self.device1.id),
            "batch_id": str(uuid.uuid4()),
            "mutations": [
                {
                    "mutation_id": "m1",
                    "entity_type": "gesture",
                    "operation": "UPSERT",
                    "entity_uuid": str(uuid.uuid4()),
                    "data": {"name": "GestureA"},
                }
            ],
        }

        payload2 = {
            "device_id": str(self.device1.id),
            "batch_id": str(uuid.uuid4()),
            "mutations": [
                {
                    "mutation_id": "m2",
                    "entity_type": "gesture",
                    "operation": "UPSERT",
                    "entity_uuid": str(uuid.uuid4()),
                    "data": {"name": "GestureB_Different"},
                }
            ],
        }

        headers = {**self.auth_headers1, "HTTP_X_IDEMPOTENCY_KEY": shared_key}

        # 1. First request succeeds
        res1 = self.client.post(url, payload1, format="json", **headers)
        self.assertEqual(res1.status_code, status.HTTP_200_OK)

        # 2. Second request with different payload rejected with 422
        res2 = self.client.post(url, payload2, format="json", **headers)
        self.assertEqual(res2.status_code, status.HTTP_422_UNPROCESSABLE_ENTITY)
        self.assertIn("different request payload", res2.data["detail"])

    # -------------------------------------------------------------------------
    # Scenario 4: Expired lease reclamation
    # -------------------------------------------------------------------------
    def test_expired_lease_reclamation(self):
        endpoint = "/api/v1/sync/push/"
        key = "lease-reclaim-key"
        payload = {"test": 123}

        # Simulate abandoned/expired processing record
        expired_time = timezone.now() - timedelta(minutes=5)
        record = IdempotencyRecord.objects.create(
            user=self.user1,
            endpoint=endpoint,
            idempotency_key=key,
            payload_hash=IdempotencyService.compute_payload_hash(payload),
            status="PROCESSING",
            lease_token="old_stale_token",
            lease_expires_at=expired_time,
        )

        # Acquire lease on expired record -> Reclaims lease
        action, rec_id, new_token, _, _ = IdempotencyService.acquire_lease(
            user=self.user1,
            endpoint=endpoint,
            idempotency_key=key,
            request_payload=payload,
        )

        self.assertEqual(action, "RECLAIMED")
        self.assertNotEqual(new_token, "old_stale_token")

        record.refresh_from_db()
        self.assertEqual(record.lease_token, new_token)
        self.assertGreater(record.lease_expires_at, timezone.now())

    # -------------------------------------------------------------------------
    # Scenario 5: Stale worker attempting to commit
    # -------------------------------------------------------------------------
    def test_stale_worker_attempting_to_commit(self):
        endpoint = "/api/v1/sync/push/"
        key = "stale-worker-key"
        payload = {"data": "foo"}

        action, rec_id, token_a, _, _ = IdempotencyService.acquire_lease(
            user=self.user1, endpoint=endpoint, idempotency_key=key, request_payload=payload
        )

        # Worker B reclaims lease
        record = IdempotencyRecord.objects.get(id=rec_id)
        record.lease_token = "token_b_reclaimed"
        record.save(update_fields=["lease_token"])

        # Stale Worker A attempts to commit with token_a
        with self.assertRaises(StaleWorkerError):
            IdempotencyService.commit_response(
                record_id=rec_id,
                lease_token=token_a,
                response_code=200,
                response_body={"msg": "success"},
            )

    # -------------------------------------------------------------------------
    # Scenario 6 & 7: Crash during processing and retry after failure
    # -------------------------------------------------------------------------
    def test_successful_retry_after_failure(self):
        endpoint = "/api/v1/sync/push/"
        key = "retry-key-fail"
        payload = {"action": "sync"}

        # First attempt acquires lease, but fails
        action, rec_id, token, _, _ = IdempotencyService.acquire_lease(
            user=self.user1, endpoint=endpoint, idempotency_key=key, request_payload=payload
        )
        IdempotencyService.fail_lease(
            record_id=rec_id, lease_token=token, response_code=400, response_body={"error": "failed"}
        )

        record = IdempotencyRecord.objects.get(id=rec_id)
        self.assertEqual(record.status, "FAILED")

        # Retry with identical payload reclaims lease and successfully completes
        action2, rec_id2, token2, _, _ = IdempotencyService.acquire_lease(
            user=self.user1, endpoint=endpoint, idempotency_key=key, request_payload=payload
        )
        self.assertEqual(action2, "ACQUIRED")
        IdempotencyService.commit_response(
            record_id=rec_id2, lease_token=token2, response_code=200, response_body={"result": "ok"}
        )

        record.refresh_from_db()
        self.assertEqual(record.status, "COMPLETED")
        self.assertEqual(record.response_code, 200)

    # -------------------------------------------------------------------------
    # Scenario 8: Duplicate sync batch upload
    # -------------------------------------------------------------------------
    def test_duplicate_sync_batch_upload(self):
        url = reverse("sync:sync-push")
        b_id = str(uuid.uuid4())
        g_uuid = str(uuid.uuid4())
        s_uuid = str(uuid.uuid4())

        payload = {
            "device_id": str(self.device1.id),
            "batch_id": b_id,
            "mutations": [
                {
                    "mutation_id": "m1",
                    "entity_type": "gesture",
                    "operation": "UPSERT",
                    "entity_uuid": g_uuid,
                    "data": {"name": "ThumbsUp"},
                },
                {
                    "mutation_id": "m2",
                    "entity_type": "gesture_sample",
                    "operation": "UPSERT",
                    "entity_uuid": s_uuid,
                    "data": {
                        "gesture_uuid": g_uuid,
                        "landmarks_json": [[[0.1, 0.1, 0.1]] * 21],
                    },
                },
            ],
        }

        res1 = self.client.post(url, payload, format="json", **self.auth_headers1)
        self.assertEqual(res1.status_code, status.HTTP_200_OK)

        res2 = self.client.post(url, payload, format="json", **self.auth_headers1)
        self.assertEqual(res2.status_code, status.HTTP_200_OK)

        self.assertEqual(Gesture.objects.filter(uuid=g_uuid).count(), 1)
        self.assertEqual(GestureSample.objects.filter(uuid=s_uuid).count(), 1)

    # -------------------------------------------------------------------------
    # Scenario 9: Partial batch failure and atomic rollback
    # -------------------------------------------------------------------------
    def test_partial_batch_failure_and_rollback(self):
        url = reverse("sync:sync-push")
        g_uuid = str(uuid.uuid4())
        non_existent_gesture = str(uuid.uuid4())

        payload = {
            "device_id": str(self.device1.id),
            "batch_id": str(uuid.uuid4()),
            "mutations": [
                {
                    "mutation_id": "m1",
                    "entity_type": "gesture",
                    "operation": "UPSERT",
                    "entity_uuid": g_uuid,
                    "data": {"name": "ValidGesture"},
                },
                {
                    "mutation_id": "m2",
                    "entity_type": "gesture_sample",
                    "operation": "UPSERT",
                    "entity_uuid": str(uuid.uuid4()),
                    "data": {
                        "gesture_uuid": non_existent_gesture,  # Does not exist -> Fails!
                        "landmarks_json": [[[0.0, 0.0, 0.0]] * 21],
                    },
                },
            ],
        }

        res = self.client.post(url, payload, format="json", **self.auth_headers1)
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        # Atomic rollback verification: ValidGesture must NOT have been saved
        self.assertFalse(Gesture.objects.filter(uuid=g_uuid).exists())

    # -------------------------------------------------------------------------
    # Scenario 10: Offline changes synchronized after reconnect
    # -------------------------------------------------------------------------
    def test_offline_changes_synchronized_after_reconnect(self):
        url = reverse("sync:sync-push")
        g1_uuid = str(uuid.uuid4())
        g2_uuid = str(uuid.uuid4())
        s1_uuid = str(uuid.uuid4())
        m1_uuid = str(uuid.uuid4())

        payload = {
            "device_id": str(self.device1.id),
            "batch_id": str(uuid.uuid4()),
            "mutations": [
                {
                    "mutation_id": "m1",
                    "entity_type": "gesture",
                    "operation": "UPSERT",
                    "entity_uuid": g1_uuid,
                    "data": {"name": "Fist"},
                },
                {
                    "mutation_id": "m2",
                    "entity_type": "gesture",
                    "operation": "UPSERT",
                    "entity_uuid": g2_uuid,
                    "data": {"name": "Palm"},
                },
                {
                    "mutation_id": "m3",
                    "entity_type": "gesture_sample",
                    "operation": "UPSERT",
                    "entity_uuid": s1_uuid,
                    "data": {
                        "gesture_uuid": g1_uuid,
                        "landmarks_json": [[[0.2, 0.2, 0.2]] * 21],
                    },
                },
                {
                    "mutation_id": "m4",
                    "entity_type": "gesture_mapping",
                    "operation": "UPSERT",
                    "entity_uuid": m1_uuid,
                    "data": {
                        "gesture_uuid": g2_uuid,
                        "action_type": "hotkey",
                        "action_param": "ctrl+v",
                        "is_active": True,
                    },
                },
            ],
        }

        res = self.client.post(url, payload, format="json", **self.auth_headers1)
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        self.assertTrue(Gesture.objects.filter(uuid=g1_uuid).exists())
        self.assertTrue(Gesture.objects.filter(uuid=g2_uuid).exists())
        self.assertTrue(GestureSample.objects.filter(uuid=s1_uuid).exists())
        self.assertTrue(GestureMapping.objects.filter(uuid=m1_uuid).exists())

    # -------------------------------------------------------------------------
    # Scenario 11: Pagination and checkpoint recovery (Fixed F-01, F-04, F-07)
    # -------------------------------------------------------------------------
    def test_pagination_and_checkpoint_recovery(self):
        # Create 25 gestures with identical timestamps inside single transaction
        created_names = []
        with transaction.atomic():
            for i in range(25):
                name = f"SyncGesture_{i:02d}"
                Gesture.objects.create(user=self.user1, name=name)
                created_names.append(name)

        url = reverse("sync:sync-pull")

        # 1. Page 1 (limit 10)
        res1 = self.client.get(url, {"device_id": str(self.device1.id), "limit": 10}, **self.auth_headers1)
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        self.assertEqual(len(res1.data["gestures"]), 10)
        self.assertTrue(res1.data["has_more"])
        cursor1 = res1.data["next_cursor"]
        page1_names = [g["name"] for g in res1.data["gestures"]]

        # 2. Page 2 (limit 10) using cursor1
        res2 = self.client.get(url, {"device_id": str(self.device1.id), "cursor": cursor1, "limit": 10}, **self.auth_headers1)
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertEqual(len(res2.data["gestures"]), 10)
        self.assertTrue(res2.data["has_more"])
        cursor2 = res2.data["next_cursor"]
        page2_names = [g["name"] for g in res2.data["gestures"]]

        # Disjoint check: Zero overlap between Page 1 and Page 2
        self.assertEqual(set(page1_names).intersection(set(page2_names)), set())

        # 3. Concurrent update / insertion during active pagination
        new_gesture = Gesture.objects.create(user=self.user1, name="ConcurrentGesture_New")

        # 4. Page 3 using cursor2
        res3 = self.client.get(url, {"device_id": str(self.device1.id), "cursor": cursor2, "limit": 10}, **self.auth_headers1)
        self.assertEqual(res3.status_code, status.HTTP_200_OK)
        page3_names = [g["name"] for g in res3.data["gestures"]]
        # 5 remaining from initial 25 + 1 concurrent = 6 gestures
        self.assertEqual(len(page3_names), 6)
        self.assertFalse(res3.data["has_more"])

        # Complete reconciliation: All 26 unique gestures received exactly once
        all_retrieved = page1_names + page2_names + page3_names
        self.assertEqual(len(all_retrieved), 26)
        self.assertEqual(len(set(all_retrieved)), 26)
        self.assertEqual(set(all_retrieved), set(created_names + ["ConcurrentGesture_New"]))

        # 5. Checkpoint recovery check: Replay from cursor1 gives identical Page 2
        res2_replay = self.client.get(url, {"device_id": str(self.device1.id), "cursor": cursor1, "limit": 10}, **self.auth_headers1)
        self.assertEqual(res2_replay.status_code, status.HTTP_200_OK)
        replay_page2_names = [g["name"] for g in res2_replay.data["gestures"]]
        self.assertEqual(page2_names, replay_page2_names)

    # -------------------------------------------------------------------------
    # Scenario 11B: Cross-User UUID Collision Rejection (Fixed F-06)
    # -------------------------------------------------------------------------
    def test_cross_user_uuid_collision_rejection(self):
        url = reverse("sync:sync-push")
        shared_uuid = str(uuid.uuid4())

        # 1. User 1 successfully uploads gesture sample with shared_uuid
        g1 = Gesture.objects.create(user=self.user1, name="User1_Gesture")
        payload1 = {
            "device_id": str(self.device1.id),
            "batch_id": str(uuid.uuid4()),
            "mutations": [
                {
                    "mutation_id": "m1",
                    "entity_type": "gesture_sample",
                    "operation": "UPSERT",
                    "entity_uuid": shared_uuid,
                    "data": {
                        "gesture_uuid": str(g1.uuid),
                        "landmarks_json": [[[0.1, 0.1, 0.1]] * 21],
                    },
                }
            ],
        }
        res1 = self.client.post(url, payload1, format="json", **self.auth_headers1)
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        self.assertTrue(GestureSample.objects.filter(uuid=shared_uuid, user=self.user1).exists())

        # 2. User 2 attempts to upload sample using User 1's sample UUID -> Rejection (400)
        g2 = Gesture.objects.create(user=self.user2, name="User2_Gesture")
        payload2 = {
            "device_id": str(self.device2.id),
            "batch_id": str(uuid.uuid4()),
            "mutations": [
                {
                    "mutation_id": "m2",
                    "entity_type": "gesture_sample",
                    "operation": "UPSERT",
                    "entity_uuid": shared_uuid,
                    "data": {
                        "gesture_uuid": str(g2.uuid),
                        "landmarks_json": [[[0.9, 0.9, 0.9]] * 21],
                    },
                }
            ],
        }
        res2 = self.client.post(url, payload2, format="json", **self.auth_headers2)
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("belongs to another user", res2.data["detail"])

        # User 1's sample is completely intact
        sample = GestureSample.objects.get(uuid=shared_uuid)
        self.assertEqual(sample.user, self.user1)

    # -------------------------------------------------------------------------
    # Scenario 11C: Direct REST Deletion Emits Sync Tombstone (Fixed F-05)
    # -------------------------------------------------------------------------
    def test_rest_deletion_emits_sync_tombstone(self):
        gesture = Gesture.objects.create(user=self.user1, name="To_Delete_Gesture")
        g_uuid = str(gesture.uuid)

        # Direct REST DELETE via /api/v1/gestures/<id>/
        url = reverse("gestures:gesture-detail", kwargs={"pk": gesture.id})
        res = self.client.delete(url, **self.auth_headers1)
        self.assertEqual(res.status_code, status.HTTP_204_NO_CONTENT)

        # Verify OutboxMessage tombstone exists
        tombstone = OutboxMessage.objects.filter(
            user=self.user1,
            event_type="gesture.deleted",
            payload__uuid=g_uuid,
        ).first()
        self.assertIsNotNone(tombstone)

        # Verify Sync Pull returns this tombstone
        pull_url = reverse("sync:sync-pull")
        pull_res = self.client.get(pull_url, {"device_id": str(self.device1.id)}, **self.auth_headers1)
        self.assertEqual(pull_res.status_code, status.HTTP_200_OK)
        self.assertIn(g_uuid, pull_res.data["deleted_gestures"])

    # -------------------------------------------------------------------------
    # Scenario 11D: Standard REST Endpoint Idempotency Support (Fixed F-03)
    # -------------------------------------------------------------------------
    def test_rest_endpoint_idempotency_support(self):
        url = reverse("gestures:gesture-list")
        key = f"rest-key-{uuid.uuid4()}"
        payload = {"name": "RestIdempGesture", "description": "Test"}
        headers = {**self.auth_headers1, "HTTP_X_IDEMPOTENCY_KEY": key}

        # 1. First POST creates gesture
        res1 = self.client.post(url, payload, format="json", **headers)
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)
        g_id = res1.data["id"]

        # 2. Replay with identical key & payload returns cached 201 with Idempotent-Replay header
        res2 = self.client.post(url, payload, format="json", **headers)
        self.assertEqual(res2.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res2.get("Idempotent-Replay"), "true")
        self.assertEqual(res2.data["id"], g_id)

        # Database has exactly ONE gesture with that name
        self.assertEqual(Gesture.objects.filter(user=self.user1, name="RestIdempGesture").count(), 1)

        # 3. Replay with same key but different payload returns 422 Unprocessable Entity
        payload_diff = {"name": "TamperedName", "description": "Diff"}
        res3 = self.client.post(url, payload_diff, format="json", **headers)
        self.assertEqual(res3.status_code, status.HTTP_422_UNPROCESSABLE_ENTITY)


    # -------------------------------------------------------------------------
    # Scenario 13: Cross-user synchronization rejection
    # -------------------------------------------------------------------------
    def test_cross_user_synchronization_rejection(self):
        url = reverse("sync:sync-push")
        # User 2 attempts to use User 1's device
        payload = {
            "device_id": str(self.device1.id),
            "batch_id": str(uuid.uuid4()),
            "mutations": [
                {
                    "mutation_id": "m1",
                    "entity_type": "gesture",
                    "operation": "UPSERT",
                    "entity_uuid": str(uuid.uuid4()),
                    "data": {"name": "HackedGesture"},
                }
            ],
        }

        res = self.client.post(url, payload, format="json", **self.auth_headers2)
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("does not belong", res.data["detail"])

    # -------------------------------------------------------------------------
    # Scenario 14: Device revocation during synchronization
    # -------------------------------------------------------------------------
    def test_device_revocation_during_synchronization(self):
        self.device1.is_active = False
        self.device1.save(update_fields=["is_active"])

        url = reverse("sync:sync-push")
        payload = {
            "device_id": str(self.device1.id),
            "batch_id": str(uuid.uuid4()),
            "mutations": [
                {
                    "mutation_id": "m1",
                    "entity_type": "gesture",
                    "operation": "UPSERT",
                    "entity_uuid": str(uuid.uuid4()),
                    "data": {"name": "Test"},
                }
            ],
        }

        res = self.client.post(url, payload, format="json", **self.auth_headers1)
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("revoked", res.data["detail"])

    # -------------------------------------------------------------------------
    # Scenario 15: Duplicate outbox event prevention
    # -------------------------------------------------------------------------
    def test_duplicate_outbox_event_prevention(self):
        dedup_key = "unique-event-123"
        OutboxMessage.objects.create(
            user=self.user1,
            event_type="test.event",
            payload={"msg": 1},
            dedup_key=dedup_key,
        )

        with self.assertRaises(IntegrityError):
            OutboxMessage.objects.create(
                user=self.user1,
                event_type="test.event",
                payload={"msg": 2},
                dedup_key=dedup_key,
            )

    # -------------------------------------------------------------------------
    # Scenario 16: Recovery of abandoned outbox processing
    # -------------------------------------------------------------------------
    def test_recovery_of_abandoned_outbox_processing(self):
        msg = OutboxMessage.objects.create(
            user=self.user1,
            event_type="gesture.created",
            payload={"id": "abc"},
            dedup_key="outbox-recovery-key",
            status="PENDING",
            process_after=timezone.now() - timedelta(minutes=10),
        )

        # Run outbox processor command
        call_command("process_outbox", "--once")

        msg.refresh_from_db()
        self.assertEqual(msg.status, "SENT")
        self.assertIsNotNone(msg.sent_at)
        self.assertEqual(msg.attempts, 1)


class SyncPostgreSQLConcurrencyTests(TransactionTestCase):
    """
    Tests requiring real multi-threaded PostgreSQL concurrency, row-level locking,
    and SSI conflict resolution.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            email="conc_sync@signassist.local",
            password="StrongPassword123!",
            display_name="Concurrency User",
        )
        self.device = Device.objects.create(
            user=self.user,
            device_name="Concurrency Sync Rig",
            device_type="desktop",
            secret_hash="2" * 64,
            is_active=True,
        )

    def tearDown(self):
        connections.close_all()

    # -------------------------------------------------------------------------
    # Scenario 3: Two concurrent requests using the same idempotency key
    # -------------------------------------------------------------------------
    def test_concurrent_requests_using_same_key(self):
        endpoint = "/api/v1/sync/push/"
        key = f"concurrent-key-{uuid.uuid4()}"
        payload = {"device_id": str(self.device.id), "batch": 1}

        outcomes = []
        def send_request():
            connection.close()
            try:
                action, rec_id, token, _, _ = IdempotencyService.acquire_lease(
                    user=self.user,
                    endpoint=endpoint,
                    idempotency_key=key,
                    request_payload=payload,
                )
                outcomes.append(action)
            except ConcurrentRequestError:
                outcomes.append("CONCURRENT_REJECTED")
            except Exception as e:
                outcomes.append(type(e).__name__)
            finally:
                connection.close()

        t1 = threading.Thread(target=send_request)
        t2 = threading.Thread(target=send_request)

        t1.start()
        t2.start()
        t1.join()
        t2.join()

        # One request acquires lease; second request gets rejected with ConcurrentRequestError
        self.assertIn("ACQUIRED", outcomes)
        self.assertIn("CONCURRENT_REJECTED", outcomes)
        self.assertNotIn("IntegrityError", outcomes)

    # -------------------------------------------------------------------------
    # Scenario 3B: Simultaneous First-Request Creation Race (Fixed F-02)
    # -------------------------------------------------------------------------
    def test_concurrent_first_request_creation_race_no_integrity_error(self):
        endpoint = "/api/v1/sync/push/"
        key = f"first-race-key-{uuid.uuid4()}"
        payload = {"device_id": str(self.device.id), "batch": 100}

        # Key does not exist in DB
        self.assertFalse(
            IdempotencyRecord.objects.filter(user=self.user, endpoint=endpoint, idempotency_key=key).exists()
        )

        outcomes = []
        errors = []

        def worker():
            connection.close()
            try:
                action, rec_id, token, _, _ = IdempotencyService.acquire_lease(
                    user=self.user,
                    endpoint=endpoint,
                    idempotency_key=key,
                    request_payload=payload,
                )
                outcomes.append(action)
            except ConcurrentRequestError:
                outcomes.append("CONCURRENT_REJECTED")
            except Exception as e:
                errors.append(e)
            finally:
                connection.close()

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # Must have zero database IntegrityError crashes
        self.assertEqual(errors, [], f"Expected zero unhandled errors, got: {errors}")
        self.assertIn("ACQUIRED", outcomes)
        self.assertIn("CONCURRENT_REJECTED", outcomes)
        self.assertEqual(len(outcomes), 2)

    # -------------------------------------------------------------------------
    # Scenario 12: Conflicting updates from multiple devices (Mapping active invariant)
    # -------------------------------------------------------------------------
    def test_conflicting_updates_from_multiple_devices(self):
        gesture = Gesture.objects.create(user=self.user, name="ConflictGesture")
        m1_uuid = uuid.uuid4()
        m2_uuid = uuid.uuid4()

        # Mutate mapping 1 (active)
        from sync.services import SyncEngineService
        batch1 = [
            {
                "mutation_id": "m1",
                "entity_type": "gesture_mapping",
                "operation": "UPSERT",
                "entity_uuid": m1_uuid,
                "data": {"gesture_uuid": gesture.uuid, "action_type": "hotkey", "action_param": "a", "is_active": True},
            }
        ]
        SyncEngineService.process_push_batch(self.user, self.device.id, str(uuid.uuid4()), batch1)

        m1 = GestureMapping.objects.get(uuid=m1_uuid)
        self.assertTrue(m1.is_active)

        # Mutate mapping 2 (active) on second device
        batch2 = [
            {
                "mutation_id": "m2",
                "entity_type": "gesture_mapping",
                "operation": "UPSERT",
                "entity_uuid": m2_uuid,
                "data": {"gesture_uuid": gesture.uuid, "action_type": "hotkey", "action_param": "b", "is_active": True},
            }
        ]
        SyncEngineService.process_push_batch(self.user, self.device.id, str(uuid.uuid4()), batch2)

        m1.refresh_from_db()
        m2 = GestureMapping.objects.get(uuid=m2_uuid)

        self.assertFalse(m1.is_active, "M1 must be deactivated when M2 becomes active!")
        self.assertTrue(m2.is_active, "M2 must be active!")
        self.assertEqual(GestureMapping.objects.filter(gesture=gesture, is_active=True).count(), 1)
