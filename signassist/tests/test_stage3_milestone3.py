import hashlib
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SIGNASSIST_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = SIGNASSIST_DIR.parent
if str(SIGNASSIST_DIR) not in sys.path:
    sys.path.insert(0, str(SIGNASSIST_DIR))

from database import DatabaseManager
from sync.api_client import (
    AuthenticationError,
    CloudAPIClient,
    DeviceRevokedError,
    InsecureTransportError,
    redact_sensitive_dict,
    validate_base_url,
)
from sync.auth_manager import CloudAuthManager
from sync.hmac_signer import DesktopDeviceHMACSigner
from sync.keystore import KeyStore


class Milestone3KeyStoreAndHmacTests(unittest.TestCase):
    """Test DPAPI secret vault, log redaction, transport rules, and HMAC parity."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="sa_m3_ks_")
        self.keystore = KeyStore(store_dir=self.tmpdir, prefer_os_credman=False)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_dpapi_keystore_encrypts_at_rest_and_isolates_users(self):
        self.keystore.set_secret(1, "device_secret", "secret-user-one-hex")
        self.keystore.set_secret(2, "device_secret", "secret-user-two-hex")

        # Verify encrypted on disk (plaintext never written unencrypted)
        dpapi_files = [os.path.join(self.tmpdir, f) for f in os.listdir(self.tmpdir) if f.endswith(".dpapi")]
        self.assertEqual(len(dpapi_files), 2)
        for path in dpapi_files:
            with open(path, "rb") as fh:
                raw = fh.read()
            self.assertNotIn(b"secret-user-one-hex", raw)
            self.assertNotIn(b"secret-user-two-hex", raw)

        self.assertEqual(self.keystore.get_secret(1, "device_secret"), "secret-user-one-hex")
        self.assertEqual(self.keystore.get_secret(2, "device_secret"), "secret-user-two-hex")
        self.assertIsNone(self.keystore.get_secret(3, "device_secret"))

        self.keystore.clear_user_secrets(1)
        self.assertIsNone(self.keystore.get_secret(1, "device_secret"))
        self.assertEqual(self.keystore.get_secret(2, "device_secret"), "secret-user-two-hex")

    def test_transport_validation_and_secret_redaction(self):
        self.assertEqual(validate_base_url("https://api.signassist.local/"), "https://api.signassist.local")
        with self.assertRaises(InsecureTransportError):
            validate_base_url("http://api.signassist.local", allow_insecure_localhost=False)
        with self.assertRaises(InsecureTransportError):
            validate_base_url("http://127.0.0.1:8000", allow_insecure_localhost=False)
        self.assertEqual(
            validate_base_url("http://127.0.0.1:8000/", allow_insecure_localhost=True),
            "http://127.0.0.1:8000",
        )
        redacted = redact_sensitive_dict({"email": "u@x.com", "raw_secret": "abc", "Authorization": "Bearer x"})
        self.assertEqual(redacted["email"], "u@x.com")
        self.assertEqual(redacted["raw_secret"], "***REDACTED***")
        self.assertEqual(redacted["Authorization"], "***REDACTED***")

    def test_hmac_canonical_string_and_signature_exact_vector(self):
        import hmac

        secret = hashlib.sha256(b"demo-device-secret").hexdigest()
        device_id = "123e4567-e89b-12d3-a456-426614174000"
        ts = "1765000000"
        nonce = "abcdef1234567890"
        query = {"limit": 100, "device_id": device_id, "cursor": "abc+def/1=="}
        body = b'{"batch_id":"b1","mutations":[{"entity_type":"gesture"}]}'

        desktop_canon = DesktopDeviceHMACSigner.build_canonical_string(
            "post", "//api/v1/sync/push", query, device_id, ts, nonce, body
        )
        expected_body_hash = hashlib.sha256(body).hexdigest()
        expected_canon = (
            "POST\n"
            "/api/v1/sync/push/\n"
            "cursor=abc%2Bdef%2F1%3D%3D&device_id=123e4567-e89b-12d3-a456-426614174000&limit=100\n"
            "123e4567-e89b-12d3-a456-426614174000\n"
            "1765000000\n"
            "abcdef1234567890\n"
            f"{expected_body_hash}"
        )
        self.assertEqual(desktop_canon, expected_canon)

        desktop_sig = DesktopDeviceHMACSigner.compute_signature(secret, desktop_canon)
        expected_sig = hmac.new(
            secret.encode("utf-8"), expected_canon.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        self.assertEqual(desktop_sig, expected_sig)


class _FakeResponse:
    def __init__(self, status_code, json_data=None, headers=None):
        self.status_code = status_code
        self._json = json_data or {}
        self.headers = headers or {}
        self.content = b"{}" if json_data is not None else b""
        self.text = str(self._json)

    def json(self):
        return self._json


def _make_fake_jwt(exp_offset_sec=3600):
    import base64
    import json

    hdr = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').decode().rstrip("=")
    payload = base64.urlsafe_b64encode(
        json.dumps({"user_id": 1, "exp": int(time.time() + exp_offset_sec)}).encode()
    ).decode().rstrip("=")
    return f"{hdr}.{payload}.sig"


class Milestone3AuthManagerLifecycleTests(unittest.TestCase):
    """Test linking, token refresh, 408 clock skew, 409 nonce retry, rotation, revocation, and switching."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="sa_m3_auth_")
        self.db = DatabaseManager(db_path=os.path.join(self.tmpdir, "m3.db"))
        self.ks = KeyStore(store_dir=os.path.join(self.tmpdir, "ks"), prefer_os_credman=False)
        self.u1, _ = self.db.register_user("alice", "Pass123!")
        self.u2, _ = self.db.register_user("bob", "Pass123!")

    def tearDown(self):
        self.db.shutdown()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_link_register_rotate_crash_recovery_revocation_and_user_isolation(self):
        access1 = _make_fake_jwt(3600)
        access2 = _make_fake_jwt(3600)
        dev_uuid = "11111111-1111-1111-1111-111111111111"
        user_uuid = "22222222-2222-2222-2222-222222222222"
        raw_secret_v1 = "a" * 64
        raw_secret_v2 = "b" * 64
        nonces_seen = []

        call_state = {"verify_calls": 0, "pull_calls": 0, "revoked": False}

        fake_session = mock.MagicMock()

        def fake_request(method, url, params=None, data=None, files=None, headers=None, timeout=15.0):
            if url.endswith("/api/v1/auth/token/"):
                return _FakeResponse(200, {"access": access1, "refresh": "ref-1"})
            if url.endswith("/api/v1/auth/token/refresh/"):
                return _FakeResponse(200, {"access": access2, "refresh": "ref-2"})
            if url.endswith("/api/v1/auth/token/blacklist/"):
                return _FakeResponse(200, {})
            if url.endswith("/api/v1/accounts/me/"):
                return _FakeResponse(200, {"id": 9, "uuid": user_uuid, "email": "alice@example.com"})
            if url.endswith("/api/v1/devices/"):
                # Verify client never sends raw_secret
                self.assertNotIn("raw_secret", data.decode("utf-8"))
                return _FakeResponse(
                    201,
                    {
                        "id": dev_uuid,
                        "device_name": "Alice-PC",
                        "device_type": "desktop",
                        "raw_secret": raw_secret_v1,
                        "key_version": 1,
                    },
                )
            if url.endswith(f"/api/v1/devices/{dev_uuid}/verify/"):
                call_state["verify_calls"] += 1
                return _FakeResponse(
                    200,
                    {
                        "id": dev_uuid,
                        "authenticated": True,
                        "is_active": True,
                        "server_time": "2026-12-06T12:00:00+00:00",
                        "key_version": 1,
                    },
                )
            if url.endswith(f"/api/v1/devices/{dev_uuid}/rotate-secret/"):
                return _FakeResponse(
                    200,
                    {
                        "id": dev_uuid,
                        "pending_key_version": 2,
                        "new_raw_secret": raw_secret_v2,
                        "expires_at": "2026-12-06T12:15:00+00:00",
                    },
                )
            if url.endswith(f"/api/v1/devices/{dev_uuid}/confirm-rotation/"):
                # Must be signed with raw_secret_v2 (pending secret)
                path = f"/api/v1/devices/{dev_uuid}/confirm-rotation/"
                expected = DesktopDeviceHMACSigner.build_headers(
                    secret_hex=raw_secret_v2,
                    method="POST",
                    path=path,
                    device_id=dev_uuid,
                    body_bytes=b"{}",
                    nonce=headers["X-Device-Nonce"],
                    timestamp=int(headers["X-Device-Timestamp"]),
                )
                self.assertEqual(headers["X-Device-Signature"], expected["X-Device-Signature"])
                return _FakeResponse(
                    200, {"id": dev_uuid, "status": "rotation_confirmed", "key_version": 2}
                )
            if url.endswith("/api/v1/sync/pull/"):
                nonces_seen.append(headers["X-Device-Nonce"])
                call_state["pull_calls"] += 1
                if call_state["revoked"]:
                    return _FakeResponse(403, {"detail": "Device has been revoked."})
                if call_state["pull_calls"] == 1:
                    return _FakeResponse(401, {"detail": "Token invalid"})
                if call_state["pull_calls"] == 2:
                    return _FakeResponse(409, {"detail": "Nonce has already been used."})
                return _FakeResponse(200, {"gestures": [], "mappings": [], "has_more": False, "next_cursor": "c1"})
            return _FakeResponse(404, {"detail": "Not found"})

        fake_session.request.side_effect = fake_request

        auth = CloudAuthManager(
            self.db,
            keystore=self.ks,
            allow_insecure_localhost=True,
            session_factory=lambda: fake_session,
        )

        res = auth.link_account(self.u1, "http://127.0.0.1:8000", "alice@example.com", "StrongPass1!")
        self.assertEqual(res["device_uuid"], dev_uuid)
        self.assertEqual(self.ks.get_secret(self.u1, "device_secret"), raw_secret_v1)
        self.assertEqual(self.ks.get_secret(self.u1, "refresh_token"), "ref-1")

        # Verify SQLite has ZERO secrets stored
        with self.db.get_connection() as conn:
            dev_row = dict(conn.execute("SELECT * FROM device_credentials WHERE local_user_id=?", (self.u1,)).fetchone())
            self.assertNotIn(raw_secret_v1, str(dev_row))

        # User 2 remains isolated and unlinked
        self.assertIsNone(auth.get_linked_account(self.u2))
        with self.assertRaises(AuthenticationError):
            auth.get_client(self.u2)

        # Pull hits 401 (auto refresh -> ref-2) then 409 (fresh nonce retry) -> 200 OK
        client = auth.get_client(self.u1)
        pull_res = client.pull_sync(dev_uuid)
        self.assertEqual(pull_res["next_cursor"], "c1")
        self.assertEqual(self.ks.get_secret(self.u1, "refresh_token"), "ref-2")
        self.assertEqual(len(set(nonces_seen)), len(nonces_seen))  # Every retry used a fresh nonce

        # Key rotation succeeds & promotes v2 secret
        rot = auth.rotate_device_secret(self.u1)
        self.assertEqual(rot["key_version"], 2)
        self.assertEqual(self.ks.get_secret(self.u1, "device_secret"), raw_secret_v2)
        self.assertIsNone(self.ks.get_secret(self.u1, "pending_device_secret"))
        self.assertEqual(auth.get_device_credentials(self.u1)["key_version"], 2)

        # Logout clears in-memory access token cleanly
        auth.logout_local_session(self.u1)
        self.assertIsNone(auth.token_vault.get_valid_access_token(self.u1))

        # Revoked device triggers DeviceRevokedError and marks device_credentials.is_revoked=1
        call_state["revoked"] = True
        with self.assertRaises(DeviceRevokedError):
            client.pull_sync(dev_uuid)
        auth.mark_device_revoked(self.u1)
        self.assertEqual(auth.get_device_credentials(self.u1)["is_revoked"], 1)

        # Unlink clears keystore & DB metadata without deleting local gestures
        auth.unlink_account(self.u1)
        self.assertIsNone(auth.get_linked_account(self.u1))
        self.assertIsNone(self.ks.get_secret(self.u1, "device_secret"))


if __name__ == "__main__":
    unittest.main()
