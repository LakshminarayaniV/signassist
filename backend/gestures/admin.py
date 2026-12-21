from django.contrib import admin
from .models import Gesture, GestureSample, GestureMapping


@admin.register(Gesture)
class GestureAdmin(admin.ModelAdmin):
    list_display = ("id", "uuid", "user", "name", "created_at", "updated_at")
    search_fields = ("name", "user__email")
    readonly_fields = ("id", "uuid", "created_at", "updated_at")


@admin.register(GestureSample)
class GestureSampleAdmin(admin.ModelAdmin):
    list_display = ("id", "uuid", "gesture", "user", "created_at")
    search_fields = ("gesture__name", "user__email")
    readonly_fields = ("id", "uuid", "created_at")


@admin.register(GestureMapping)
class GestureMappingAdmin(admin.ModelAdmin):
    list_display = ("id", "uuid", "gesture", "user", "action_type", "is_active", "created_at")
    list_filter = ("action_type", "is_active")
    search_fields = ("gesture__name", "user__email")
    readonly_fields = ("id", "uuid", "created_at", "updated_at")
