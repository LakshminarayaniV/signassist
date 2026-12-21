import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from django.core import mail
from django.core.cache import cache
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import AccountActionToken, User


def _extract_token_from_email(body: str) -> str:
    match = re.search(r"token=([A-Za-z0-9_\-]+)", body)
    assert match, f"Token not found in email body: {body}"
    return match.group(1)


class Stage51PublicAuthTests(TransactionTestCase):
    def setUp(self):
        cache.clear()
        mail.outbox.clear()
        self.client = APIClient()

    def test_registration_success_and_unverified_login_and_refresh_rejected(self):
        resp = self.client.post(
            "/api/v1/accounts/register/",
            {
                "email": "PublicUser@Example.com",
                "password": "StrongPassword!2026",
                "display_name": "Public User",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp.data["email"], "publicuser@example.com")
        self.assertFalse(resp.data["email_verified"])
        self.assertEqual(len(mail.outbox), 1)

        user = User.objects.get(email="publicuser@example.com")
        self.assertFalse(user.email_verified)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.check_password("StrongPassword!2026"))

        # Unverified user cannot log in
        login_resp = self.client.post(
            "/api/v1/auth/token/",
            {"email": "publicuser@example.com", "password": "StrongPassword!2026"},
            format="json",
        )
        self.assertEqual(login_resp.status_code, status.HTTP_401_UNAUTHORIZED)

        # Unverified user cannot mint access token via refresh
        refresh = RefreshToken.for_user(user)
        refresh_resp = self.client.post(
            "/api/v1/auth/token/refresh/",
            {"refresh": str(refresh)},
            format="json",
        )
        self.assertEqual(refresh_resp.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_registration_duplicate_invalid_email_and_weak_password(self):
        User.objects.create_user(
            email="existing@example.com",
            password="StrongPassword!2026",
            email_verified=True,
        )

        dup = self.client.post(
            "/api/v1/accounts/register/",
            {"email": "EXISTING@example.com", "password": "StrongPassword!2026"},
            format="json",
        )
        self.assertEqual(dup.status_code, status.HTTP_400_BAD_REQUEST)

        bad_email = self.client.post(
            "/api/v1/accounts/register/",
            {"email": "not-an-email", "password": "StrongPassword!2026"},
            format="json",
        )
        self.assertEqual(bad_email.status_code, status.HTTP_400_BAD_REQUEST)

        weak_pw = self.client.post(
            "/api/v1/accounts/register/",
            {"email": "newuser@example.com", "password": "password"},
            format="json",
        )
        self.assertEqual(weak_pw.status_code, status.HTTP_400_BAD_REQUEST)

    def test_email_verification_success_expired_and_reused_tokens(self):
        self.client.post(
            "/api/v1/accounts/register/",
            {"email": "verify@example.com", "password": "StrongPassword!2026"},
            format="json",
        )
        raw_token = _extract_token_from_email(mail.outbox[0].body)

        # Verify succeeds
        verify_resp = self.client.post(
            "/api/v1/accounts/verify-email/",
            {"token": raw_token},
            format="json",
        )
        self.assertEqual(verify_resp.status_code, status.HTTP_200_OK)

        # Reused token fails
        reuse_resp = self.client.post(
            "/api/v1/accounts/verify-email/",
            {"token": raw_token},
            format="json",
        )
        self.assertEqual(reuse_resp.status_code, status.HTTP_400_BAD_REQUEST)

        # Verified user can now log in
        login_resp = self.client.post(
            "/api/v1/auth/token/",
            {"email": "verify@example.com", "password": "StrongPassword!2026"},
            format="json",
        )
        self.assertEqual(login_resp.status_code, status.HTTP_200_OK)
        self.assertIn("access", login_resp.data)

        # Expired token fails
        user = User.objects.get(email="verify@example.com")
        exp_raw, exp_obj = AccountActionToken.issue_token(
            user=user,
            purpose=AccountActionToken.PURPOSE_VERIFY_EMAIL,
            ttl=timedelta(hours=1),
        )
        exp_obj.expires_at = timezone.now() - timedelta(minutes=1)
        exp_obj.save(update_fields=["expires_at"])
        exp_resp = self.client.post(
            "/api/v1/accounts/verify-email/",
            {"token": exp_raw},
            format="json",
        )
        self.assertEqual(exp_resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_resend_verification_invalidates_older_token_and_is_non_enumerating(self):
        self.client.post(
            "/api/v1/accounts/register/",
            {"email": "resend@example.com", "password": "StrongPassword!2026"},
            format="json",
        )
        old_token = _extract_token_from_email(mail.outbox[0].body)

        resend_resp = self.client.post(
            "/api/v1/accounts/resend-verification/",
            {"email": "resend@example.com"},
            format="json",
        )
        self.assertEqual(resend_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 2)
        new_token = _extract_token_from_email(mail.outbox[1].body)

        # Old token must be invalidated
        old_resp = self.client.post(
            "/api/v1/accounts/verify-email/",
            {"token": old_token},
            format="json",
        )
        self.assertEqual(old_resp.status_code, status.HTTP_400_BAD_REQUEST)

        # New token succeeds
        new_resp = self.client.post(
            "/api/v1/accounts/verify-email/",
            {"token": new_token},
            format="json",
        )
        self.assertEqual(new_resp.status_code, status.HTTP_200_OK)

        # Unknown email returns same 200 without sending mail
        unknown_resp = self.client.post(
            "/api/v1/accounts/resend-verification/",
            {"email": "nobody@example.com"},
            format="json",
        )
        self.assertEqual(unknown_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 2)

    def test_concurrent_token_consumption_allows_only_one_success(self):
        user = User.objects.create_user(
            email="concurrent@example.com",
            password="StrongPassword!2026",
            email_verified=False,
        )
        raw_token, _ = AccountActionToken.issue_token(
            user=user,
            purpose=AccountActionToken.PURPOSE_VERIFY_EMAIL,
            ttl=timedelta(hours=1),
        )

        def _consume():
            from django.db import connections
            try:
                c = APIClient()
                return c.post(
                    "/api/v1/accounts/verify-email/",
                    {"token": raw_token},
                    format="json",
                ).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: _consume(), range(2)))

        self.assertEqual(sorted(results), [status.HTTP_200_OK, status.HTTP_400_BAD_REQUEST])

    def test_password_reset_success_blacklists_refresh_tokens_and_rejects_reuse_or_expired(self):
        user = User.objects.create_user(
            email="reset@example.com",
            password="OldStrongPassword!2026",
            email_verified=True,
        )
        login_resp = self.client.post(
            "/api/v1/auth/token/",
            {"email": "reset@example.com", "password": "OldStrongPassword!2026"},
            format="json",
        )
        self.assertEqual(login_resp.status_code, status.HTTP_200_OK)
        old_refresh = login_resp.data["refresh"]

        # Forgot password is non-enumerating
        unknown_forgot = self.client.post(
            "/api/v1/accounts/forgot-password/",
            {"email": "unknown@example.com"},
            format="json",
        )
        self.assertEqual(unknown_forgot.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 0)

        forgot_resp = self.client.post(
            "/api/v1/accounts/forgot-password/",
            {"email": "reset@example.com"},
            format="json",
        )
        self.assertEqual(forgot_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 1)
        reset_token = _extract_token_from_email(mail.outbox[0].body)

        reset_resp = self.client.post(
            "/api/v1/accounts/reset-password/",
            {"token": reset_token, "new_password": "NewStrongPassword!2026"},
            format="json",
        )
        self.assertEqual(reset_resp.status_code, status.HTTP_200_OK)

        # Existing refresh token must be blacklisted
        refresh_resp = self.client.post(
            "/api/v1/auth/token/refresh/",
            {"refresh": old_refresh},
            format="json",
        )
        self.assertEqual(refresh_resp.status_code, status.HTTP_401_UNAUTHORIZED)

        # Reusing reset token fails
        reuse_resp = self.client.post(
            "/api/v1/accounts/reset-password/",
            {"token": reset_token, "new_password": "AnotherPassword!2026"},
            format="json",
        )
        self.assertEqual(reuse_resp.status_code, status.HTTP_400_BAD_REQUEST)

        # Invalid token fails
        invalid_resp = self.client.post(
            "/api/v1/accounts/reset-password/",
            {"token": "invalid-token-value-123456", "new_password": "AnotherPassword!2026"},
            format="json",
        )
        self.assertEqual(invalid_resp.status_code, status.HTTP_400_BAD_REQUEST)

        # New password works
        new_login = self.client.post(
            "/api/v1/auth/token/",
            {"email": "reset@example.com", "password": "NewStrongPassword!2026"},
            format="json",
        )
        self.assertEqual(new_login.status_code, status.HTTP_200_OK)

    def test_existing_admin_created_account_defaults_to_verified_and_logs_in(self):
        admin_user = User.objects.create_superuser(
            email="admin@example.com",
            password="AdminStrongPassword!2026",
        )
        self.assertTrue(admin_user.email_verified)
        resp = self.client.post(
            "/api/v1/auth/token/",
            {"email": "admin@example.com", "password": "AdminStrongPassword!2026"},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertIn("access", resp.data)

    def test_rate_limiting_under_repeated_requests(self):
        cache.clear()
        statuses = []
        for _ in range(6):
            r = self.client.post(
                "/api/v1/accounts/forgot-password/",
                {"email": "ratelimit@example.com"},
                format="json",
            )
            statuses.append(r.status_code)
        self.assertEqual(statuses[:5], [status.HTTP_200_OK] * 5)
        self.assertEqual(statuses[5], status.HTTP_429_TOO_MANY_REQUESTS)
