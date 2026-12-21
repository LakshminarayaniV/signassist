from django.contrib import admin
from .models import Device


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "device_name",
        "device_type",
        "is_active",
        "registered_at",
        "last_seen_at",
    )
    list_filter = ("device_type", "is_active")
    search_fields = ("device_name", "user__email")
    readonly_fields = ("id", "registered_at")
