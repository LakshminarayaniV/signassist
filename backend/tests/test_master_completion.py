"""Focused tests for Master Project Completion additions:
- DeviceSerializer truthful connection_status, last_sync_pull_at, requires_full_resync
- ChangePasswordView (current password verification, password strength, refresh token blacklisting)
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from devices.models import Device

User = get_user_model()


class DeviceConnectionStatusTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="status-owner@example.com",
            password="StrongPassword!123",
            email_verified=True,
        )
        self.other = User.objects.create_user(
            email="status-other@example.com",
            password="StrongPassword!123",
            email_verified=True,
        )
        self.client.force_authenticate(user=self.user)

    def _make_device(self, name, **kwargs):
        defaults = {
            "user": self.user,
            "device_name": name,
            "device_type": "desktop",
            "secret_hash": "a" * 64,
            "is_active": True,
        }
        defaults.update(kwargs)
        return Device.objects.create(**defaults)

    def test_device_connection_status_reflects_real_activity(self):
        now = timezone.now()
        d_never = self._make_device("Never Seen", last_seen_at=None)
        d_online = self._make_device("Online PC", last_seen_at=now - timedelta(minutes=1))
        d_idle = self._make_device("Idle PC", last_seen_at=now - timedelta(hours=3))
        d_offline = self._make_device("Offline PC", last_seen_at=now - timedelta(days=2))
        d_revoked = self._make_device(
            "Revoked PC",
            is_active=False,
            last_seen_at=now - timedelta(seconds=10),
        )
        d_resync = self._make_device(
            "Resync PC",
            last_seen_at=now - timedelta(minutes=1),
            last_sync_pull_at=now - timedelta(minutes=2),
            requires_full_resync=True,
        )
        # Other user's device must never appear
        Device.objects.create(
            user=self.other,
            device_name="Other User PC",
            device_type="desktop",
            secret_hash="b" * 64,
            is_active=True,
        )

        resp = self.client.get("/api/v1/devices/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        results = resp.data["results"] if "results" in resp.data else resp.data
        by_id = {str(item["id"]): item for item in results}

        self.assertEqual(len(by_id), 6)
        self.assertEqual(by_id[str(d_never.id)]["connection_status"], "offline")
        self.assertEqual(by_id[str(d_online.id)]["connection_status"], "online")
        self.assertEqual(by_id[str(d_idle.id)]["connection_status"], "idle")
        self.assertEqual(by_id[str(d_offline.id)]["connection_status"], "offline")
        self.assertEqual(by_id[str(d_revoked.id)]["connection_status"], "revoked")
        self.assertTrue(by_id[str(d_resync.id)]["requires_full_resync"])
        self.assertIsNotNone(by_id[str(d_resync.id)]["last_sync_pull_at"])


class ChangePasswordViewTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="pw-change@example.com",
            password="OldStrongPassword!123",
            email_verified=True,
        )
        self.url = reverse("accounts:change_password")

    def test_requires_authentication(self):
        resp = self.client.post(
            self.url,
            {"current_password": "OldStrongPassword!123", "new_password": "NewStrongPassword!456"},
        )
        self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_rejects_wrong_current_password(self):
        self.client.force_authenticate(user=self.user)
        resp = self.client.post(
            self.url,
            {"current_password": "WrongPassword!999", "new_password": "NewStrongPassword!456"},
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("OldStrongPassword!123"))

    def test_changes_password_and_blacklists_refresh_tokens(self):
        refresh = RefreshToken.for_user(self.user)
        self.client.force_authenticate(user=self.user)

        resp = self.client.post(
            self.url,
            {"current_password": "OldStrongPassword!123", "new_password": "NewStrongPassword!456"},
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("NewStrongPassword!456"))

        # Old refresh token must be rejected
        refresh_resp = self.client.post(
            "/api/v1/auth/token/refresh/",
            {"refresh": str(refresh)},
        )
        self.assertEqual(refresh_resp.status_code, status.HTTP_401_UNAUTHORIZED)
