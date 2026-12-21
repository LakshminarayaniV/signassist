import json
import os
import queue
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIGNASSIST_DIR = Path(__file__).resolve().parent.parent
if str(SIGNASSIST_DIR) not in sys.path:
    sys.path.insert(0, str(SIGNASSIST_DIR))

from database import DatabaseManager
from sync.api_client import NetworkUnavailableError
from sync.auth_manager import CloudAuthManager
from sync.engine import SyncEngine
from sync.keystore import KeyStore
from sync.outbox import OutboxRepository
from sync.worker import SyncWorker


class Milestone4SyncEngineAndWorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="sa_m4_sync_")
        self.db = DatabaseManager(db_path=os.path.join(self.tmpdir, "m4.db"))
        self.ks = KeyStore(store_dir=os.path.join(self.tmpdir, "ks"), prefer_os_credman=False)
        self.outbox = OutboxRepository(self.db)
        self.u1, _ = self.db.register_user("alice", "Pass123!")
        self.u2, _ = self.db.register_user("bob", "Pass123!")

        self.device_uuid = "11111111-1111-1111-1111-111111111111"
        with self.db.get_connection() as conn:
            conn.execute(
                "INSERT INTO sync_accounts (local_user_id, remote_user_uuid, remote_email, base_url) VALUES (?, ?, ?, ?)",
                (self.u1, "22222222-2222-2222-2222-222222222222", "alice@example.com", "https://api.example.com"),
            )
            conn.execute(
                "INSERT INTO device_credentials (local_user_id, device_uuid, device_name, key_version) VALUES (?, ?, ?, 1)",
                (self.u1, self.device_uuid, "Alice-PC"),
            )
            conn.execute(
                "INSERT INTO sync_state (local_user_id, device_uuid, pull_cursor) VALUES (?, ?, '')",
                (self.u1, self.device_uuid),
            )
            conn.commit()
        self.ks.set_secret(self.u1, "device_secret", "a" * 64)
        self.ks.set_secret(self.u1, "refresh_token", "ref-1")

    def tearDown(self):
        self.db.shutdown()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_push_before_pull_aliasing_pagination_tombstones_and_atomic_cursor(self):
        gid, _ = self.db.create_gesture(self.u1, "Wave", "single", "Wave hand")
        self.assertTrue(self.db.save_action_mapping(self.u1, gid, "Keyboard", "Copy"))

        events_order = []
        fake_client = mock.MagicMock()

        def fake_push(device_id, batch_id, mutations):
            events_order.append(("push", batch_id, [m["entity_type"] for m in mutations]))
            # Simulate server aliasing 'Wave' UUID to canonical server UUID
            results = []
            for m in mutations:
                if m["entity_type"] == "gesture":
                    results.append({
                        "mutation_id": m["mutation_id"],
                        "status": "ALIASED",
                        "entity_uuid": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                    })
                else:
                    results.append({
                        "mutation_id": m["mutation_id"],
                        "status": "SUCCESS",
                        "entity_uuid": m["entity_uuid"],
                    })
            return {"status": "APPLIED", "results": results}

        pull_pages = [
            {
                "server_timestamp": "2026-12-06T12:00:00Z",
                "next_cursor": "cursor-page-1",
                "has_more": True,
                "gestures": [
                    {
                        "uuid": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
                        "name": "ThumbsUp",
                        "description": "From device B",
                        "updated_at": "2026-12-06T11:59:00Z",
                    }
                ],
                "mappings": [],
                "deleted_gestures": [],
                "deleted_mappings": [],
                "deleted_samples": [],
                "active_model": None,
            },
            {
                "server_timestamp": "2026-12-06T12:00:05Z",
                "next_cursor": "cursor-page-2",
                "has_more": False,
                "gestures": [],
                "mappings": [
                    {
                        "uuid": "cccccccc-cccc-cccc-cccc-cccccccccccc",
                        "gesture_uuid": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
                        "action_type": "mouse_click",
                        "action_param": "Mouse:Left Click",
                        "is_active": True,
                        "updated_at": "2026-12-06T12:00:01Z",
                    },
                    {
                        "uuid": "dddddddd-dddd-dddd-dddd-dddddddddddd",
                        "gesture_uuid": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
                        "action_type": "none",
                        "action_param": "",
                        "is_active": True,
                        "updated_at": "2026-12-06T12:00:02Z",
                    },
                ],
                "deleted_gestures": [],
                "deleted_mappings": [],
                "deleted_samples": [],
                "active_model": None,
            },
        ]

        def fake_pull(device_id, cursor="", limit=100):
            events_order.append(("pull", cursor))
            return pull_pages.pop(0) if not cursor else pull_pages.pop(0)

        fake_client.push_sync.side_effect = fake_push
        fake_client.pull_sync.side_effect = fake_pull

        auth = mock.MagicMock(spec=CloudAuthManager)
        auth.get_linked_account.return_value = {"local_user_id": self.u1, "is_cloud_enabled": 1}
        auth.get_device_credentials.return_value = {"device_uuid": self.device_uuid, "is_revoked": 0}
        auth.get_client.return_value = fake_client

        engine = SyncEngine(self.db, auth)
        summary = engine.sync_once(self.u1)

        self.assertEqual(summary["status"], "SYNCED")
        self.assertEqual(summary["pushed"], 2)
        self.assertEqual(summary["pulled_gestures"], 1)
        self.assertEqual(summary["pulled_mappings"], 1)
        self.assertEqual(summary["skipped_remote_mappings"], 1)  # action_type='none' rejected cleanly

        # Verify Push executed strictly before Pull pages
        self.assertEqual(events_order[0][0], "push")
        self.assertEqual(events_order[1], ("pull", ""))
        self.assertEqual(events_order[2], ("pull", "cursor-page-1"))

        # Verify Aliased UUID adopted locally and cursor committed
        gestures = {g["name"]: g for g in self.db.get_user_gestures(self.u1)}
        self.assertEqual(gestures["Wave"]["uuid"], "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
        self.assertIn("ThumbsUp", gestures)
        mappings = {m["gesture_name"]: m for m in self.db.get_action_mappings(self.u1)}
        self.assertEqual(mappings["ThumbsUp"]["action_name"], "Left Click")

        with self.db.get_connection() as conn:
            cursor_saved = conn.execute(
                "SELECT pull_cursor FROM sync_state WHERE local_user_id=?", (self.u1,)
            ).fetchone()[0]
            self.assertEqual(cursor_saved, "cursor-page-2")

    def test_pull_never_overwrites_unsent_local_changes_and_applies_tombstones(self):
        gid_unsent, _ = self.db.create_gesture(self.u1, "LocalRename", "single")
        with self.db.get_connection() as conn:
            unsent_uuid = conn.execute("SELECT uuid FROM gestures WHERE id=?", (gid_unsent,)).fetchone()[0]

        engine = SyncEngine(self.db, mock.MagicMock())
        # Inject remote update claiming same UUID while local still has PENDING outbox
        engine._apply_pull_page_atomically(
            self.u1,
            {
                "next_cursor": "c-protect",
                "server_timestamp": "2026-12-06T12:10:00Z",
                "gestures": [{"uuid": unsent_uuid, "name": "StaleRemote", "updated_at": "2026-12-06T12:09:00Z"}],
                "mappings": [],
                "deleted_gestures": [unsent_uuid],
            },
        )
        names = [g["name"] for g in self.db.get_user_gestures(self.u1)]
        self.assertIn("LocalRename", names)
        self.assertNotIn("StaleRemote", names)

    def test_failed_page_apply_rolls_back_cursor_atomically(self):
        engine = SyncEngine(self.db, mock.MagicMock())
        with mock.patch("sync.engine.to_desktop", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                engine._apply_pull_page_atomically(
                    self.u1,
                    {
                        "next_cursor": "bad-cursor-must-not-commit",
                        "server_timestamp": "2026-12-06T12:15:00Z",
                        "gestures": [{"uuid": "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee", "name": "TempG", "updated_at": "2026-12-06T12:14:00Z"}],
                        "mappings": [{"uuid": "ffffffff-ffff-ffff-ffff-ffffffffffff", "gesture_uuid": "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee", "action_type": "mouse_click", "action_param": "Mouse:Left Click", "is_active": True}],
                    },
                )
        # Neither gesture nor cursor committed
        self.assertEqual(self.db.get_user_gestures(self.u1), [])
        with self.db.get_connection() as conn:
            self.assertEqual(conn.execute("SELECT pull_cursor FROM sync_state WHERE local_user_id=?", (self.u1,)).fetchone()[0], "")

    def test_worker_runs_in_background_emits_queue_events_and_recovers_offline(self):
        ui_q = queue.Queue()
        fake_engine = mock.MagicMock()
        fake_engine.sync_once.side_effect = [
            NetworkUnavailableError("Offline"),
            {"status": "SYNCED", "pushed": 1, "pulled_gestures": 0, "pulled_mappings": 0, "tombstones_applied": 0, "model_sync": {"activated": False}},
        ]

        worker = SyncWorker(
            fake_engine,
            local_user_id=self.u1,
            session_generation=1,
            ui_queue=ui_q,
            poll_interval_sec=0.05,
            base_backoff_sec=0.05,
            max_backoff_sec=0.1,
        )
        worker.start()
        seen_statuses = []
        import time
        deadline = time.time() + 3.0
        while time.time() < deadline and "SYNCED" not in seen_statuses:
            try:
                ev = ui_q.get(timeout=0.1)
                if ev["type"] == "SYNC_STATUS":
                    seen_statuses.append(ev["status"])
            except queue.Empty:
                pass
        worker.stop(timeout=2.0)

        self.assertIn("OFFLINE", seen_statuses)
        self.assertIn("SYNCED", seen_statuses)


if __name__ == "__main__":
    unittest.main()
