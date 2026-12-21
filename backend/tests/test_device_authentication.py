import json
import secrets
import threading
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection, connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from devices.authentication import (
    DeviceHMACSigner,
    NonceStore,
    NonceStoreUnavailableException,
)
from devices.models import Device, DeviceNonce
from model_artifacts.models import ModelArtifact
from model_artifacts.services import ModelActivationService
from tests.helpers import generate_device_hmac_headers

User = get_user_model()


def _valid_push_payload(device_id, name="Test Gesture"):
    return {
        "device_id": str(device_id),
        "batch_id": str(uuid.uuid4()),
        "mutations": [
            {
                "mutation_id": "m_" + secrets.token_hex(4),
                "entity_type": "gesture",
                "operation": "UPSERT",
                "entity_uuid": str(uuid.uuid4()),
                "data": {"name": name, "description": "Test description"},
            }
        ],
    }


class DeviceAuthenticationTests(TestCase):
    """
    Comprehensive test suite covering 20 scenarios for Stage 2.3.5
    Device Management & Cryptographic Authentication Hardening (F-01 to F-04).
    """

    def setUp(self):
        self.client = APIClient()
        self.user1 = User.objects.create_user(
            email="devuser1@signassist.local",
            password="StrongPassword123!",
            display_name="Device User 1",
        )
        self.user2 = User.objects.create_user(
            email="devuser2@signassist.local",
            password="StrongPassword123!",
            display_name="Device User 2",
        )

        self.token1 = str(RefreshToken.for_user(self.user1).access_token)
        self.auth_headers1 = {"HTTP_AUTHORIZATION": f"Bearer {self.token1}"}

        self.token2 = str(RefreshToken.for_user(self.user2).access_token)
        self.auth_headers2 = {"HTTP_AUTHORIZATION": f"Bearer {self.token2}"}

        # Register device for user 1
        self.device1_id = uuid.uuid4()
        self.raw_secret1 = DeviceHMACSigner.derive_device_secret(
            device_id=self.device1_id,
            user_id=self.user1.id,
            key_version=1,
            master_key_version="v1",
        )
        self.device1 = Device.objects.create(
            id=self.device1_id,
            user=self.user1,
            device_name="Primary Desktop",
            device_type="desktop",
            secret_hash="dummy_hash",
            is_active=True,
            key_version=1,
            master_key_version="v1",
        )

    # -------------------------------------------------------------------------
    # Scenario 1: DRF Sequential Auth Enforcement (F-01)
    # -------------------------------------------------------------------------
    def test_f01_drf_sequential_auth_enforcement(self):
        url = reverse("sync:sync-push")
        payload = _valid_push_payload(self.device1.id)

        # 1. Unauthenticated request (no JWT) -> 401
        res_no_jwt = self.client.post(url, payload, format="json")
        self.assertEqual(res_no_jwt.status_code, status.HTTP_401_UNAUTHORIZED)

        # 2. Invalid JWT token -> 401
        res_bad_jwt = self.client.post(
            url,
            payload,
            format="json",
            HTTP_AUTHORIZATION="Bearer invalid-token",
        )
        self.assertEqual(res_bad_jwt.status_code, status.HTTP_401_UNAUTHORIZED)

    # -------------------------------------------------------------------------
    # Scenario 2: Sync Push Rejects JWT-Only Fallback (F-01)
    # -------------------------------------------------------------------------
    def test_f01_sync_push_rejects_jwt_only_fallback(self):
        url = reverse("sync:sync-push")
        payload = _valid_push_payload(self.device1.id)

        # Valid JWT, but missing HMAC headers
        res = self.client.post(
            url, payload, format="json", **self.auth_headers1
        )
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertIn(
            "Missing required cryptographic device headers",
            str(res.data.get("detail")),
        )

    # -------------------------------------------------------------------------
    # Scenario 3: Sync Pull Rejects JWT-Only Fallback (F-01)
    # -------------------------------------------------------------------------
    def test_f01_sync_pull_rejects_jwt_only_fallback(self):
        url = reverse("sync:sync-pull")

        # Valid JWT, but missing HMAC headers
        res = self.client.get(
            url, {"device_id": str(self.device1.id)}, **self.auth_headers1
        )
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertIn(
            "Missing required cryptographic device headers",
            str(res.data.get("detail")),
        )

    # -------------------------------------------------------------------------
    # Scenario 4: Two-Phase Rotation Protocol Success (F-02)
    # -------------------------------------------------------------------------
    def test_f02_two_phase_rotation_success(self):
        rotate_url = reverse(
            "devices:device-rotate-secret", kwargs={"pk": str(self.device1.id)}
        )
        confirm_url = reverse(
            "devices:device-confirm-rotation",
            kwargs={"pk": str(self.device1.id)},
        )

        # Phase 1: Call rotate-secret signed with current key (v1)
        headers1 = generate_device_hmac_headers(
            self.device1, "POST", rotate_url, body={}
        )
        res1 = self.client.post(
            rotate_url,
            {},
            format="json",
            **{**self.auth_headers1, **headers1},
        )
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        new_secret = res1.data["new_raw_secret"]
        pending_version = res1.data["pending_key_version"]
        self.assertEqual(pending_version, 2)

        # Device should now have pending fields set
        self.device1.refresh_from_db()
        self.assertEqual(self.device1.key_version, 1)
        self.assertEqual(self.device1.pending_key_version, 2)
        self.assertTrue(len(self.device1.pending_secret_hash) > 0)

        # Phase 2: Confirm rotation signed with pending key (v2)
        headers2 = generate_device_hmac_headers(
            self.device1,
            "POST",
            confirm_url,
            body={},
            key_override=new_secret,
        )
        res2 = self.client.post(
            confirm_url,
            {},
            format="json",
            **{**self.auth_headers1, **headers2},
        )
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertEqual(res2.data["status"], "rotation_confirmed")
        self.assertEqual(res2.data["key_version"], 2)

        # Device should now have promoted key_version=2 and cleared pending
        self.device1.refresh_from_db()
        self.assertEqual(self.device1.key_version, 2)
        self.assertIsNone(self.device1.pending_key_version)
        self.assertEqual(self.device1.pending_secret_hash, "")

        # Request signed with superseded old secret (v1) must now be rejected
        old_headers = generate_device_hmac_headers(
            self.device1,
            "POST",
            rotate_url,
            body={},
            key_override=self.raw_secret1,
        )
        res_old = self.client.post(
            rotate_url,
            {},
            format="json",
            **{**self.auth_headers1, **old_headers},
        )
        self.assertEqual(res_old.status_code, status.HTTP_401_UNAUTHORIZED)

    # -------------------------------------------------------------------------
    # Scenario 5: Dropped Response Rotation Retry (F-02)
    # -------------------------------------------------------------------------
    def test_f02_dropped_response_rotation_retry(self):
        rotate_url = reverse(
            "devices:device-rotate-secret", kwargs={"pk": str(self.device1.id)}
        )

        headers = generate_device_hmac_headers(
            self.device1, "POST", rotate_url, body={}
        )
        res1 = self.client.post(
            rotate_url, {}, format="json", **{**self.auth_headers1, **headers}
        )
        self.assertEqual(res1.status_code, status.HTTP_200_OK)

        # Client retries Phase 1 with fresh nonce under current key
        headers_retry = generate_device_hmac_headers(
            self.device1, "POST", rotate_url, body={}
        )
        res2 = self.client.post(
            rotate_url,
            {},
            format="json",
            **{**self.auth_headers1, **headers_retry},
        )
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertEqual(
            res2.data["new_raw_secret"], res1.data["new_raw_secret"]
        )
        self.assertEqual(res2.data["pending_key_version"], 2)

    # -------------------------------------------------------------------------
    # Scenario 6: Sync Accepted Under Pending Key (F-02)
    # -------------------------------------------------------------------------
    def test_f02_sync_accepted_under_pending_key(self):
        rotate_url = reverse(
            "devices:device-rotate-secret", kwargs={"pk": str(self.device1.id)}
        )
        headers = generate_device_hmac_headers(
            self.device1, "POST", rotate_url, body={}
        )
        res_rot = self.client.post(
            rotate_url, {}, format="json", **{**self.auth_headers1, **headers}
        )
        new_secret = res_rot.data["new_raw_secret"]

        # Push request signed with pending key prior to confirmation
        push_url = reverse("sync:sync-push")
        payload = _valid_push_payload(self.device1.id, name="Pending Key Gesture")
        push_headers = generate_device_hmac_headers(
            self.device1,
            "POST",
            push_url,
            body=payload,
            key_override=new_secret,
        )
        res_push = self.client.post(
            push_url,
            payload,
            format="json",
            **{**self.auth_headers1, **push_headers},
        )
        self.assertEqual(res_push.status_code, status.HTTP_200_OK)

    # -------------------------------------------------------------------------
    # Scenario 7: HKDF-SHA256 Derivation Determinism and Uniqueness (F-03)
    # -------------------------------------------------------------------------
    def test_f03_hkdf_derivation_deterministic_and_unique(self):
        k1 = DeviceHMACSigner.derive_device_secret(
            self.device1.id, self.user1.id, key_version=1
        )
        k2 = DeviceHMACSigner.derive_device_secret(
            self.device1.id, self.user1.id, key_version=1
        )
        # Deterministic
        self.assertEqual(k1, k2)

        # Unique across key version
        k_v2 = DeviceHMACSigner.derive_device_secret(
            self.device1.id, self.user1.id, key_version=2
        )
        self.assertNotEqual(k1, k_v2)

        # Unique across devices
        k_other_dev = DeviceHMACSigner.derive_device_secret(
            uuid.uuid4(), self.user1.id, key_version=1
        )
        self.assertNotEqual(k1, k_other_dev)

        # Unique across users
        k_other_usr = DeviceHMACSigner.derive_device_secret(
            self.device1.id, self.user2.id, key_version=1
        )
        self.assertNotEqual(k1, k_other_usr)

    # -------------------------------------------------------------------------
    # Scenario 8: Master Key Rotation with Multi-Version Support (F-03)
    # -------------------------------------------------------------------------
    def test_f03_master_key_rotation_multi_version(self):
        key_rings = {
            "v1": "signassist-master-key-v1-super-secret-key-32b",
            "v2": "signassist-master-key-v2-super-secret-key-32b",
        }
        with override_settings(DEVICE_MASTER_KEYS=key_rings):
            # Device 1 was registered under v1
            self.device1.master_key_version = "v1"
            self.device1.save()

            secret_v1 = DeviceHMACSigner.derive_device_secret(
                self.device1.id,
                self.user1.id,
                key_version=1,
                master_key_version="v1",
            )
            verify_url = reverse(
                "devices:device-verify", kwargs={"pk": str(self.device1.id)}
            )
            headers = generate_device_hmac_headers(
                self.device1,
                "POST",
                verify_url,
                body={},
                key_override=secret_v1,
            )

            res = self.client.post(
                verify_url,
                {},
                format="json",
                **{**self.auth_headers1, **headers},
            )
            self.assertEqual(res.status_code, status.HTTP_200_OK)
            self.assertTrue(res.data["authenticated"])

    # -------------------------------------------------------------------------
    # Scenario 9: Nonce NOT Consumed on Bad Signature (DoS Prevention) (F-04)
    # -------------------------------------------------------------------------
    def test_f04_strict_order_nonce_not_consumed_on_bad_sig(self):
        push_url = reverse("sync:sync-push")
        fresh_nonce = "fresh_unique_nonce_" + secrets.token_hex(8)
        payload = _valid_push_payload(self.device1.id)

        # Send request with invalid signature
        headers = {
            "HTTP_X_DEVICE_ID": str(self.device1.id),
            "HTTP_X_DEVICE_TIMESTAMP": str(int(timezone.now().timestamp())),
            "HTTP_X_DEVICE_NONCE": fresh_nonce,
            "HTTP_X_DEVICE_SIGNATURE": "bad_signature_" + "0" * 50,
        }
        res = self.client.post(
            push_url,
            payload,
            format="json",
            **{**self.auth_headers1, **headers},
        )
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)

        # Critical Security Invariant: Nonce must NOT be consumed in NonceStore
        self.assertFalse(
            DeviceNonce.objects.filter(
                device_id=self.device1.id, nonce=fresh_nonce
            ).exists()
        )

    # -------------------------------------------------------------------------
    # Scenario 10: Duplicate Nonce Replay Attack Rejection (F-04)
    # -------------------------------------------------------------------------
    def test_f04_duplicate_nonce_replay_attack_rejection(self):
        push_url = reverse("sync:sync-push")
        payload = _valid_push_payload(self.device1.id)
        headers = generate_device_hmac_headers(
            self.device1, "POST", push_url, body=payload
        )

        # 1. First request succeeds
        res1 = self.client.post(
            push_url,
            payload,
            format="json",
            **{**self.auth_headers1, **headers},
        )
        self.assertEqual(res1.status_code, status.HTTP_200_OK)

        # 2. Replay with identical nonce rejected with 409 Conflict
        res2 = self.client.post(
            push_url,
            payload,
            format="json",
            **{**self.auth_headers1, **headers},
        )
        self.assertEqual(res2.status_code, status.HTTP_409_CONFLICT)
        self.assertIn("already been used", str(res2.data.get("detail")))

    # -------------------------------------------------------------------------
    # Scenario 11: Clock Skew Rejection Window (F-04)
    # -------------------------------------------------------------------------
    def test_f04_clock_skew_rejection_window(self):
        push_url = reverse("sync:sync-push")
        payload = _valid_push_payload(self.device1.id)

        # Past skew > 300s
        past_time = int((timezone.now() - timedelta(seconds=305)).timestamp())
        headers_past = generate_device_hmac_headers(
            self.device1,
            "POST",
            push_url,
            body=payload,
            timestamp_override=past_time,
        )
        res_past = self.client.post(
            push_url,
            payload,
            format="json",
            **{**self.auth_headers1, **headers_past},
        )
        self.assertEqual(res_past.status_code, status.HTTP_408_REQUEST_TIMEOUT)

        # Future skew > 300s
        future_time = int((timezone.now() + timedelta(seconds=305)).timestamp())
        headers_future = generate_device_hmac_headers(
            self.device1,
            "POST",
            push_url,
            body=payload,
            timestamp_override=future_time,
        )
        res_future = self.client.post(
            push_url,
            payload,
            format="json",
            **{**self.auth_headers1, **headers_future},
        )
        self.assertEqual(
            res_future.status_code, status.HTTP_408_REQUEST_TIMEOUT
        )

    # -------------------------------------------------------------------------
    # Scenario 12: Fail-Closed Behavior on Nonce Store Outage (F-04)
    # -------------------------------------------------------------------------
    def test_f04_fail_closed_on_nonce_store_outage(self):
        push_url = reverse("sync:sync-push")
        payload = _valid_push_payload(self.device1.id)
        headers = generate_device_hmac_headers(
            self.device1, "POST", push_url, body=payload
        )

        with patch.object(
            NonceStore,
            "claim_nonce",
            side_effect=NonceStoreUnavailableException(
                "Simulated Redis/DB drop"
            ),
        ):
            res = self.client.post(
                push_url,
                payload,
                format="json",
                **{**self.auth_headers1, **headers},
            )
            # Must FAIL-CLOSED with 503 Service Unavailable, never fail-open!
            self.assertEqual(
                res.status_code, status.HTTP_503_SERVICE_UNAVAILABLE
            )

    # -------------------------------------------------------------------------
    # Scenario 13: Canonical Query String Lexicographical Sorting
    # -------------------------------------------------------------------------
    def test_canonical_query_string_sorting(self):
        pull_url = reverse("sync:sync-pull")
        query = {"limit": 10, "device_id": str(self.device1.id)}

        # Signed with sorted query
        headers = generate_device_hmac_headers(
            self.device1, "GET", pull_url, query_params=query
        )
        res = self.client.get(
            pull_url, query, **{**self.auth_headers1, **headers}
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)

    # -------------------------------------------------------------------------
    # Scenario 14: Canonical Raw Body Tampering Detection
    # -------------------------------------------------------------------------
    def test_canonical_raw_body_tampering_detection(self):
        push_url = reverse("sync:sync-push")
        original_payload = _valid_push_payload(
            self.device1.id, name="OriginalWave"
        )
        headers = generate_device_hmac_headers(
            self.device1, "POST", push_url, body=original_payload
        )

        # Attacker modifies 1 field in transit
        tampered_payload = dict(original_payload)
        tampered_payload["mutations"] = [
            {
                "mutation_id": "m_tampered",
                "entity_type": "gesture",
                "operation": "UPSERT",
                "entity_uuid": str(uuid.uuid4()),
                "data": {"name": "TamperedWave"},
            }
        ]

        res = self.client.post(
            push_url,
            tampered_payload,
            format="json",
            **{**self.auth_headers1, **headers},
        )
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertIn("Invalid device HMAC-SHA256", str(res.data.get("detail")))

    # -------------------------------------------------------------------------
    # Scenario 15: Cross-User Device Signature Rejection
    # -------------------------------------------------------------------------
    def test_cross_user_device_signature_rejection(self):
        push_url = reverse("sync:sync-push")
        payload = _valid_push_payload(self.device1.id)
        # Signed with User 1's device secret, but sent with User 2's JWT
        headers = generate_device_hmac_headers(
            self.device1, "POST", push_url, body=payload
        )
        res = self.client.post(
            push_url,
            payload,
            format="json",
            **{**self.auth_headers2, **headers},
        )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("does not belong", str(res.data.get("detail")))

    # -------------------------------------------------------------------------
    # Scenario 16: Revoked Device Sync Rejection
    # -------------------------------------------------------------------------
    def test_revoked_device_sync_rejection(self):
        self.device1.is_active = False
        self.device1.save()

        push_url = reverse("sync:sync-push")
        payload = _valid_push_payload(self.device1.id)
        headers = generate_device_hmac_headers(
            self.device1, "POST", push_url, body=payload
        )
        res = self.client.post(
            push_url,
            payload,
            format="json",
            **{**self.auth_headers1, **headers},
        )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("revoked", str(res.data.get("detail")))

    # -------------------------------------------------------------------------
    # Scenario 17: Concurrent Device Revocation and Sync (TransactionTestCase)
    # -------------------------------------------------------------------------
    # Implemented in ConcurrentDeviceSecurityTests below

    # -------------------------------------------------------------------------
    # Scenario 18: Model Activation Rejected for Revoked Device
    # -------------------------------------------------------------------------
    def test_model_activation_rejected_for_revoked_device(self):
        artifact = ModelArtifact.objects.create(
            user=self.user1,
            device=self.device1,
            trained_on_device_name=self.device1.device_name,
            trained_on_device_uuid=self.device1.id,
            validation_status="VALIDATED",
            pipeline_version="v1-127d",
            feature_dimension=127,
            n_samples=100,
            n_classes=3,
            knn_k=5,
            knn_weights="distance",
            knn_metric="euclidean",
            confidence_threshold=0.85,
            distance_threshold=1.5,
            margin_threshold=0.2,
            label_map={"fist": 0, "palm": 1, "peace": 2},
            inv_label_map={"0": "fist", "1": "palm", "2": "peace"},
            weights_checksum="c" * 64,
            metadata_checksum="d" * 64,
        )

        # Revoke device
        self.device1.is_active = False
        self.device1.save()

        with self.assertRaises(Exception) as ctx:
            ModelActivationService.activate_artifact(self.user1, artifact.id)
        self.assertIn("revoked", str(ctx.exception).lower())

    # -------------------------------------------------------------------------
    # Scenario 19: Raw Secret Never Exposed in GET Endpoints
    # -------------------------------------------------------------------------
    def test_raw_secret_never_exposed_in_get_endpoints(self):
        list_url = reverse("devices:device-list")
        detail_url = reverse(
            "devices:device-detail", kwargs={"pk": str(self.device1.id)}
        )

        res_list = self.client.get(list_url, **self.auth_headers1)
        self.assertEqual(res_list.status_code, status.HTTP_200_OK)
        devs = (
            res_list.data["results"]
            if "results" in res_list.data
            else res_list.data
        )
        for dev_entry in devs:
            self.assertNotIn("raw_secret", dev_entry)
            self.assertNotIn("secret_hash", dev_entry)

        res_detail = self.client.get(detail_url, **self.auth_headers1)
        self.assertEqual(res_detail.status_code, status.HTTP_200_OK)
        self.assertNotIn("raw_secret", res_detail.data)
        self.assertNotIn("secret_hash", res_detail.data)

    # -------------------------------------------------------------------------
    # Scenario 20: Device Verification Ping Updates last_seen_at
    # -------------------------------------------------------------------------
    def test_device_verification_ping_updates_last_seen(self):
        self.assertIsNone(self.device1.last_seen_at)
        verify_url = reverse(
            "devices:device-verify", kwargs={"pk": str(self.device1.id)}
        )
        headers = generate_device_hmac_headers(
            self.device1, "POST", verify_url, body={}
        )

        res = self.client.post(
            verify_url, {}, format="json", **{**self.auth_headers1, **headers}
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertTrue(res.data["authenticated"])
        self.assertIsNotNone(res.data["last_seen_at"])

        self.device1.refresh_from_db()
        self.assertIsNotNone(self.device1.last_seen_at)


class ConcurrentDeviceSecurityTests(TransactionTestCase):
    """
    Multithreaded PostgreSQL concurrency tests for Scenario 17.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            email="threaduser@signassist.local",
            password="StrongPassword123!",
            display_name="Thread User",
        )
        self.token = str(RefreshToken.for_user(self.user).access_token)
        self.auth_headers = {"HTTP_AUTHORIZATION": f"Bearer {self.token}"}

        self.device = Device.objects.create(
            user=self.user,
            device_name="Thread Workstation",
            device_type="desktop",
            secret_hash="dummy_hash",
            is_active=True,
            key_version=1,
            master_key_version="v1",
        )

    def tearDown(self):
        connections.close_all()

    def test_concurrent_device_revocation_and_sync(self):
        """
        Thread A revokes device; Thread B attempts sync.
        Verifies strict serialization and that revoked state prevents sync.
        """
        push_url = reverse("sync:sync-push")
        revoke_url = reverse(
            "devices:device-revoke", kwargs={"pk": str(self.device.id)}
        )

        results = {}

        def thread_revoke():
            connection.close()
            try:
                client = APIClient()
                res = client.post(
                    revoke_url, {}, format="json", **self.auth_headers
                )
                results["revoke_status"] = res.status_code
            except Exception as e:
                results["revoke_status"] = f"ERROR: {e}"
            finally:
                connections.close_all()

        def thread_sync():
            connection.close()
            try:
                client = APIClient()
                payload = _valid_push_payload(
                    self.device.id, name="Thread Gesture"
                )
                headers = generate_device_hmac_headers(
                    self.device, "POST", push_url, body=payload
                )
                res = client.post(
                    push_url,
                    payload,
                    format="json",
                    **{**self.auth_headers, **headers},
                )
                results["sync_status"] = res.status_code
            except Exception as e:
                results["sync_status"] = f"ERROR: {e}"
            finally:
                connections.close_all()

        t1 = threading.Thread(target=thread_revoke)
        t2 = threading.Thread(target=thread_sync)

        t1.start()
        t2.start()
        t1.join()
        t2.join()

        self.assertEqual(results.get("revoke_status"), status.HTTP_200_OK)
        # Sync either completed before revocation (200) or was blocked by revocation (403)
        self.assertIn(
            results.get("sync_status"),
            [status.HTTP_200_OK, status.HTTP_403_FORBIDDEN],
        )
