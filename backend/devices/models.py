import uuid
from django.conf import settings
from django.db import models


class Device(models.Model):
    DEVICE_TYPE_CHOICES = [
        ("desktop", "Desktop"),
        ("web", "Web"),
        ("other", "Other"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="devices",
    )
    device_name = models.CharField(max_length=120)
    device_type = models.CharField(max_length=30, choices=DEVICE_TYPE_CHOICES)
    os_info = models.CharField(max_length=200, blank=True, default="")
    secret_hash = models.CharField(max_length=64)
    is_active = models.BooleanField(default=True)
    registered_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    # Hardened Cryptographic Authentication (Stage 2.3.5)
    key_version = models.PositiveIntegerField(
        default=1,
        help_text="Active device secret version for HKDF derivation",
    )
    master_key_version = models.CharField(
        max_length=10,
        default="v1",
        help_text="Master key ring version used to derive active secret",
    )
    pending_key_version = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Staged key version during two-phase rotation",
    )
    pending_secret_hash = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Staged secret hash during two-phase rotation",
    )

    # Cursor & Resync Tracking (Stage 4 Milestone 4.3)
    last_sync_pull_at = models.DateTimeField(null=True, blank=True)
    last_cursor_timestamp = models.DateTimeField(null=True, blank=True)
    requires_full_resync = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                check=models.Q(device_type__in=["desktop", "web", "other"]),
                name="valid_device_type",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "is_active"], name="devices_dev_user_act_idx"),
            models.Index(fields=["registered_at"], name="devices_dev_reg_at_idx"),
        ]

    def __str__(self):
        return f"{self.device_name} ({self.device_type}) - User {self.user_id}"


class DeviceNonce(models.Model):
    """
    Shared atomic nonce tracking store for multi-worker replay protection.
    Provides sub-millisecond atomic claims via unique constraint.
    """
    device_id = models.UUIDField(db_index=True)
    nonce = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        unique_together = [("device_id", "nonce")]
        indexes = [
            models.Index(fields=["expires_at"], name="devices_nonce_exp_idx"),
        ]

    def __str__(self):
        return f"{self.device_id}:{self.nonce}"

