from django.contrib import admin
from .models import ModelArtifact


@admin.register(ModelArtifact)
class ModelArtifactAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "device",
        "validation_status",
        "is_active",
        "n_samples",
        "n_classes",
        "created_at",
        "validated_at",
        "activated_at",
    )
    list_filter = ("validation_status", "is_active", "pipeline_version")
    search_fields = ("user__email", "trained_on_device_name", "id")
    readonly_fields = (
        "id",
        "created_at",
        "validated_at",
        "activated_at",
        "trained_on_device_uuid",
    )
