import hashlib
import hmac
import os
import urllib.parse
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import IntegrityError
from django.utils import timezone
from rest_framework import exceptions, permissions, status

from .models import Device, DeviceNonce


class ClockSkewException(exceptions.APIException):
    status_code = status.HTTP_408_REQUEST_TIMEOUT
    default_detail = "Clock skew exceeds maximum allowable window (+/- 300 seconds)."
    default_code = "clock_skew_exceeded"


class NonceReplayException(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "Nonce has already been used within the active window."
    default_code = "nonce_replayed"


class NonceStoreUnavailableException(exceptions.APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "Nonce replay store is currently unavailable."
    default_code = "nonce_store_unavailable"


class DeviceHMACSigner:
    """
    Cryptographic signing engine using RFC 5869 HKDF-SHA256 key derivation
    and HMAC-SHA256 canonical request signing.
    """

    DEFAULT_MASTER_KEY = "signassist-v1-dev-master-key-32bytes-secret-token-12345"
    MASTER_SALT = b"SignAssist-v1-Device-Master-Salt"

    @classmethod
    def get_master_key(cls, master_key_version="v1"):
        is_dev_or_test = bool(
            getattr(settings, "DEBUG", False) or getattr(settings, "TESTING", False)
        )
        master_keys = getattr(settings, "DEVICE_MASTER_KEYS", {}) or {}
        if master_key_version in master_keys:
            key = master_keys[master_key_version]
        else:
            key = getattr(settings, "DEVICE_MASTER_KEY", None)
            if not key:
                key = os.environ.get("DEVICE_MASTER_KEY", "")

        key_str = key.decode("utf-8") if isinstance(key, (bytes, bytearray)) else str(key or "")
        key_clean = key_str.strip()

        if not key_clean or (not is_dev_or_test and (key_clean == cls.DEFAULT_MASTER_KEY or len(key_clean) < 32)):
            if is_dev_or_test and not key_clean:
                return cls.DEFAULT_MASTER_KEY.encode("utf-8")
            raise ImproperlyConfigured(
                "Explicit non-default DEVICE_MASTER_KEY (>=32 chars) is required when DEBUG=False."
            )

        if isinstance(key, (bytes, bytearray)):
            return bytes(key)
        return key_str.encode("utf-8")

    @classmethod
    def derive_device_secret(
        cls, device_id, user_id, key_version=1, master_key_version="v1"
    ) -> str:
        """
        Derive 256-bit symmetric device secret K_device using RFC 5869 HKDF-SHA256:
        1. PRK = HMAC-SHA256(salt, IKM=DEVICE_MASTER_KEY)
        2. K_device = HMAC-SHA256(PRK, info || 0x01)[0:32]
        """
        ikm = cls.get_master_key(master_key_version)
        prk = hmac.new(cls.MASTER_SALT, ikm, hashlib.sha256).digest()
        info = (
            f"signassist:device:{device_id}:user:{user_id}:v:{key_version}".encode(
                "utf-8"
            )
        )
        t1 = hmac.new(prk, info + bytes([0x01]), hashlib.sha256).digest()
        return t1.hex()

    @classmethod
    def build_canonical_query_string(cls, query_params) -> str:
        """
        Sort parameters lexicographically by RFC 3986 percent-encoded key and value.
        No leading '?' mark. Empty string if no parameters.
        """
        if not query_params:
            return ""

        pairs = []
        if hasattr(query_params, "lists"):
            for key, val_list in query_params.lists():
                k_enc = urllib.parse.quote(str(key), safe="")
                for val in val_list:
                    v_enc = urllib.parse.quote(str(val), safe="")
                    pairs.append((k_enc, v_enc))
        elif isinstance(query_params, dict):
            for key, val in query_params.items():
                k_enc = urllib.parse.quote(str(key), safe="")
                if isinstance(val, (list, tuple)):
                    for item in val:
                        v_enc = urllib.parse.quote(str(item), safe="")
                        pairs.append((k_enc, v_enc))
                else:
                    v_enc = urllib.parse.quote(str(val), safe="")
                    pairs.append((k_enc, v_enc))
        else:
            # Raw string query
            qs = str(query_params).lstrip("?")
            if not qs:
                return ""
            for item in qs.split("&"):
                if "=" in item:
                    k, v = item.split("=", 1)
                    k_enc = urllib.parse.quote(
                        urllib.parse.unquote_plus(k), safe=""
                    )
                    v_enc = urllib.parse.quote(
                        urllib.parse.unquote_plus(v), safe=""
                    )
                    pairs.append((k_enc, v_enc))
                elif item:
                    k_enc = urllib.parse.quote(
                        urllib.parse.unquote_plus(item), safe=""
                    )
                    pairs.append((k_enc, ""))

        pairs.sort(key=lambda x: (x[0], x[1]))
        return "&".join(f"{k}={v}" for k, v in pairs)

    @classmethod
    def normalize_path(cls, path: str) -> str:
        """
        RFC 3986 path normalization. Ensure single leading and trailing slash.
        """
        clean_path = "/" + path.strip("/") + "/"
        # Resolve any double slashes
        while "//" in clean_path:
            clean_path = clean_path.replace("//", "/")
        return clean_path

    @classmethod
    def build_canonical_string(
        cls,
        method: str,
        path: str,
        query_params,
        device_id: str,
        timestamp: str,
        nonce: str,
        body_bytes: bytes,
    ) -> str:
        """
        Constructs the deterministic canonical string for HMAC signing:
        HTTP_METHOD + "\n" +
        CANONICAL_PATH + "\n" +
        CANONICAL_QUERY_STRING + "\n" +
        X_DEVICE_ID + "\n" +
        X_DEVICE_TIMESTAMP + "\n" +
        X_DEVICE_NONCE + "\n" +
        REQUEST_BODY_SHA256
        """
        norm_method = method.upper()
        norm_path = cls.normalize_path(path)
        canonical_qs = cls.build_canonical_query_string(query_params)

        if body_bytes is None:
            body_bytes = b""
        elif isinstance(body_bytes, str):
            body_bytes = body_bytes.encode("utf-8")

        body_sha256 = hashlib.sha256(body_bytes).hexdigest()

        return (
            f"{norm_method}\n"
            f"{norm_path}\n"
            f"{canonical_qs}\n"
            f"{str(device_id)}\n"
            f"{str(timestamp)}\n"
            f"{str(nonce)}\n"
            f"{body_sha256}"
        )

    @classmethod
    def compute_signature(cls, secret_hex: str, canonical_string: str) -> str:
        """Compute HMAC-SHA256 hex digest over canonical string."""
        return hmac.new(
            secret_hex.encode("utf-8"),
            canonical_string.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    @classmethod
    def verify_signature(
        cls,
        device: Device,
        request,
        client_signature: str,
        timestamp_str: str,
        nonce: str,
    ) -> bool:
        secret = cls.derive_device_secret(
            device_id=device.id,
            user_id=device.user_id,
            key_version=device.key_version,
            master_key_version=device.master_key_version,
        )
        canonical_str = cls.build_canonical_string(
            method=request.method,
            path=request.path,
            query_params=request.GET,
            device_id=str(device.id),
            timestamp=timestamp_str,
            nonce=nonce,
            body_bytes=request.body,
        )
        expected_sig = cls.compute_signature(secret, canonical_str)
        return hmac.compare_digest(expected_sig, client_signature)

    @classmethod
    def verify_pending_signature(
        cls,
        device: Device,
        request,
        client_signature: str,
        timestamp_str: str,
        nonce: str,
    ) -> bool:
        if not device.pending_key_version or not device.pending_secret_hash:
            return False

        secret = cls.derive_device_secret(
            device_id=device.id,
            user_id=device.user_id,
            key_version=device.pending_key_version,
            master_key_version=device.master_key_version,
        )
        # Verify secret matches staged pending hash
        calculated_hash = hashlib.sha256(secret.encode("utf-8")).hexdigest()
        if calculated_hash != device.pending_secret_hash:
            return False

        canonical_str = cls.build_canonical_string(
            method=request.method,
            path=request.path,
            query_params=request.GET,
            device_id=str(device.id),
            timestamp=timestamp_str,
            nonce=nonce,
            body_bytes=request.body,
        )
        expected_sig = cls.compute_signature(secret, canonical_str)
        return hmac.compare_digest(expected_sig, client_signature)


class NonceStore:
    """
    Shared atomic nonce repository.
    Enforces replay protection and fail-closed security.
    """

    @classmethod
    def claim_nonce(cls, device_id, nonce: str, ttl_seconds: int = 600) -> bool:
        try:
            now = timezone.now()
            expires_at = now + timedelta(seconds=ttl_seconds)

            # Opportunistically purge expired nonces for this device to prevent unbounded table growth
            DeviceNonce.objects.filter(
                device_id=device_id, expires_at__lt=now
            ).delete()

            # Atomic insert
            DeviceNonce.objects.create(
                device_id=device_id,
                nonce=nonce,
                expires_at=expires_at,
            )
            return True
        except IntegrityError:
            # Duplicate (device_id, nonce) within active window -> Replay detected!
            return False
        except Exception as exc:
            # Fail-closed invariant: Reject request if nonce store is degraded
            raise NonceStoreUnavailableException(f"Nonce store failure: {exc}")


class HasValidDeviceSignature(permissions.BasePermission):
    """
    Mandatory DRF permission class enforcing cryptographic device authentication (F-01).
    Executes after JWTAuthentication.
    Enforces strict 7-step pipeline where nonces are claimed ONLY AFTER valid signature (F-04).
    """

    message = "Valid cryptographic device signature required."

    def has_permission(self, request, view):
        # Step 1: User Identity Authentication (via JWT)
        if not request.user or not request.user.is_authenticated:
            return False

        # Step 2: Mandatory Header Presence & Clock Skew Gate
        device_id = request.headers.get("X-Device-Id")
        timestamp_str = request.headers.get("X-Device-Timestamp")
        nonce = request.headers.get("X-Device-Nonce")
        signature = request.headers.get("X-Device-Signature")

        if not all([device_id, timestamp_str, nonce, signature]):
            raise exceptions.AuthenticationFailed(
                "Missing required cryptographic device headers."
            )

        try:
            client_timestamp = int(timestamp_str)
        except (ValueError, TypeError):
            raise exceptions.ParseError("Invalid X-Device-Timestamp format.")

        server_timestamp = int(timezone.now().timestamp())
        if abs(server_timestamp - client_timestamp) > 300:
            raise ClockSkewException(
                "Clock skew exceeds maximum allowable window (+/- 300 seconds)."
            )

        # Step 3: Device Ownership & Active Status Check
        try:
            device = Device.objects.get(id=device_id)
        except (Device.DoesNotExist, ValueError):
            raise exceptions.PermissionDenied("Device not registered.")

        if device.user_id != request.user.id:
            raise exceptions.PermissionDenied(
                "Device does not belong to the authenticated user."
            )

        if not device.is_active:
            raise exceptions.PermissionDenied("Device has been revoked.")

        # Step 4 & 5: Canonical Construction & Cryptographic Verification
        # Nonce is NOT consumed if signature verification fails (prevents DoS)
        is_valid = DeviceHMACSigner.verify_signature(
            device=device,
            request=request,
            client_signature=signature,
            timestamp_str=timestamp_str,
            nonce=nonce,
        )

        if not is_valid:
            # Check pending key if device is undergoing two-phase rotation
            if device.pending_secret_hash and DeviceHMACSigner.verify_pending_signature(
                device=device,
                request=request,
                client_signature=signature,
                timestamp_str=timestamp_str,
                nonce=nonce,
            ):
                is_valid = True
            else:
                raise exceptions.AuthenticationFailed(
                    "Invalid device HMAC-SHA256 signature."
                )

        # Step 6: Atomic Nonce Claim (Replay Gate) - ONLY REACHED IF SIGNATURE IS VALID
        claimed = NonceStore.claim_nonce(
            device_id=device.id,
            nonce=nonce,
            ttl_seconds=600,
        )
        if not claimed:
            raise NonceReplayException(
                "Nonce has already been used within the active window."
            )

        # Step 7: Attach Authenticated Device & Return Allowed
        request.device = device
        return True
