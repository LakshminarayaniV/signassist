"""
Root URL configuration for SignAssist backend.
Stage 2.1: Only the admin and JWT auth endpoints are wired.
Application API endpoints will be added in Stage 2.2.
"""

from django.contrib import admin
from django.urls import path, include
from rest_framework_simplejwt.views import TokenBlacklistView
from config.health import LivenessHealthView, ReadinessHealthView
from sync.views import ActivityEventListView, UserSettingsView
from accounts.views import (
    VerifiedTokenObtainPairView,
    VerifiedTokenRefreshView,
)

urlpatterns = [
    # Health checks (liveness & readiness)
    path("api/v1/health/live/", LivenessHealthView.as_view(), name="health_live"),
    path("api/v1/health/ready/", ReadinessHealthView.as_view(), name="health_ready"),

    # Django admin
    path("admin/", admin.site.urls),

    # JWT token endpoints
    path("api/v1/auth/token/", VerifiedTokenObtainPairView.as_view(), name="token_obtain_pair"),
    path("api/v1/auth/token/refresh/", VerifiedTokenRefreshView.as_view(), name="token_refresh"),
    path("api/v1/auth/token/blacklist/", TokenBlacklistView.as_view(), name="token_blacklist"),

    # Application API endpoints (Stage 2.3.2)
    path("api/v1/accounts/settings/", UserSettingsView.as_view(), name="user_settings"),
    path("api/v1/accounts/", include("accounts.urls")),
    path("api/v1/activities/", ActivityEventListView.as_view(), name="activity_list"),
    path("api/v1/devices/", include("devices.urls")),
    path("api/v1/gestures/", include("gestures.urls")),
    path("api/v1/model-artifacts/", include("model_artifacts.urls")),
    path("api/v1/sync/", include("sync.urls")),
]
