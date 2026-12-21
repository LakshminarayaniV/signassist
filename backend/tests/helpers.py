import json
import secrets
from django.utils import timezone

from devices.authentication import DeviceHMACSigner


def generate_device_hmac_headers(
    device,
    method: str,
    path: str,
    body=None,
    query_params=None,
    key_override=None,
    timestamp_override=None,
    nonce_override=None,
    format_for_test_client=True,
):
    """
    Test helper for generating valid HMAC-SHA256 device headers.
    Produces RFC 5869 HKDF-derived keys and canonical request signatures.
    """
    if timestamp_override is not None:
        timestamp = str(timestamp_override)
    else:
        timestamp = str(int(timezone.now().timestamp()))

    if nonce_override is not None:
        nonce = str(nonce_override)
    else:
        nonce = secrets.token_hex(16)

    # Derive secret or use override
    if key_override is not None:
        secret = key_override
    else:
        secret = DeviceHMACSigner.derive_device_secret(
            device_id=device.id,
            user_id=device.user_id,
            key_version=device.key_version,
            master_key_version=device.master_key_version,
        )

    # Serialize body to bytes if dict
    if isinstance(body, dict):
        body_bytes = json.dumps(body, separators=(",", ":")).encode("utf-8")
    elif isinstance(body, str):
        body_bytes = body.encode("utf-8")
    elif isinstance(body, bytes):
        body_bytes = body
    else:
        body_bytes = b""

    canonical_string = DeviceHMACSigner.build_canonical_string(
        method=method,
        path=path,
        query_params=query_params,
        device_id=str(device.id),
        timestamp=timestamp,
        nonce=nonce,
        body_bytes=body_bytes,
    )

    signature = DeviceHMACSigner.compute_signature(secret, canonical_string)

    if format_for_test_client:
        # Django test client uses HTTP_ prefix for headers
        return {
            "HTTP_X_DEVICE_ID": str(device.id),
            "HTTP_X_DEVICE_TIMESTAMP": timestamp,
            "HTTP_X_DEVICE_NONCE": nonce,
            "HTTP_X_DEVICE_SIGNATURE": signature,
        }
    else:
        return {
            "X-Device-Id": str(device.id),
            "X-Device-Timestamp": timestamp,
            "X-Device-Nonce": nonce,
            "X-Device-Signature": signature,
        }
