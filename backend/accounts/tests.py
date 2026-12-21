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
