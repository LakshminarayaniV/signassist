from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.utils.translation import gettext_lazy as _
from .models import AccountActionToken, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    """Admin configuration for the custom User model."""

    list_display = ["email", "username", "email_verified", "is_active", "is_staff", "date_joined", "local_user_id"]
    list_filter = ["email_verified", "is_active", "is_staff", "is_superuser"]
    search_fields = ["email", "username"]
    ordering = ["-date_joined"]
    readonly_fields = ["uuid", "email_verified", "date_joined", "last_login"]

    fieldsets = (
        (None, {"fields": ("email", "password")}),
        (_("Personal info"), {"fields": ("username", "uuid")}),
        (_("Desktop linkage"), {"fields": ("local_user_id",)}),
        (
            _("Permissions"),
            {
                "fields": (
                    "is_active",
                    "is_staff",
                    "is_superuser",
                    "groups",
                    "user_permissions",
                )
            },
        ),
        (_("Important dates"), {"fields": ("last_login", "date_joined")}),
    )

    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "password1", "password2"),
            },
        ),
    )

    # Override username_field reference since we use email
    USERNAME_FIELD = "email"


@admin.register(AccountActionToken)
class AccountActionTokenAdmin(admin.ModelAdmin):
    """Read-only admin view for AccountActionToken without exposing token_hash."""

    list_display = ["id", "user", "purpose", "created_at", "expires_at", "used_at"]
    list_filter = ["purpose", "used_at"]
    search_fields = ["user__email", "user__username"]
    ordering = ["-created_at"]
    exclude = ["token_hash"]
    readonly_fields = ["id", "user", "purpose", "created_at", "expires_at", "used_at"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
