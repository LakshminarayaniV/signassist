"""
Custom User model for SignAssist Phase 2 backend.

Design decisions:
- Uses email as the unique login identifier (not username).
- Preserves the concept of local_user_id to allow safe, explicit association
  with the existing SQLite user IDs on the desktop client.
  Accounts are linked only after successful central authentication and
  explicit validation — never by automatic username matching.
- AbstractBaseUser gives full control over fields and authentication.
- PermissionsMixin adds standard group/permission support for the admin.
"""

import hashlib
import secrets
import uuid
from datetime import timedelta
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone


class UserManager(BaseUserManager):
    """
    Custom manager that uses email as the unique identifier
    instead of Django's default username field.
    """

    def _create_user(self, email: str, password: str, **extra_fields):
        if not email:
            raise ValueError("An email address is required.")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email: str, password: str = None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email: str, password: str, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self._create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    """
    SignAssist central user account.

    Fields:
        id              — Auto-incrementing primary key (BigAutoField from settings).
        uuid            — Globally unique identifier for external references.
        email           — Unique login credential.
        display_name    — User-chosen display name (not unique).
        is_active       — Account enabled/disabled flag.
        is_staff        — Grants access to the Django admin site.
        date_joined     — Timestamp of account creation.
        last_login      — Updated automatically by SimpleJWT on each token obtain.

        local_user_id   — Optional: the integer user ID from the desktop SQLite
                          database. Populated only after the user explicitly links
                          their local account via authenticated device handshake.
                          Never auto-populated by username or email matching.
    """

    id = models.BigAutoField(primary_key=True)
    uuid = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False,
        db_index=True,
        help_text="Immutable globally unique identifier for external API references.",
    )
    email = models.EmailField(
        unique=True,
        db_index=True,
        help_text="Primary login credential. Must be unique across all accounts.",
    )
    username = models.CharField(
        max_length=150,
        unique=True,
        null=True,
        blank=True,
        help_text="Unique username for login across website and desktop.",
    )
    display_name = models.CharField(
        max_length=100,
        blank=True,
        default="",
        help_text="User-chosen display name shown in the UI. Not required to be unique.",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Inactive users cannot authenticate or use any API endpoint.",
    )
    is_staff = models.BooleanField(
        default=False,
        help_text="Grants access to the Django admin site.",
    )
    email_verified = models.BooleanField(
        default=True,
        help_text="Whether the user's email address has been verified. Existing admin-created accounts default to True.",
    )
    date_joined = models.DateTimeField(
        default=timezone.now,
        help_text="Timestamp when the account was created.",
    )

    # Explicit desktop account linkage field.
    # Null means the user has NOT yet linked a local desktop account.
    # Populated only via authenticated explicit association in Stage 3.
    local_user_id = models.PositiveIntegerField(
        null=True,
        blank=True,
        unique=True,
        help_text=(
            "Integer user ID from the desktop SQLite database. "
            "Only set after explicit, authenticated account linking. "
            "Never inferred from email or username matching."
        ),
    )

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []  # Only email and password are required for createsuperuser

    objects = UserManager()

    class Meta:
        verbose_name = "user"
        verbose_name_plural = "users"
        ordering = ["-date_joined"]
        indexes = [
            models.Index(fields=["email"], name="accounts_user_email_idx"),
            models.Index(fields=["uuid"], name="accounts_user_uuid_idx"),
        ]

    def __str__(self) -> str:
        return self.email

    def get_full_name(self) -> str:
        return self.display_name or self.email

    def get_short_name(self) -> str:
        return self.display_name or self.email.split("@")[0]


class AccountActionToken(models.Model):
    """
    Cryptographically secure, single-use, expiring token for email verification
    and password reset. Only the SHA-256 hash of the raw token is stored.
    """

    PURPOSE_VERIFY_EMAIL = "verify_email"
    PURPOSE_RESET_PASSWORD = "reset_password"
    PURPOSE_CHOICES = [
        (PURPOSE_VERIFY_EMAIL, "Email Verification"),
        (PURPOSE_RESET_PASSWORD, "Password Reset"),
    ]

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="action_tokens",
    )
    purpose = models.CharField(max_length=32, choices=PURPOSE_CHOICES, db_index=True)
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    expires_at = models.DateTimeField(db_index=True)
    used_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [
            models.Index(
                fields=["user", "purpose", "used_at"],
                name="accounts_tok_user_purp_idx",
            ),
        ]

    @staticmethod
    def hash_token(raw_token: str) -> str:
        return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    @classmethod
    def issue_token(cls, user: User, purpose: str, ttl: timedelta):
        from django.db import transaction

        now = timezone.now()
        raw_token = secrets.token_urlsafe(32)
        token_hash = cls.hash_token(raw_token)
        with transaction.atomic():
            cls.objects.filter(
                user=user,
                purpose=purpose,
                used_at__isnull=True,
            ).update(used_at=now)
            obj = cls.objects.create(
                user=user,
                purpose=purpose,
                token_hash=token_hash,
                expires_at=now + ttl,
            )
        return raw_token, obj

    @classmethod
    def consume_token(cls, raw_token: str, purpose: str):
        from django.db import OperationalError, transaction

        if not raw_token:
            return None
        now = timezone.now()
        token_hash = cls.hash_token(raw_token)
        try:
            with transaction.atomic():
                updated = cls.objects.filter(
                    token_hash=token_hash,
                    purpose=purpose,
                    used_at__isnull=True,
                    expires_at__gt=now,
                ).update(used_at=now)
                if updated != 1:
                    return None
                return cls.objects.select_related("user").get(token_hash=token_hash)
        except OperationalError:
            return None
