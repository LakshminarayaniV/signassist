import hashlib
import hmac
import time
import urllib.parse
import uuid


class DesktopDeviceHMACSigner:
    """
    Client-side canonical HMAC-SHA256 signer matching
    backend/devices/authentication.py DeviceHMACSigner byte-for-byte.
    """

    @staticmethod
    def normalize_path(path: str) -> str:
        clean_path = "/" + path.strip("/") + "/"
        while "//" in clean_path:
            clean_path = clean_path.replace("//", "/")
        return clean_path

    @staticmethod
    def build_canonical_query_string(query_params) -> str:
        if not query_params:
            return ""

        pairs = []
        if isinstance(query_params, dict):
            for key, val in query_params.items():
                if val is None:
                    continue
                k_enc = urllib.parse.quote(str(key), safe="")
                if isinstance(val, (list, tuple)):
                    for item in val:
                        v_enc = urllib.parse.quote(str(item), safe="")
                        pairs.append((k_enc, v_enc))
                else:
                    v_enc = urllib.parse.quote(str(val), safe="")
                    pairs.append((k_enc, v_enc))
        else:
            qs = str(query_params).lstrip("?")
            if not qs:
                return ""
            for item in qs.split("&"):
                if "=" in item:
                    k, v = item.split("=", 1)
                    k_enc = urllib.parse.quote(urllib.parse.unquote_plus(k), safe="")
                    v_enc = urllib.parse.quote(urllib.parse.unquote_plus(v), safe="")
                    pairs.append((k_enc, v_enc))
                elif item:
                    k_enc = urllib.parse.quote(urllib.parse.unquote_plus(item), safe="")
                    pairs.append((k_enc, ""))

        pairs.sort(key=lambda x: (x[0], x[1]))
        return "&".join(f"{k}={v}" for k, v in pairs)

    @classmethod
    def build_canonical_string(
        cls,
        method: str,
        path: str,
        query_params,
        device_id: str,
        timestamp: str,
        nonce: str,
        body_bytes: bytes = b"",
    ) -> str:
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

    @staticmethod
    def compute_signature(secret_hex: str, canonical_string: str) -> str:
        return hmac.new(
            secret_hex.encode("utf-8"),
            canonical_string.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    @classmethod
    def build_headers(
        cls,
        secret_hex: str,
        method: str,
        path: str,
        device_id: str,
        query_params=None,
        body_bytes: bytes = b"",
        clock_offset_sec: float = 0.0,
        nonce: str = None,
        timestamp: int = None,
    ) -> dict:
        ts = str(int(timestamp if timestamp is not None else (time.time() + clock_offset_sec)))
        nonce_val = nonce or uuid.uuid4().hex
        canonical = cls.build_canonical_string(
            method=method,
            path=path,
            query_params=query_params,
            device_id=str(device_id),
            timestamp=ts,
            nonce=nonce_val,
            body_bytes=body_bytes,
        )
        sig = cls.compute_signature(secret_hex, canonical)
        return {
            "X-Device-Id": str(device_id),
            "X-Device-Timestamp": ts,
            "X-Device-Nonce": nonce_val,
            "X-Device-Signature": sig,
        }
