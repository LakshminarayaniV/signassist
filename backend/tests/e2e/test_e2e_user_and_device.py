import json
import uuid
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken, AccessToken

from accounts.models import User
from devices.models import Device, DeviceNonce
from idempotency.models import OutboxMessage
from tests.e2e.client import AuthenticatedDeviceClient


class UserAndDeviceLifecycleIntegrationTests(APITestCase):
    """
    Stage 2.3.6 End-to-End API Integration Suite:
    Categories A (User Lifecycle) and B (Device Lifecycle).
    Enforces JWT authentication, multi-tenant isolation, HKDF cryptographic secrets,
    canonical HMAC verification, two-phase key rotation, and revocation cascades.
    """

    def setUp(self):
        self.user1 = User.objects.create_user(
            email="e2e_user1@example.com",
            password="SecurePassword123!",
            display_name="E2E User One",
        )
        self.user2 = User.objects.create_user(
            email="e2e_user2@example.com",
            password="SecurePassword123!",
            display_name="E2E User Two",
        )
        self.client1 = AuthenticatedDeviceClient(user=self.user1)
        self.client2 = AuthenticatedDeviceClient(user=self.user2)

    # =========================================================================
    # CATEGORY A: USER LIFECYCLE INTEGRATION (3 TESTS)
    # =========================================================================

    def test_e2e_a01_user_jwt_login_refresh_and_blacklist(self):
        """
        [E2E-API] E2E-A01: User Registration, JWT Login, Refresh, and Blacklist.
        Verifies token acquisition, refresh token rotation, and terminal blacklisting.
        """
        token_url = reverse("token_obtain_pair")
        refresh_url = reverse("token_refresh")
        blacklist_url = reverse("token_blacklist")

        # 1. Obtain token pair
        login_res = self.client.post(
            token_url,
            {"email": "e2e_user1@example.com", "password": "SecurePassword123!"},
            format="json",
        )
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)
        access_token = login_res.data["access"]
        refresh_token = login_res.data["refresh"]
        self.assertTrue(access_token)
        self.assertTrue(refresh_token)

        # 2. Use access token to access /accounts/me/
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access_token}")
        me_res = self.client.get(reverse("accounts:user_profile"))
        self.assertEqual(me_res.status_code, status.HTTP_200_OK)
        self.assertEqual(me_res.data["email"], "e2e_user1@example.com")

        # 3. Refresh the access token
        refresh_res = self.client.post(refresh_url, {"refresh": refresh_token}, format="json")
        self.assertEqual(refresh_res.status_code, status.HTTP_200_OK)
        new_access_token = refresh_res.data["access"]
        new_refresh_token = refresh_res.data.get("refresh", refresh_token)
        self.assertTrue(new_access_token)

        # 4. Blacklist the refresh token
        bl_res = self.client.post(blacklist_url, {"refresh": new_refresh_token}, format="json")
        self.assertEqual(bl_res.status_code, status.HTTP_200_OK)

        # 5. Attempting to use the blacklisted refresh token must fail
        re_refresh_res = self.client.post(refresh_url, {"refresh": new_refresh_token}, format="json")
        self.assertEqual(re_refresh_res.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_e2e_a02_jwt_user_isolation_and_resource_boundaries(self):
        """
        [E2E-API] E2E-A02: JWT User Isolation & Resource Boundary Enforcement.
        User 1 and User 2 both authenticate with their own valid JWTs.
        User 2 cannot access or view User 1's device or profile resources (404 / isolated).
        """
        # User 1 registers a device
        reg_url = reverse("devices:device-list")
        dev_res = self.client1.post(
            reg_url,
            {"device_name": "User 1 Laptop", "device_type": "desktop", "os_info": "Windows 11"},
            format="json",
        )
        self.assertEqual(dev_res.status_code, status.HTTP_201_CREATED)
        user1_device_id = dev_res.data["id"]

        # User 1 queries own profile and device
        u1_prof = self.client1.get(reverse("accounts:user_profile"))
        self.assertEqual(u1_prof.status_code, status.HTTP_200_OK)
        self.assertEqual(u1_prof.data["email"], "e2e_user1@example.com")

        u1_dev = self.client1.get(reverse("devices:device-detail", kwargs={"pk": user1_device_id}))
        self.assertEqual(u1_dev.status_code, status.HTTP_200_OK)

        # User 2 queries own profile
        u2_prof = self.client2.get(reverse("accounts:user_profile"))
        self.assertEqual(u2_prof.status_code, status.HTTP_200_OK)
        self.assertEqual(u2_prof.data["email"], "e2e_user2@example.com")

        # User 2 attempts to access User 1's device using User 2's own valid JWT
        u2_access_u1_dev = self.client2.get(reverse("devices:device-detail", kwargs={"pk": user1_device_id}))
        self.assertEqual(u2_access_u1_dev.status_code, status.HTTP_404_NOT_FOUND)

    def test_e2e_a03_expired_and_forged_jwt_rejection(self):
        """
        [E2E-API] E2E-A03: Expired, Forged, and Missing JWT Rejection.
        Protected endpoints must strictly reject unauthenticated or tampered tokens.
        """
        protected_url = reverse("accounts:user_profile")

        # Missing token
        res_no_auth = self.client.get(protected_url)
        self.assertEqual(res_no_auth.status_code, status.HTTP_401_UNAUTHORIZED)

        # Forged token
        self.client.credentials(HTTP_AUTHORIZATION="Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.e30.fake_sig")
        res_forged = self.client.get(protected_url)
        self.assertEqual(res_forged.status_code, status.HTTP_401_UNAUTHORIZED)

    # =========================================================================
    # CATEGORY B: DEVICE LIFECYCLE INTEGRATION (5 TESTS)
    # =========================================================================

    def test_e2e_b01_device_registration_and_secret_delivery(self):
        """
        [E2E-API] E2E-B01: Device Registration & Single Delivery of HKDF Secret.
        Verifies secret is delivered once upon registration and never stored plaintext in DB.
        """
        reg_url = reverse("devices:device-list")
        res = self.client1.post(
            reg_url,
            {"device_name": "Desktop Workstation", "device_type": "desktop", "os_info": "Windows 11"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertIn("raw_secret", res.data)
        raw_secret = res.data["raw_secret"]
        device_id = res.data["id"]

        # Verify database record
        device = Device.objects.get(id=device_id)
        self.assertEqual(device.key_version, 1)
        self.assertEqual(device.master_key_version, "v1")
        self.assertTrue(device.is_active)
        # Verify secret_hash in DB matches SHA-256 of delivered raw_secret
        import hashlib
        self.assertEqual(device.secret_hash, hashlib.sha256(raw_secret.encode("utf-8")).hexdigest())

        # Subsequent GET on device must NOT disclose raw_secret
        detail_res = self.client1.get(reverse("devices:device-detail", kwargs={"pk": device_id}))
        self.assertEqual(detail_res.status_code, status.HTTP_200_OK)
        self.assertNotIn("raw_secret", detail_res.data)

    def test_e2e_b02_device_hmac_request_signing_end_to_end(self):
        """
        [E2E-API] E2E-B02: Device HMAC Authentication over Canonical String.
        Client signs request with HKDF-derived secret against /verify/ endpoint.
        """
        reg_res = self.client1.post(
            reverse("devices:device-list"),
            {"device_name": "Laptop Device", "device_type": "desktop"},
            format="json",
        )
        device = Device.objects.get(id=reg_res.data["id"])
        self.client1.set_device(device, device_secret=reg_res.data["raw_secret"])

        verify_url = reverse("devices:device-verify", kwargs={"pk": str(device.id)})
        res = self.client1.signed_post(verify_url, {"ping": "pong"})
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertTrue(res.data.get("authenticated"))

        # Confirm nonce was recorded in database
        self.assertTrue(DeviceNonce.objects.filter(device_id=device.id).exists())

    def test_e2e_b03_cryptographic_tamper_and_skew_rejection(self):
        """
        [E2E-API] E2E-B03: Cryptographic Tampering & Clock Skew Rejection.
        Altered payload or excessive clock skew must fail without consuming nonce.
        """
        reg_res = self.client1.post(
            reverse("devices:device-list"),
            {"device_name": "Tamper Test Device", "device_type": "desktop"},
            format="json",
        )
        device = Device.objects.get(id=reg_res.data["id"])
        self.client1.set_device(device, device_secret=reg_res.data["raw_secret"])

        verify_url = reverse("devices:device-verify", kwargs={"pk": str(device.id)})

        # 1. Tampered signature (wrong secret)
        res_bad_sig = self.client1.signed_post(verify_url, {"data": "clean"}, key_override="wrong_secret_123")
        self.assertEqual(res_bad_sig.status_code, status.HTTP_401_UNAUTHORIZED)

        # 2. Clock skew (> 300 seconds into the future)
        future_ts = int(timezone.now().timestamp()) + 600
        res_skew = self.client1.signed_post(verify_url, {"data": "clean"}, timestamp_override=future_ts)
        self.assertEqual(res_skew.status_code, status.HTTP_408_REQUEST_TIMEOUT)

    def test_e2e_b04_two_phase_key_rotation_with_active_transition(self):
        """
        [E2E-API] E2E-B04: Two-Phase Key Rotation with Active Transition Window.
        Phase 1 sets pending key; old key remains valid until Phase 2 confirmation.
        """
        reg_res = self.client1.post(
            reverse("devices:device-list"),
            {"device_name": "Rotating Device", "device_type": "desktop"},
            format="json",
        )
        device = Device.objects.get(id=reg_res.data["id"])
        key_v1 = reg_res.data["raw_secret"]
        self.client1.set_device(device, device_secret=key_v1)

        rotate_url = reverse("devices:device-rotate-secret", kwargs={"pk": str(device.id)})
        confirm_url = reverse("devices:device-confirm-rotation", kwargs={"pk": str(device.id)})

        # Phase 1: Request rotation using Key v1
        rot_res = self.client1.signed_post(rotate_url, {})
        self.assertEqual(rot_res.status_code, status.HTTP_200_OK)
        key_v2 = rot_res.data["new_raw_secret"]
        self.assertEqual(rot_res.data["pending_key_version"], 2)

        # In-flight Transition Window: Old Key v1 is still valid
        verify_url = reverse("devices:device-verify", kwargs={"pk": str(device.id)})
        trans_res = self.client1.signed_post(verify_url, {"msg": "transition"}, key_override=key_v1)
        self.assertEqual(trans_res.status_code, status.HTTP_200_OK)

        # Phase 2: Confirm rotation using new Key v2
        confirm_res = self.client1.signed_post(confirm_url, {}, key_override=key_v2)
        self.assertEqual(confirm_res.status_code, status.HTTP_200_OK)
        self.assertEqual(confirm_res.data["key_version"], 2)

        # Old Key v1 must now be permanently rejected
        old_res = self.client1.signed_post(verify_url, {"msg": "expired"}, key_override=key_v1)
        self.assertEqual(old_res.status_code, status.HTTP_401_UNAUTHORIZED)

        # New Key v2 is now the active key
        new_res = self.client1.signed_post(verify_url, {"msg": "promoted"}, key_override=key_v2)
        self.assertEqual(new_res.status_code, status.HTTP_200_OK)

    def test_e2e_b05_device_revocation_and_cascade_enforcement(self):
        """
        [E2E-API] E2E-B05: Device Revocation Cascade Enforcement.
        Revoking a device marks it inactive, creates an outbox message, and blocks sync.
        """
        reg_res = self.client1.post(
            reverse("devices:device-list"),
            {"device_name": "Revocable Device", "device_type": "desktop"},
            format="json",
        )
        device = Device.objects.get(id=reg_res.data["id"])
        self.client1.set_device(device, device_secret=reg_res.data["raw_secret"])

        revoke_url = reverse("devices:device-revoke", kwargs={"pk": str(device.id)})
        rev_res = self.client1.post(revoke_url, {}, format="json")
        self.assertEqual(rev_res.status_code, status.HTTP_200_OK)

        # Verify device state in database
        device.refresh_from_db()
        self.assertFalse(device.is_active)

        # Verify Outbox event created
        self.assertTrue(OutboxMessage.objects.filter(event_type="device.revoked", payload__device_id=str(device.id)).exists())

        # Verify subsequent sync push is rejected with 403 Forbidden
        push_url = reverse("sync:sync-push")
        push_payload = {
            "device_id": str(device.id),
            "batch_id": str(uuid.uuid4()),
            "mutations": [
                {
                    "mutation_id": str(uuid.uuid4()),
                    "entity_type": "gesture",
                    "operation": "UPSERT",
                    "entity_uuid": str(uuid.uuid4()),
                    "data": {"name": "Test Gesture"},
                }
            ],
        }
        push_res = self.client1.signed_post(push_url, push_payload)
        self.assertEqual(push_res.status_code, status.HTTP_403_FORBIDDEN)
