import json
import os
import sqlite3
import sys
import tempfile
import unittest
import uuid
from unittest.mock import MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from database import DatabaseManager
from sync.api_client import NetworkUnavailableError
from sync.engine import SyncEngine
from sync.migrations import apply_stage3_migrations
from sync.outbox import OutboxRepository


class TestOutboxV3SettingsAndActivity(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_v3.db")
        self.db = DatabaseManager(db_path=self.db_path)
        self.u1, _ = self.db.register_user("user1", "Pass123!")
        self.u2, _ = self.db.register_user("user2", "Pass123!")
        with self.db.get_connection() as conn:
            conn.execute(
                "INSERT INTO sync_accounts (local_user_id, remote_user_uuid, remote_email, base_url, is_cloud_enabled) VALUES (?, ?, ?, ?, 1)",
                (self.u1, str(uuid.uuid4()), "u1@example.com", "https://signassist.onrender.com"),
            )
            conn.execute(
                "INSERT INTO device_credentials (local_user_id, device_uuid, device_name) VALUES (?, ?, ?)",
                (self.u1, str(uuid.uuid4()), "PC-1"),
            )
            conn.execute(
                "INSERT INTO sync_state (local_user_id, device_uuid, sync_status) VALUES (?, ?, 'IDLE')",
                (self.u1, "dev-1"),
            )
            conn.commit()
        self.outbox = OutboxRepository(self.db)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_1_user_settings_push_success_and_retry(self):
        self.db.save_user_settings(self.u1, {"prediction_threshold": 0.85, "theme": "dark"}, enqueue_sync=True)

        batch_id, rows = self.outbox.claim_pending_batch(self.u1, limit=10, allow_samples=False)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["entity_type"], "user_settings")
        payload = json.loads(rows[0]["payload_json"])
        self.assertEqual(payload["recognition_settings"]["prediction_threshold"], 0.85)

        # Simulate network failure -> remains PENDING (with retry_count incremented)
        self.outbox.mark_failed(self.u1, [rows[0]["id"]], "network down", terminal=False)
        self.assertEqual(self.outbox.count_pending(self.u1), 1)

        # Re-claim and mark SENT after confirmed success
        batch_id2, rows2 = self.outbox.claim_pending_batch(self.u1, limit=10, allow_samples=False)
        self.assertEqual(batch_id2, batch_id)
        self.outbox.mark_sent(self.u1, batch_id2, rows2)
        self.assertEqual(self.outbox.count_pending(self.u1), 0)

    def test_2_activity_event_push_and_retry(self):
        self.db.log_event(self.u1, "INFO", "Model trained successfully")
        batch_id, rows = self.outbox.claim_pending_batch(self.u1, limit=10, allow_samples=False)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["entity_type"], "activity_event")
        ev_uuid = rows[0]["entity_uuid"]
        self.assertTrue(ev_uuid)
        payload = json.loads(rows[0]["payload_json"])
        self.assertEqual(payload["activity_type"], "desktop_info")
        self.assertEqual(payload["detail"], "Model trained successfully")

        # Network failure retains PENDING
        self.outbox.mark_failed(self.u1, [rows[0]["id"]], "timeout", terminal=False)
        self.assertEqual(self.outbox.count_pending(self.u1), 1)

        # Retry succeeds
        batch_id2, rows2 = self.outbox.claim_pending_batch(self.u1, limit=10, allow_samples=False)
        self.outbox.mark_sent(self.u1, batch_id2, rows2)
        self.assertEqual(self.outbox.count_pending(self.u1), 0)

    def test_3_cloud_to_desktop_pull_applies_settings_and_activity_without_loop(self):
        auth = MagicMock()
        engine = SyncEngine(self.db, auth_manager=auth, model_sync_service=MagicMock())
        s_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"signassist-settings-{self.u1}"))

        page = {
            "user_settings": {
                "uuid": s_uuid,
                "recognition_settings": {"prediction_threshold": "0.9"},
                "preferences": {"notifications_enabled": "False"},
                "theme": "dark",
            },
            "activity_events": [
                {
                    "uuid": str(uuid.uuid4()),
                    "activity_type": "gesture_registered",
                    "title": "INFO",
                    "detail": "Remote gesture Wave created",
                    "occurred_at": "2026-12-30T10:00:00+00:00",
                }
            ],
        }
        engine._apply_pull_page_atomically(self.u1, page)

        # Verify settings applied, activity logged, and NO new outbox entries created
        settings = self.db.get_user_settings(self.u1)
        self.assertAlmostEqual(settings.get("prediction_threshold"), 0.9)
        self.assertEqual(settings.get("theme"), "dark")
        logs = self.db.get_logs(self.u1)
        self.assertTrue(any(l["message"] == "Remote gesture Wave created" for l in logs))
        self.assertEqual(self.outbox.count_pending(self.u1), 0)

        # Unsent local settings must NOT be overwritten by remote settings
        self.db.save_user_settings(self.u1, {"prediction_threshold": 0.65}, enqueue_sync=True)
        engine._apply_pull_page_atomically(
            self.u1,
            {
                "user_settings": {
                    "uuid": s_uuid,
                    "recognition_settings": {"prediction_threshold": 0.99},
                }
            },
        )
        self.assertAlmostEqual(self.db.get_user_settings(self.u1).get("prediction_threshold"), 0.65)

    def test_4_v2_to_v3_migration_preserves_outbox_rows(self):
        v2_path = os.path.join(self.tmpdir.name, "v2_legacy.db")
        conn = sqlite3.connect(v2_path)
        conn.executescript(
            """
            CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE, password_hash TEXT);
            CREATE TABLE gestures (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, name TEXT, hand_type TEXT, description TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE gesture_samples (id INTEGER PRIMARY KEY AUTOINCREMENT, gesture_id INTEGER, landmarks_json TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE gesture_mappings (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, gesture_id INTEGER, action_category TEXT, action_value TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE sync_schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
            INSERT INTO users (id, username, password_hash) VALUES (1, 'legacy', 'hash');
            INSERT INTO sync_schema_migrations (version, name) VALUES (2, 'stage3_milestone2_sync_foundation');
            CREATE TABLE sync_outbox (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                local_user_id INTEGER NOT NULL,
                entity_type TEXT NOT NULL CHECK(entity_type IN ('gesture','gesture_mapping','gesture_sample')),
                local_row_id INTEGER,
                entity_uuid TEXT NOT NULL,
                operation TEXT NOT NULL CHECK(operation IN ('UPSERT','DELETE')),
                payload_json TEXT NOT NULL,
                batch_id TEXT,
                status TEXT NOT NULL DEFAULT 'PENDING' CHECK(status IN ('PENDING','IN_FLIGHT','SENT','FAILED')),
                retry_count INTEGER NOT NULL DEFAULT 0,
                last_error TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT '2026-12-01 00:00:00',
                updated_at TIMESTAMP DEFAULT '2026-12-01 00:00:00',
                FOREIGN KEY (local_user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            INSERT INTO sync_outbox (id, local_user_id, entity_type, entity_uuid, operation, payload_json, batch_id, status, retry_count)
            VALUES (42, 1, 'gesture', 'g-uuid-42', 'UPSERT', '{"name":"Palm"}', 'b-42', 'PENDING', 1);
            """
        )
        conn.commit()
        conn.close()

        v2_db = DatabaseManager(db_path=v2_path)
        apply_stage3_migrations(v2_db)
        # Safe to run again (idempotent)
        apply_stage3_migrations(v2_db)

        with v2_db.get_connection() as c:
            row = c.execute("SELECT * FROM sync_outbox WHERE id = 42").fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row["entity_uuid"], "g-uuid-42")
            self.assertEqual(row["batch_id"], "b-42")
            self.assertEqual(row["status"], "PENDING")
            self.assertEqual(row["retry_count"], 1)
            OutboxRepository.enqueue(c, 1, "user_settings", "s-1", "UPSERT", {"theme": "dark"})
            OutboxRepository.enqueue(c, 1, "activity_event", "a-1", "UPSERT", {"detail": "ok"})
            c.commit()

    def test_5_partial_batch_retry_allocates_fresh_batch_id(self):
        for i in range(3):
            self.db.log_event(self.u1, "INFO", f"Event {i}")
        b1, rows1 = self.outbox.claim_pending_batch(self.u1, limit=2, allow_samples=False)
        self.assertEqual(len(rows1), 2)
        self.outbox.mark_sent(self.u1, b1, rows1)
        b2, rows2 = self.outbox.claim_pending_batch(self.u1, limit=2, allow_samples=False)
        self.assertEqual(len(rows2), 1)
        self.assertNotEqual(b1, b2)

    def test_6_user_isolation_for_settings_and_activity(self):
        self.db.save_user_settings(self.u1, {"theme": "dark"}, enqueue_sync=True)
        self.db.log_event(self.u1, "INFO", "User1 secret event")
        self.assertEqual(self.outbox.count_pending(self.u2), 0)
        _, rows_u2 = self.outbox.claim_pending_batch(self.u2, limit=10, allow_samples=False)
        self.assertEqual(rows_u2, [])


if __name__ == "__main__":
    unittest.main()
