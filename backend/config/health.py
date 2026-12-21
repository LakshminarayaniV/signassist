"""
Separate liveness and readiness health checks for production operations.

Security invariants:
- Never expose database hosts, credentials, file paths, secrets, or stack traces.
- Exempt from public auth rate throttles so load balancers / systemd probes stay reliable.
"""

from pathlib import Path
from django.conf import settings
from django.core.cache import cache
from django.db import connection
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView


class LivenessHealthView(APIView):
    """
    Lightweight process liveness probe (/api/v1/health/live/).
    Confirms WSGI/Django worker responsiveness without DB or cache I/O.
    """

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = []

    def get(self, request):
        return Response({"status": "ok"}, status=status.HTTP_200_OK)


class ReadinessHealthView(APIView):
    """
    Dependency readiness probe (/api/v1/health/ready/).
    Checks PostgreSQL connectivity + SERIALIZABLE isolation, cache round-trip,
    and MEDIA_ROOT availability without exposing internal paths or error details.
    """

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = []

    def get(self, request):
        checks = {}
        healthy = True

        # 1. PostgreSQL connectivity & isolation check
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
                cursor.execute("SHOW transaction_isolation")
                row = cursor.fetchone()
            iso = (row[0] if row else "").strip().lower()
            if iso == "serializable":
                checks["database"] = "ok"
            else:
                checks["database"] = "misconfigured"
                healthy = False
        except Exception:
            checks["database"] = "error"
            healthy = False

        # 2. Shared cache round-trip check
        try:
            probe_key = "signassist:health:ready_probe"
            cache.set(probe_key, "ok", timeout=15)
            val = cache.get(probe_key)
            cache.delete(probe_key)
            if val == "ok":
                checks["cache"] = "ok"
            else:
                checks["cache"] = "error"
                healthy = False
        except Exception:
            checks["cache"] = "error"
            healthy = False

        # 3. Media storage availability check (without exposing path)
        try:
            media_root = Path(settings.MEDIA_ROOT)
            if media_root.exists() and media_root.is_dir():
                checks["media"] = "ok"
            else:
                media_root.mkdir(parents=True, exist_ok=True)
                checks["media"] = "ok" if media_root.is_dir() else "error"
        except Exception:
            checks["media"] = "error"
            healthy = False

        http_status = status.HTTP_200_OK if healthy else status.HTTP_503_SERVICE_UNAVAILABLE
        return Response(
            {
                "status": "ready" if healthy else "unavailable",
                "checks": checks,
            },
            status=http_status,
        )
