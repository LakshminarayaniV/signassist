from django.conf import settings
from django.db import models
from django.utils import timezone


class IdempotencyRecord(models.Model):
    STATUS_CHOICES = [
        ("PROCESSING", "Processing"),
        ("COMPLETED", "Completed"),
        ("FAILED", "Failed"),
    ]

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="idempotency_records",
    )
    endpoint = models.CharField(max_length=200)
    idempotency_key = models.CharField(max_length=128)
    payload_hash = models.CharField(max_length=64)
    status = models.CharField(
        max_length=12,
        choices=STATUS_CHOICES,
        default="PROCESSING",
    )
    lease_token = models.CharField(max_length=32)
    lease_expires_at = models.DateTimeField()
    response_code = models.PositiveSmallIntegerField(null=True, blank=True)
    response_body = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "endpoint", "idempotency_key"],
                name="unique_idempotency_key_per_user_endpoint",
            ),
            models.CheckConstraint(
                check=models.Q(status__in=["PROCESSING", "COMPLETED", "FAILED"]),
                name="valid_idempotency_status",
            ),
        ]
        indexes = [
            models.Index(
                fields=["status", "lease_expires_at"],
                name="idemp_rec_status_lease_idx",
            ),
            models.Index(
                fields=["user", "endpoint"],
                name="idemp_rec_user_endp_idx",
            ),
        ]

    def __str__(self):
        return f"Idempotency {self.endpoint} [{self.idempotency_key}] ({self.status}) - User {self.user_id}"


class OutboxMessage(models.Model):
    STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("SENT", "Sent"),
        ("FAILED", "Failed"),
    ]

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="outbox_messages",
    )
    event_type = models.CharField(max_length=80)
    payload = models.JSONField()
    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default="PENDING",
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=5)
    dedup_key = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    process_after = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True, default="")

    class Meta:
        constraints = [
            models.CheckConstraint(
                check=models.Q(status__in=["PENDING", "SENT", "FAILED"]),
                name="valid_outbox_status",
            ),
            models.CheckConstraint(
                check=models.Q(attempts__gte=0),
                name="outbox_attempts_non_negative",
            ),
            models.CheckConstraint(
                check=models.Q(max_attempts__gt=0),
                name="outbox_max_attempts_positive",
            ),
            models.UniqueConstraint(
                fields=["user", "dedup_key"],
                condition=models.Q(user__isnull=False),
                name="outbox_user_event_dedup_uk",
            ),
            models.UniqueConstraint(
                fields=["dedup_key"],
                condition=models.Q(user__isnull=True),
                name="outbox_sys_event_dedup_uk",
            ),
        ]
        indexes = [
            models.Index(
                fields=["status", "process_after"],
                name="outbox_stat_proc_aft_idx",
            ),
            models.Index(
                fields=["user", "event_type"],
                name="outbox_user_event_idx",
            ),
        ]

    def __str__(self):
        return f"OutboxMessage {self.id} [{self.event_type}] ({self.status})"


class TombstoneCompactionCheckpoint(models.Model):
    """
    Tracks the oldest guaranteed retained tombstone timestamp across the cluster.
    Any device sync cursor strictly older than `compacted_before` must be rejected
    as stale and instructed to perform an authoritative full resync.
    """

    id = models.BigAutoField(primary_key=True)
    key = models.CharField(max_length=32, unique=True, default="global")
    compacted_before = models.DateTimeField(null=True, blank=True)
    deleted_count = models.BigIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"TombstoneCheckpoint({self.key}: before={self.compacted_before})"
