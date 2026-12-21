from django.contrib import admin
from .models import IdempotencyRecord, OutboxMessage


@admin.register(IdempotencyRecord)
class IdempotencyRecordAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "endpoint",
        "idempotency_key",
        "status",
        "response_code",
        "created_at",
        "lease_expires_at",
    )
    list_filter = ("status", "endpoint")
    search_fields = ("idempotency_key", "user__email", "endpoint")
    readonly_fields = ("created_at", "updated_at")


@admin.register(OutboxMessage)
class OutboxMessageAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "event_type",
        "status",
        "attempts",
        "max_attempts",
        "created_at",
        "process_after",
        "sent_at",
    )
    list_filter = ("status", "event_type")
    search_fields = ("event_type", "dedup_key", "user__email")
    readonly_fields = ("created_at", "sent_at")
