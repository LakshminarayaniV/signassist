"""
Accounts app tests — Stage 2.1.
Verifies the custom User model can be instantiated and queried
without requiring a live database (uses Django's TestCase with
the in-memory check path).
"""

from django.test import SimpleTestCase
from django.conf import settings


class UserModelConfigTest(SimpleTestCase):
    """Non-database tests verifying settings and model configuration."""

    def test_auth_user_model_is_accounts_user(self):
        """AUTH_USER_MODEL must point to accounts.User before migrations are run."""
        self.assertEqual(settings.AUTH_USER_MODEL, "accounts.User")

    def test_jwt_configured(self):
        """SimpleJWT configuration must exist in settings."""
        self.assertIn("SIMPLE_JWT", dir(settings) or settings.__dict__)
        jwt_settings = getattr(settings, "SIMPLE_JWT", {})
        self.assertIn("ACCESS_TOKEN_LIFETIME", jwt_settings)
        self.assertIn("REFRESH_TOKEN_LIFETIME", jwt_settings)
        self.assertTrue(jwt_settings.get("ROTATE_REFRESH_TOKENS"))
        self.assertTrue(jwt_settings.get("BLACKLIST_AFTER_ROTATION"))

    def test_rest_framework_configured(self):
        """REST_FRAMEWORK must have JWT as the default authentication class."""
        rf = settings.REST_FRAMEWORK
        self.assertIn(
            "rest_framework_simplejwt.authentication.JWTAuthentication",
            rf["DEFAULT_AUTHENTICATION_CLASSES"],
        )

    def test_database_engine_is_postgresql(self):
        """The default database engine must be PostgreSQL."""
        engine = settings.DATABASES["default"]["ENGINE"]
        self.assertEqual(engine, "django.db.backends.postgresql")

    def test_installed_apps_includes_accounts(self):
        """accounts app must be in INSTALLED_APPS."""
        self.assertIn("accounts", settings.INSTALLED_APPS)

    def test_installed_apps_includes_token_blacklist(self):
        """Token blacklist app must be installed for refresh token rotation."""
        self.assertIn("rest_framework_simplejwt.token_blacklist", settings.INSTALLED_APPS)

    def test_cors_headers_in_installed_apps(self):
        """django-cors-headers must be installed."""
        self.assertIn("corsheaders", settings.INSTALLED_APPS)

    def test_cors_middleware_first(self):
        """CorsMiddleware must precede CommonMiddleware."""
        middleware = settings.MIDDLEWARE
        cors_idx = next(
            (i for i, m in enumerate(middleware) if "CorsMiddleware" in m), None
        )
        common_idx = next(
            (i for i, m in enumerate(middleware) if "CommonMiddleware" in m), None
        )
        self.assertIsNotNone(cors_idx, "CorsMiddleware not found in MIDDLEWARE")
        self.assertIsNotNone(common_idx, "CommonMiddleware not found in MIDDLEWARE")
        self.assertLess(cors_idx, common_idx, "CorsMiddleware must come before CommonMiddleware")


class VerifiedTokenObtainPairSerializerTest(SimpleTestCase):
    """Verifies username/email resolution in VerifiedTokenObtainPairSerializer."""

    def test_resolves_username_and_email_case_insensitively(self):
        from unittest.mock import MagicMock, patch
        from rest_framework.exceptions import AuthenticationFailed
        from accounts.serializers import VerifiedTokenObtainPairSerializer

        fake_user = MagicMock(email="alice@example.com", username="alice_user", is_active=True, email_verified=True)

        with patch("accounts.serializers.User.objects") as mock_mgr, \
             patch("rest_framework_simplejwt.serializers.TokenObtainPairSerializer.validate", return_value={"access": "a", "refresh": "r"}) as mock_super:
            mock_mgr.filter.return_value.first.return_value = fake_user

            # Valid email + uppercase email
            for ident in ("alice@example.com", "ALICE@EXAMPLE.COM"):
                s = VerifiedTokenObtainPairSerializer()
                s.user = fake_user
                res = s.validate({"email": ident, "password": "Secret123!"})
                self.assertEqual(res, {"access": "a", "refresh": "r"})

            # Valid username + uppercase username
            for ident in ("alice_user", "ALICE_USER"):
                s = VerifiedTokenObtainPairSerializer()
                s.user = fake_user
                res = s.validate({"email": ident, "password": "Secret123!"})
                self.assertEqual(res, {"access": "a", "refresh": "r"})

            # Missing identifier rejected
            with self.assertRaises(AuthenticationFailed):
                VerifiedTokenObtainPairSerializer().validate({"email": "   ", "password": "Secret123!"})

            self.assertEqual(mock_super.call_count, 4)


class AccountActionTokenAndMigrationTests(
    __import__("django.test", fromlist=["TestCase"]).TestCase
):
    def test_issue_and_consume_token_stores_token_hash(self):
        from datetime import timedelta
        from accounts.models import AccountActionToken, User

        user = User.objects.create_user(
            email="token_test@example.com",
            username="token_test_user",
            password="Password123!",
        )
        raw_token, token_obj = AccountActionToken.issue_token(
            user=user,
            purpose=AccountActionToken.PURPOSE_VERIFY_EMAIL,
            ttl=timedelta(hours=1),
        )
        self.assertEqual(len(token_obj.token_hash), 64)
        self.assertEqual(token_obj.token_hash, AccountActionToken.hash_token(raw_token))
        self.assertIsNone(token_obj.used_at)

        consumed = AccountActionToken.consume_token(
            raw_token=raw_token,
            purpose=AccountActionToken.PURPOSE_VERIFY_EMAIL,
        )
        self.assertIsNotNone(consumed)
        self.assertIsNotNone(consumed.used_at)

    def test_migration_0005_drops_legacy_code_hash_when_present_and_noop_when_absent(self):
        import importlib
        import sqlite3
        from types import SimpleNamespace

        mig = importlib.import_module("accounts.migrations.0005_drop_legacy_code_hash")
        conn = sqlite3.connect(":memory:")
        conn.execute(
            "CREATE TABLE accounts_accountactiontoken ("
            "id INTEGER PRIMARY KEY, "
            "token_hash TEXT NOT NULL, "
            "code_hash TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO accounts_accountactiontoken (id, token_hash, code_hash) "
            "VALUES (1, 'abc123', 'legacy_hash')"
        )
        conn.commit()

        from contextlib import closing
        fake_conn = SimpleNamespace(vendor="sqlite", cursor=lambda: closing(conn.cursor()))
        fake_editor = SimpleNamespace(connection=fake_conn)

        mig.drop_legacy_code_hash(None, fake_editor)
        cols = {row[1] for row in conn.execute("PRAGMA table_info(accounts_accountactiontoken)").fetchall()}
        self.assertNotIn("code_hash", cols)
        self.assertIn("token_hash", cols)
        row = conn.execute("SELECT id, token_hash FROM accounts_accountactiontoken WHERE id=1").fetchone()
        self.assertEqual(row, (1, "abc123"))

        # Idempotent no-op when code_hash is already absent
        mig.drop_legacy_code_hash(None, fake_editor)
        conn.close()

    def test_migration_0004_resolves_duplicates_empty_whitespace_and_null_deterministically(self):
        import importlib
        from types import SimpleNamespace

        mig4 = importlib.import_module("accounts.migrations.0004_remove_user_display_name")

        class FakeUser:
            def __init__(self, uid, username):
                self.id = uid
                self.username = username
                self.saved = False

            def save(self, update_fields=None):
                self.saved = True

        users = [
            FakeUser(1, "Alice Smith"),
            FakeUser(2, "alice smith"),   # case-insensitive duplicate
            FakeUser(3, "Alice Smith"),   # exact duplicate
            FakeUser(4, ""),              # empty string
            FakeUser(5, "   "),           # whitespace-only
            FakeUser(6, None),            # NULL
        ]

        class FakeQS:
            def order_by(self, field):
                return sorted(users, key=lambda u: u.id)

        class FakeManager:
            def all(self):
                return FakeQS()

        fake_apps = SimpleNamespace(
            get_model=lambda app, model: SimpleNamespace(objects=FakeManager())
        )
        mig4.normalize_empty_usernames(fake_apps, None)

        self.assertEqual(users[0].username, "Alice Smith")
        self.assertFalse(users[0].saved)
        self.assertEqual(users[1].username, "alice smith_2")
        self.assertEqual(users[2].username, "Alice Smith_3")
        self.assertEqual(users[3].username, "user_4")
        self.assertEqual(users[4].username, "user_5")
        self.assertEqual(users[5].username, "user_6")
        # All resulting usernames are non-empty and case-insensitively unique
        lowered = [u.username.lower() for u in users]
        self.assertEqual(len(lowered), len(set(lowered)))

    def test_deliver_email_selects_brevo_when_key_present_and_smtp_when_absent(self):
        from unittest.mock import MagicMock, patch
        from django.test import override_settings
        from accounts.views import _deliver_email

        fake_resp = MagicMock()
        fake_resp.status = 201
        fake_resp.__enter__ = lambda s: s
        fake_resp.__exit__ = lambda s, *a: False

        with override_settings(BREVO_API_KEY="test-brevo-key", DEFAULT_FROM_EMAIL="noreply@example.com"):
            with patch("accounts.views.urllib.request.urlopen", return_value=fake_resp) as mock_url, \
                 patch("accounts.views.send_mail") as mock_smtp:
                _deliver_email("Subj", "Body", "user@example.com")
                self.assertEqual(mock_url.call_count, 1)
                self.assertEqual(mock_smtp.call_count, 0)

        with override_settings(BREVO_API_KEY="", DEFAULT_FROM_EMAIL="noreply@example.com"):
            with patch.dict("os.environ", {"BREVO_API_KEY": ""}, clear=False), \
                 patch("accounts.views.urllib.request.urlopen") as mock_url, \
                 patch("accounts.views.send_mail") as mock_smtp:
                _deliver_email("Subj", "Body", "user@example.com")
                self.assertEqual(mock_url.call_count, 0)
                self.assertEqual(mock_smtp.call_count, 1)

    def test_admin_exposes_email_verified_readonly_and_hides_token_hash(self):
        from django.contrib import admin
        from accounts.models import AccountActionToken, User

        user_admin = admin.site._registry[User]
        self.assertIn("email_verified", user_admin.list_display)
        self.assertIn("email_verified", user_admin.readonly_fields)

        token_admin = admin.site._registry[AccountActionToken]
        self.assertIn("token_hash", token_admin.exclude)
        self.assertNotIn("token_hash", token_admin.list_display)
        self.assertNotIn("token_hash", token_admin.readonly_fields)

    def test_deliver_email_brevo_http_error_does_not_fallback_to_smtp(self):
        import io
        import urllib.error
        from unittest.mock import patch
        from django.test import override_settings
        from accounts.views import _deliver_email

        http_err = urllib.error.HTTPError(
            url="https://api.brevo.com/v3/smtp/email",
            code=401,
            msg="Unauthorized",
            hdrs=None,
            fp=io.BytesIO(b'{"message":"Key not found"}'),
        )
        with override_settings(BREVO_API_KEY="bad-key", DEFAULT_FROM_EMAIL="noreply@example.com"):
            with patch("accounts.views.urllib.request.urlopen", side_effect=http_err), \
                 patch("accounts.views.send_mail") as mock_smtp:
                with self.assertRaises(OSError):
                    _deliver_email("Subj", "Body", "user@example.com")
                self.assertEqual(mock_smtp.call_count, 0)
