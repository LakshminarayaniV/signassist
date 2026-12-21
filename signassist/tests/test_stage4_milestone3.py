import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIGNASSIST_DIR = Path(__file__).resolve().parent.parent
import sys

if str(SIGNASSIST_DIR) not in sys.path:
    sys.path.insert(0, str(SIGNASSIST_DIR))

from database import DatabaseManager
from sync.api_client import CloudAPIClient, StaleCursorError
from sync.auth_manager import CloudAuthManager
from sync.engine import SyncEngine
from sync.keystore import KeyStore
from sync.sample_sync import COORDINATE_SPACE_PIXEL_V2


class Milestone43ClientAndResyncTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="sa_m43_desk_")
        self.db = DatabaseManager(db_path=os.path.join(self.tmpdir, "m43.db"))
        self.ks = KeyStore(store_dir=os.path.join(self.tmpdir, "ks"), prefer_os_credman=False)
        self.uid, _ = self.db.register_user("m43_user", "Pass123!")
        with self.db.get_connection() as conn:
            conn.execute(
                "INSERT INTO sync_accounts (local_user_id, remote_user_uuid, remote_email, base_url) VALUES (?, ?, ?, ?)",
                (self.uid, "22222222-2222-2222-2222-222222222222", "m43@example.com", "https://api.example.com"),
            )
            conn.execute(
                "INSERT INTO device_credentials (local_user_id, device_uuid, device_name, key_version) VALUES (?, ?, ?, 1)",
                (self.uid, "11111111-1111-1111-1111-111111111111", "M43-PC"),
            )
            conn.execute(
                "INSERT INTO sync_state (local_user_id, device_uuid, pull_cursor) VALUES (?, ?, 'old-cursor')",
                (self.uid, "11111111-1111-1111-1111-111111111111"),
            )
            conn.commit()
        self.ks.set_secret(self.uid, "device_secret", "b" * 64)
        self.ks.set_secret(self.uid, "refresh_token", "ref-tok")

    def tearDown(self):
        self.db.shutdown()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_deterministic_model_idempotency_keys_and_410_parsing(self):
        session = mock.MagicMock()
        captured_headers = []

        def fake_request(method, url, params=None, data=None, files=None, headers=None, timeout=15.0):
            captured_headers.append(dict(headers or {}))
            resp = mock.MagicMock()
            resp.status_code = 202
            resp.content = b'{"id": "art-1"}'
            resp.json.return_value = {"id": "art-1"}
            return resp

        session.request.side_effect = fake_request
        client = CloudAPIClient(
            base_url="https://api.example.com",
            session=session,
            token_provider=lambda force_refresh=False: "tok",
            device_secret_provider=lambda: "b" * 64,
        )
        client.upload_model_artifact("dev-1", b"npz-data", {"k": 5})
        client.upload_model_artifact("dev-1", b"npz-data", {"k": 5})
        self.assertEqual(
            captured_headers[0]["X-Idempotency-Key"],
            captured_headers[1]["X-Idempotency-Key"],
        )

        client.activate_model_artifact("art-uuid-1")
        client.activate_model_artifact("art-uuid-1")
        self.assertEqual(
            captured_headers[2]["X-Idempotency-Key"],
            captured_headers[3]["X-Idempotency-Key"],
        )

        # 410 response raises StaleCursorError
        resp_410 = mock.MagicMock()
        resp_410.status_code = 410
        resp_410.content = b'{"code":"CURSOR_STALE","detail":"Cursor expired"}'
        resp_410.json.return_value = {"code": "CURSOR_STALE", "detail": "Cursor expired"}
        session.request.side_effect = lambda *a, **kw: resp_410
        with self.assertRaises(StaleCursorError):
            client.pull_sync("dev-1", cursor="stale")

    def test_engine_recovers_from_stale_cursor_without_losing_pending_or_historical(self):
        # Pre-seed CLEAN gesture A (deleted remotely on server) and KEEP gesture + historical sample
        g_keep, _ = self.db.create_gesture(self.uid, "KEEP", "single", "")
        g_gone, _ = self.db.create_gesture(self.uid, "GONE", "single", "")
        keep_uuid = [g["uuid"] for g in self.db.get_user_gestures(self.uid) if g["id"] == g_keep][0]
        gone_uuid = [g["uuid"] for g in self.db.get_user_gestures(self.uid) if g["id"] == g_gone][0]
        with self.db.get_connection() as conn:
            conn.execute("UPDATE gestures SET sync_status = 'CLEAN' WHERE user_id = ?", (self.uid,))
            conn.execute("DELETE FROM sync_outbox WHERE local_user_id = ?", (self.uid,))
            conn.commit()

        # Local unsent gesture whose push has not completed stays PENDING
        self.db.create_gesture(self.uid, "UNSENT", "single", "")
        hand = [[220 + i, 220, -0.01] for i in range(21)]
        self.db.add_gesture_sample(g_keep, [hand], user_id=self.uid)  # historical local-only

        fake_client = mock.MagicMock()

        def fake_pull(device_id, cursor="", limit=100):
            if cursor == "old-cursor":
                raise StaleCursorError("Cursor stale", 410)
            return {
                "server_timestamp": "2026-12-15T10:00:00Z",
                "next_cursor": "fresh-cursor",
                "has_more": False,
                "gestures": [
                    {"uuid": keep_uuid, "name": "KEEP", "description": "", "updated_at": "2026-12-15T09:00:00Z"}
                ],
                "mappings": [],
                "deleted_gestures": [],
                "deleted_mappings": [],
                "deleted_samples": [],
                "active_model": None,
            }

        fake_client.pull_sync.side_effect = fake_pull
        auth = CloudAuthManager(self.db, keystore=self.ks)
        engine = SyncEngine(self.db, auth, enable_sample_sync=True)
        # Skip push step so UNSENT genuinely stays PENDING in outbox during pull resync check
        with mock.patch.object(auth, "get_client", return_value=fake_client), \
             mock.patch.object(engine, "_push_outbox", return_value=0):
            summary = engine.sync_once(self.uid)

        self.assertTrue(summary["full_resync"])
        names = {g["name"] for g in self.db.get_user_gestures(self.uid)}
        self.assertEqual(names, {"KEEP", "UNSENT"})
        self.assertNotIn("GONE", names)
        self.assertEqual(len(self.db.get_gesture_samples(g_keep, user_id=self.uid)), 1)


if __name__ == "__main__":
    unittest.main()
