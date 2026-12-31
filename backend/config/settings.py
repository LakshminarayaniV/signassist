"""
SignAssist Backend — Django Settings
Stage 2.1: Backend Scaffolding

All sensitive values are read from environment variables (via .env).
Never hardcode secrets.
"""

import importlib.util
import os
import sys
from pathlib import Path
from datetime import timedelta
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Base directory and environment loading
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent

# Load .env file from the backend root directory
load_dotenv(BASE_DIR / ".env")

# ---------------------------------------------------------------------------
# Core security settings
# ---------------------------------------------------------------------------
SECRET_KEY = os.environ["SECRET_KEY"]

DEBUG = os.getenv("DEBUG", "False").strip().lower() in ("true", "1", "yes")
TESTING = ("test" in sys.argv) or bool(os.getenv("PYTEST_CURRENT_TEST", ""))
DEV_FALLBACK_DEVICE_MASTER_KEY = "signassist-v1-dev-master-key-32bytes-secret-token-12345"

ALLOWED_HOSTS = [
    h.strip()
    for h in os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if h.strip()
]


def validate_production_secrets(
    *,
    debug: bool,
    testing: bool,
    secret_key: str,
    device_master_key: str,
    device_master_keys: dict = None,
    allowed_hosts: list = None,
    caches: dict = None,
):
    """
    Fail closed on startup whenever DEBUG=False (outside test runner) if required
    cryptographic secrets, host controls, or shared cache controls are invalid.
    Never includes secret material in exception messages.
    """
    if debug or testing:
        return

    sk = (secret_key or "").strip()
    if not sk or sk.startswith("django-insecure-") or len(sk) < 32:
        raise ImproperlyConfigured(
            "Production configuration error: SECRET_KEY must be explicitly set to a strong >=32 character secret when DEBUG=False."
        )

    master_ring = device_master_keys or {}
    has_strong_ring_key = any(
        isinstance(v, str) and len(v.strip()) >= 32 and v.strip() != DEV_FALLBACK_DEVICE_MASTER_KEY
        for v in master_ring.values()
    )
    dmk = (device_master_key or "").strip()
    if (not dmk or dmk == DEV_FALLBACK_DEVICE_MASTER_KEY or len(dmk) < 32) and not has_strong_ring_key:
        raise ImproperlyConfigured(
            "Production configuration error: DEVICE_MASTER_KEY must be explicitly set to a strong >=32 character non-default secret when DEBUG=False."
        )

    if allowed_hosts is not None and (not allowed_hosts or "*" in allowed_hosts):
        raise ImproperlyConfigured(
            "Production configuration error: ALLOWED_HOSTS must name explicit hosts (no '*' wildcard) when DEBUG=False."
        )

    if caches is not None:
        default_cache_backend = (caches.get("default", {}) or {}).get("BACKEND", "")
        if default_cache_backend.endswith(("LocMemCache", "DummyCache")):
            raise ImproperlyConfigured(
                "Production configuration error: shared cache backend (DatabaseCache or RedisCache) is required when DEBUG=False."
            )


DEVICE_MASTER_KEY = os.getenv("DEVICE_MASTER_KEY", "").strip()
DEVICE_MASTER_KEY_VERSION = os.getenv("DEVICE_MASTER_KEY_VERSION", "v1").strip() or "v1"

if DEBUG or TESTING:
    if not DEVICE_MASTER_KEY:
        DEVICE_MASTER_KEY = DEV_FALLBACK_DEVICE_MASTER_KEY
else:
    validate_production_secrets(
        debug=DEBUG,
        testing=TESTING,
        secret_key=SECRET_KEY,
        device_master_key=DEVICE_MASTER_KEY,
        allowed_hosts=ALLOWED_HOSTS,
    )

# ---------------------------------------------------------------------------
# Application definition
# ---------------------------------------------------------------------------
INSTALLED_APPS = [
    # Django built-ins
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",

    # Third-party
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",

    # SignAssist apps
    "accounts",
    "devices",
    "gestures",
    "model_artifacts",
    "idempotency",
    "sync",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",        # Must be before CommonMiddleware
    "django.middleware.security.SecurityMiddleware",
    *(
        ["whitenoise.middleware.WhiteNoiseMiddleware"]
        if importlib.util.find_spec("whitenoise")
        else []
    ),
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ---------------------------------------------------------------------------
# Database — PostgreSQL via environment variables
# No fallback to SQLite; PostgreSQL is required for the backend.
# The existing signassist/database/signassist.db is never touched here.
# ---------------------------------------------------------------------------
_db_options = {
    # Enforce strict serializability for idempotency & sync invariants
    "options": "-c default_transaction_isolation=serializable",
}
_db_sslmode = os.getenv("DB_SSLMODE", "").strip()
if _db_sslmode:
    _db_options["sslmode"] = _db_sslmode

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["DB_NAME"],
        "USER": os.environ["DB_USER"],
        "PASSWORD": os.environ["DB_PASSWORD"],
        "HOST": os.getenv("DB_HOST", "localhost"),
        "PORT": os.getenv("DB_PORT", "5432"),
        "OPTIONS": _db_options,
        "CONN_MAX_AGE": int(os.getenv("DB_CONN_MAX_AGE", "60")),
        "CONN_HEALTH_CHECKS": True,
    }
}

# ---------------------------------------------------------------------------
# Cache Backend — Shared cache across Gunicorn workers for rate limiting
# ---------------------------------------------------------------------------
REDIS_URL = os.getenv("REDIS_URL", "").strip()
CACHE_BACKEND_MODE = os.getenv("CACHE_BACKEND", "").strip().lower()
DB_CACHE_TABLE = os.getenv("DB_CACHE_TABLE", "signassist_cache").strip() or "signassist_cache"

def build_caches(debug: bool, testing: bool, redis_url: str = "", cache_mode: str = "", cache_table: str = "signassist_cache"):
    if cache_mode == "locmem" and (debug or testing):
        return {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    if redis_url and (cache_mode in ("", "redis")):
        return {
            "default": {
                "BACKEND": "django.core.cache.backends.redis.RedisCache",
                "LOCATION": redis_url,
            }
        }
    if cache_mode == "db" or (not debug and not testing):
        return {
            "default": {
                "BACKEND": "django.core.cache.backends.db.DatabaseCache",
                "LOCATION": cache_table,
            }
        }
    return {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

CACHES = build_caches(
    debug=DEBUG,
    testing=TESTING,
    redis_url=REDIS_URL,
    cache_mode=CACHE_BACKEND_MODE,
    cache_table=DB_CACHE_TABLE,
)

# ---------------------------------------------------------------------------
# Custom user model — must be set before any migration is generated
# ---------------------------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"

# ---------------------------------------------------------------------------
# Password validation
# ---------------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------------------------------------------------------------------------
# Django REST Framework
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    # JWT is the default authentication class
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    # All endpoints require authentication by default;
    # public endpoints declare AllowAny explicitly.
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    # Consistent JSON rendering; BrowsableAPI disabled in production
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ]
    + (["rest_framework.renderers.BrowsableAPIRenderer"] if DEBUG else []),
    # Pagination
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
    # Throttling (can be tuned per-view)
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "20/minute",
        "user": "120/minute",
        "register": os.getenv("THROTTLE_REGISTER", "10/hour"),
        "verify_email": os.getenv("THROTTLE_VERIFY_EMAIL", "20/hour"),
        "resend_verification": os.getenv("THROTTLE_RESEND_VERIFICATION", "5/hour"),
        "forgot_password": os.getenv("THROTTLE_FORGOT_PASSWORD", "5/hour"),
        "reset_password": os.getenv("THROTTLE_RESET_PASSWORD", "10/hour"),
    },
}

# ---------------------------------------------------------------------------
# SimpleJWT Configuration
# ---------------------------------------------------------------------------
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(
        minutes=int(os.getenv("JWT_ACCESS_TOKEN_LIFETIME_MINUTES", "60"))
    ),
    "REFRESH_TOKEN_LIFETIME": timedelta(
        days=int(os.getenv("JWT_REFRESH_TOKEN_LIFETIME_DAYS", "30"))
    ),
    "ROTATE_REFRESH_TOKENS": True,       # Issue new refresh token on each refresh
    "BLACKLIST_AFTER_ROTATION": True,    # Invalidate old refresh tokens
    "UPDATE_LAST_LOGIN": True,           # Update User.last_login on token obtain
    "ALGORITHM": "HS256",
    "SIGNING_KEY": SECRET_KEY,
    "AUTH_HEADER_TYPES": ("Bearer",),
    "AUTH_HEADER_NAME": "HTTP_AUTHORIZATION",
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
    "TOKEN_OBTAIN_SERIALIZER": "rest_framework_simplejwt.serializers.TokenObtainPairSerializer",
    "TOKEN_REFRESH_SERIALIZER": "rest_framework_simplejwt.serializers.TokenRefreshSerializer",
    "TOKEN_BLACKLIST_ENABLED": True,
}

# ---------------------------------------------------------------------------
# CORS & Production Security Headers
# ---------------------------------------------------------------------------
CORS_ALLOWED_ORIGINS = [
    o.strip()
    for o in os.getenv(
        "CORS_ALLOWED_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,https://signassist.pages.dev",
    ).split(",")
    if o.strip()
]
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOW_CREDENTIALS = True

CSRF_TRUSTED_ORIGINS = [
    o.strip()
    for o in os.getenv("CSRF_TRUSTED_ORIGINS", "").split(",")
    if o.strip()
]

SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
X_FRAME_OPTIONS = "DENY"
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True

if not DEBUG and not TESTING:
    SECURE_SSL_REDIRECT = os.getenv("SECURE_SSL_REDIRECT", "True").strip().lower() in ("true", "1", "yes")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "31536000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = os.getenv("SECURE_HSTS_PRELOAD", "True").strip().lower() in ("true", "1", "yes")
    if os.getenv("USE_X_FORWARDED_PROTO", "True").strip().lower() in ("true", "1", "yes"):
        SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# ---------------------------------------------------------------------------
# Sync Tombstone & Cursor Retention Policy
# ---------------------------------------------------------------------------
SYNC_TOMBSTONE_RETENTION_DAYS = max(1, int(os.getenv("SYNC_TOMBSTONE_RETENTION_DAYS", "30")))
SYNC_CURSOR_MAX_AGE_DAYS = max(
    SYNC_TOMBSTONE_RETENTION_DAYS,
    int(os.getenv("SYNC_CURSOR_MAX_AGE_DAYS", str(SYNC_TOMBSTONE_RETENTION_DAYS))),
)

# ---------------------------------------------------------------------------
# Internationalization
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Static files
# ---------------------------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = Path(os.getenv("STATIC_ROOT", str(BASE_DIR / "staticfiles")))
WHITENOISE_USE_FINDERS = True

# ---------------------------------------------------------------------------
# Media files (uploads, artifacts)
# ---------------------------------------------------------------------------
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", str(BASE_DIR / "media")))
MEDIA_STORAGE_MODE = os.getenv("MEDIA_STORAGE_MODE", "fs").strip().lower() or "fs"

# ---------------------------------------------------------------------------
# Default primary key field type
# ---------------------------------------------------------------------------
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Email & Public Auth Configuration (Stage 5.1)
# ---------------------------------------------------------------------------
FRONTEND_BASE_URL = os.getenv("FRONTEND_BASE_URL", "http://127.0.0.1:5173")
EMAIL_BACKEND = os.getenv(
    "EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend"
    if DEBUG
    else "django.core.mail.backends.smtp.EmailBackend",
)
EMAIL_HOST = os.getenv("EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "True").lower() in ("true", "1", "yes")
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_TIMEOUT = int(os.getenv("EMAIL_TIMEOUT", "10"))
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", EMAIL_HOST_USER)
BREVO_API_KEY = os.getenv("BREVO_API_KEY", "").strip()
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "").strip()

# ---------------------------------------------------------------------------
# Structured Logging with Secret Redaction (Stage 5.6)
# ---------------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "redact_secrets": {
            "()": "config.logging_filters.RedactingFilter",
        },
    },
    "formatters": {
        "standard": {
            "format": "%(asctime)s %(levelname)s %(name)s %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "filters": ["redact_secrets"],
            "formatter": "standard",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": os.getenv("LOG_LEVEL", "INFO"),
    },
    "loggers": {
        "django.security": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
        "signassist.security": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
    },
}
