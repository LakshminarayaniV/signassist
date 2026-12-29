import hashlib
import json
import os
import re
import urllib.parse
import uuid
from datetime import datetime, timezone

import requests

from .hmac_signer import DesktopDeviceHMACSigner


class CloudAPIError(Exception):
    def __init__(self, message: str, status_code: int = None, detail=None):
        super().__init__(message)
        self.status_code = status_code
        self.detail = detail


class InsecureTransportError(CloudAPIError):
    """Raised when non-HTTPS base_url is configured without explicit localhost override."""


class AuthenticationError(CloudAPIError):
    """401 Unauthorized or exhausted refresh token."""


class DeviceRevokedError(CloudAPIError):
    """403 Forbidden due to revoked or unauthorized device."""


class ClockSkewError(CloudAPIError):
    """408 Request Timeout due to client/server clock drift > 300s."""


class NonceReplayError(CloudAPIError):
    """409 Conflict due to replayed nonce."""


class IdempotencyConflictError(CloudAPIError):
    """409/422 conflict on X-Idempotency-Key payload or lease."""


class StaleCursorError(CloudAPIError):
    """410 Gone (or CURSOR_STALE) when sync cursor predates compacted tombstones or max age."""


class ValidationFailedError(CloudAPIError):
    """400 Bad Request validation failure."""


class TransientServerError(CloudAPIError):
    """429 / 5xx retryable server error."""


class NetworkUnavailableError(CloudAPIError):
    """Transport connectivity or timeout failure."""


def validate_base_url(base_url: str, allow_insecure_localhost: bool = False) -> str:
    cleaned = (base_url or "").strip().rstrip("/")
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme == "https" and parsed.netloc:
        return cleaned
    if parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost", "::1"):
        env_allow = os.environ.get("SIGNASSIST_ALLOW_INSECURE_LOCALHOST", "") == "1"
        if allow_insecure_localhost or env_allow:
            return cleaned
    raise InsecureTransportError(
        "Cloud base_url must use HTTPS (http://localhost requires explicit dev override)."
    )


def redact_sensitive_text(text: str, max_len: int = 300) -> str:
    """Scrubs Bearer tokens, JWTs, raw hex secrets, and credential parameters from error text."""
    cleaned = str(text or "").strip()
    if not cleaned:
        return ""
    cleaned = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+", r"\1***REDACTED***", cleaned)
    cleaned = re.sub(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+\b", "***REDACTED_JWT***", cleaned)
    cleaned = re.sub(r"(?i)((?:raw_secret|new_raw_secret|password|refresh|access|token|signature)\s*[=:]\s*['\"]?)[^'\"\s,;]+", r"\1***REDACTED***", cleaned)
    cleaned = re.sub(r"\b[0-9a-fA-F]{64,128}\b", "***REDACTED_SECRET***", cleaned)
    return cleaned[:max_len]


def redact_sensitive_dict(data: dict) -> dict:
    redacted = {}
    sensitive = {
        "password",
        "access",
        "refresh",
        "raw_secret",
        "new_raw_secret",
        "authorization",
        "x-device-signature",
    }
    for k, v in (data or {}).items():
        if str(k).lower() in sensitive:
            redacted[k] = "***REDACTED***"
        else:
            redacted[k] = v
    return redacted


class CloudAPIClient:
    """
    HTTPS/REST + HMAC-SHA256 client for the SignAssist Stage 2 Django API.
    Handles JWT auto-refresh, clock-skew probing, and fresh nonces cleanly.
    """

    def __init__(
        self,
        base_url: str,
        allow_insecure_localhost: bool = False,
        timeout: float = 45.0,
        session: requests.Session = None,
        token_provider=None,
        device_secret_provider=None,
        clock_offset_callback=None,
        clock_offset_sec: float = 0.0,
    ):
        self.base_url = validate_base_url(
            base_url, allow_insecure_localhost=allow_insecure_localhost
        )
        self.timeout = timeout
        self.session = session or requests.Session()
        self._token_provider = token_provider
        self._device_secret_provider = device_secret_provider
        self._clock_offset_callback = clock_offset_callback
        self.clock_offset_sec = float(clock_offset_sec or 0.0)

    def _safe_json(self, resp):
        ctype = (resp.headers.get("Content-Type") or "").lower()
        try:
            return resp.json()
        except Exception:
            body_preview = (resp.text or "").lstrip()
            if "text/html" in ctype or body_preview.lower().startswith(("<!doctype html", "<html")):
                return {
                    "detail": (
                        f"Server returned HTML instead of JSON (HTTP {resp.status_code}). "
                        "The backend may be starting up or temporarily unavailable."
                    )
                }
            return {"detail": (resp.text or "")[:300]}

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict = None,
        json_body=None,
        data=None,
        files=None,
        auth_required: bool = True,
        hmac_sign: bool = False,
        device_id: str = None,
        hmac_secret_override: str = None,
        idempotency_key: str = None,
        raw_response: bool = False,
    ):
        url = f"{self.base_url}{path}"
        body_bytes = b""
        if json_body is not None:
            body_bytes = json.dumps(json_body, separators=(",", ":")).encode("utf-8")

        max_attempts = 3
        refreshed_once = False

        for attempt in range(max_attempts):
            headers = {}
            if json_body is not None:
                headers["Content-Type"] = "application/json"
            if idempotency_key:
                headers["X-Idempotency-Key"] = str(idempotency_key)

            if auth_required:
                if not self._token_provider:
                    raise AuthenticationError("No JWT token provider configured.", 401)
                access_token = self._token_provider(force_refresh=False)
                if not access_token:
                    raise AuthenticationError("Authentication required.", 401)
                headers["Authorization"] = f"Bearer {access_token}"

            if hmac_sign:
                secret = hmac_secret_override or (
                    self._device_secret_provider() if self._device_secret_provider else None
                )
                if not secret or not device_id:
                    raise AuthenticationError("Device HMAC credentials unavailable.", 401)
                headers.update(
                    DesktopDeviceHMACSigner.build_headers(
                        secret_hex=secret,
                        method=method,
                        path=path,
                        device_id=str(device_id),
                        query_params=params,
                        body_bytes=body_bytes,
                        clock_offset_sec=self.clock_offset_sec,
                    )
                )

            try:
                resp = self.session.request(
                    method=method.upper(),
                    url=url,
                    params=params,
                    data=body_bytes if json_body is not None else data,
                    files=files,
                    headers=headers,
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                msg = f"Network error contacting backend: {exc}"
                if "PermissionError" in str(exc) or "Permission denied" in str(exc):
                    msg += (
                        " (Outbound HTTPS was blocked by OS firewall, antivirus, "
                        "or a sandboxed terminal. Launch SignAssist directly from "
                        "Windows Explorer/Start Menu and allow it through Windows Firewall.)"
                    )
                raise NetworkUnavailableError(msg)

            if 200 <= resp.status_code < 300:
                if raw_response:
                    return resp
                if resp.status_code == 204 or not resp.content:
                    return {}
                return self._safe_json(resp)

            payload = self._safe_json(resp)
            detail_str = str(payload.get("detail", payload))

            # 401 -> refresh JWT once and retry
            if resp.status_code == 401 and auth_required and not refreshed_once and self._token_provider:
                refreshed_once = True
                new_token = self._token_provider(force_refresh=True)
                if new_token:
                    continue
                raise AuthenticationError("Session expired; please re-authenticate.", 401, payload)

            # 408 -> adjust clock offset from Date header or verify probe and retry cleanly
            if resp.status_code == 408 and hmac_sign and attempt < max_attempts - 1:
                self._adjust_clock_from_response(resp)
                continue

            # 409 nonce replay -> regenerate fresh nonce and retry cleanly
            if resp.status_code == 409 and "nonce" in detail_str.lower() and hmac_sign and attempt < max_attempts - 1:
                continue

            if resp.status_code == 401:
                raise AuthenticationError(detail_str, 401, payload)
            if resp.status_code == 403:
                if "revoked" in detail_str.lower():
                    raise DeviceRevokedError(detail_str, 403, payload)
                raise CloudAPIError(detail_str, 403, payload)
            if resp.status_code == 408:
                raise ClockSkewError(detail_str, 408, payload)
            if resp.status_code == 410:
                raise StaleCursorError(detail_str, 410, payload)
            if resp.status_code == 409:
                if isinstance(payload, dict) and payload.get("code") == "CURSOR_STALE":
                    raise StaleCursorError(detail_str, 409, payload)
                if "nonce" in detail_str.lower():
                    raise NonceReplayError(detail_str, 409, payload)
                raise IdempotencyConflictError(detail_str, 409, payload)
            if resp.status_code == 422:
                raise IdempotencyConflictError(detail_str, 422, payload)
            if resp.status_code == 400:
                raise ValidationFailedError(detail_str, 400, payload)
            if resp.status_code in (429, 500, 502, 503, 504):
                raise TransientServerError(detail_str, resp.status_code, payload)
            raise CloudAPIError(detail_str, resp.status_code, payload)

        raise CloudAPIError("Maximum request retries exceeded.")

    def _adjust_clock_from_response(self, resp):
        date_hdr = resp.headers.get("Date")
        if date_hdr:
            try:
                from email.utils import parsedate_to_datetime

                server_dt = parsedate_to_datetime(date_hdr)
                if server_dt.tzinfo is None:
                    server_dt = server_dt.replace(tzinfo=timezone.utc)
                offset = server_dt.timestamp() - datetime.now(timezone.utc).timestamp()
                self.clock_offset_sec = float(offset)
                if self._clock_offset_callback:
                    self._clock_offset_callback(self.clock_offset_sec)
            except Exception:
                pass

    # --- Auth & Accounts ---
    def register_account(
        self,
        username: str,
        email: str,
        password: str,
        confirm_password: str,
        display_name: str = "",
    ) -> dict:
        return self._request(
            "POST",
            "/api/v1/accounts/register/",
            json_body={
                "username": username,
                "email": email,
                "password": password,
                "confirm_password": confirm_password,
                "display_name": display_name,
            },
            auth_required=False,
        )

    def obtain_token(self, email: str, password: str) -> dict:
        return self._request(
            "POST",
            "/api/v1/auth/token/",
            json_body={"email": email, "password": password},
            auth_required=False,
        )

    def refresh_token(self, refresh_token: str) -> dict:
        return self._request(
            "POST",
            "/api/v1/auth/token/refresh/",
            json_body={"refresh": refresh_token},
            auth_required=False,
        )

    def blacklist_token(self, refresh_token: str) -> dict:
        return self._request(
            "POST",
            "/api/v1/auth/token/blacklist/",
            json_body={"refresh": refresh_token},
            auth_required=False,
        )

    def get_me(self) -> dict:
        return self._request("GET", "/api/v1/accounts/me/")

    # --- Devices ---
    def register_device(
        self,
        device_name: str,
        device_type: str = "desktop",
        os_info: str = "",
        idempotency_key: str = None,
    ) -> dict:
        # Omit raw_secret so backend HKDF-derives the canonical device secret
        return self._request(
            "POST",
            "/api/v1/devices/",
            json_body={
                "device_name": device_name,
                "device_type": device_type,
                "os_info": os_info,
            },
            idempotency_key=idempotency_key or str(uuid.uuid4()),
        )

    def verify_device(self, device_id: str) -> dict:
        data = self._request(
            "POST",
            f"/api/v1/devices/{device_id}/verify/",
            json_body={},
            hmac_sign=True,
            device_id=device_id,
        )
        server_time_str = data.get("server_time")
        if server_time_str:
            try:
                server_dt = datetime.fromisoformat(server_time_str.replace("Z", "+00:00"))
                self.clock_offset_sec = server_dt.timestamp() - datetime.now(timezone.utc).timestamp()
                if self._clock_offset_callback:
                    self._clock_offset_callback(self.clock_offset_sec)
            except Exception:
                pass
        return data

    def rotate_device_secret(self, device_id: str, idempotency_key: str = None) -> dict:
        return self._request(
            "POST",
            f"/api/v1/devices/{device_id}/rotate-secret/",
            json_body={},
            hmac_sign=True,
            device_id=device_id,
            idempotency_key=idempotency_key or str(uuid.uuid4()),
        )

    def confirm_device_rotation(
        self, device_id: str, pending_secret: str, idempotency_key: str = None
    ) -> dict:
        return self._request(
            "POST",
            f"/api/v1/devices/{device_id}/confirm-rotation/",
            json_body={},
            hmac_sign=True,
            device_id=device_id,
            hmac_secret_override=pending_secret,
            idempotency_key=idempotency_key or str(uuid.uuid4()),
        )

    # --- Sync Engine ---
    def push_sync(self, device_id: str, batch_id: str, mutations: list) -> dict:
        return self._request(
            "POST",
            "/api/v1/sync/push/",
            json_body={
                "device_id": str(device_id),
                "batch_id": str(batch_id),
                "mutations": mutations,
            },
            hmac_sign=True,
            device_id=str(device_id),
            idempotency_key=str(batch_id),
        )

    def pull_sync(self, device_id: str, cursor: str = "", limit: int = 100) -> dict:
        params = {"device_id": str(device_id), "limit": int(limit)}
        if cursor:
            params["cursor"] = cursor
        return self._request(
            "GET",
            "/api/v1/sync/pull/",
            params=params,
            hmac_sign=True,
            device_id=str(device_id),
        )

    # --- Gestures (Lazy sample pagination) ---
    def list_gestures(self, page: int = 1, page_size: int = 100) -> dict:
        return self._request(
            "GET",
            "/api/v1/gestures/",
            params={"page": int(page), "page_size": int(page_size)},
        )

    def list_gesture_samples(self, gesture_id: int, page: int = 1, page_size: int = 50) -> dict:
        return self._request(
            "GET",
            f"/api/v1/gestures/{gesture_id}/samples/",
            params={"page": int(page), "page_size": int(page_size)},
        )

    # --- Model Artifacts ---
    @staticmethod
    def build_model_upload_idempotency_key(
        device_id: str, weights_bytes: bytes, metadata_dict: dict
    ) -> str:
        canonical_meta = json.dumps(metadata_dict, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(
            f"{device_id}:".encode("utf-8")
            + weights_bytes
            + f":{canonical_meta}".encode("utf-8")
        ).hexdigest()
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"signassist:upload:{digest}"))

    def upload_model_artifact(
        self,
        device_id: str,
        weights_bytes: bytes,
        metadata_dict: dict,
        idempotency_key: str = None,
    ) -> dict:
        files = {
            "weights_file": ("model.npz", weights_bytes, "application/octet-stream"),
        }
        canonical_meta = json.dumps(metadata_dict, sort_keys=True, separators=(",", ":"))
        data = {
            "device_id": str(device_id),
            "metadata_json": canonical_meta,
        }
        det_key = idempotency_key or self.build_model_upload_idempotency_key(
            device_id, weights_bytes, metadata_dict
        )
        return self._request(
            "POST",
            "/api/v1/model-artifacts/upload/",
            data=data,
            files=files,
            idempotency_key=det_key,
        )

    def validate_model_artifact(self, artifact_id: str, idempotency_key: str = None) -> dict:
        det_key = idempotency_key or str(
            uuid.uuid5(uuid.NAMESPACE_URL, f"signassist:validate:{artifact_id}")
        )
        return self._request(
            "POST",
            f"/api/v1/model-artifacts/{artifact_id}/validate/",
            json_body={},
            idempotency_key=det_key,
        )

    def activate_model_artifact(self, artifact_id: str, idempotency_key: str = None) -> dict:
        det_key = idempotency_key or str(
            uuid.uuid5(uuid.NAMESPACE_URL, f"signassist:activate:{artifact_id}")
        )
        return self._request(
            "POST",
            f"/api/v1/model-artifacts/{artifact_id}/activate/",
            json_body={},
            idempotency_key=det_key,
        )

    def get_active_model_artifact(self) -> dict:
        return self._request("GET", "/api/v1/model-artifacts/active/")

    def get_model_artifact_detail(self, artifact_id: str) -> dict:
        return self._request("GET", f"/api/v1/model-artifacts/{artifact_id}/")

    def download_model_artifact(self, artifact_id: str) -> tuple:
        resp = self._request(
            "GET",
            f"/api/v1/model-artifacts/{artifact_id}/download/",
            raw_response=True,
        )
        return resp.content, dict(resp.headers)
