import json
import os
import sqlite3
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

SIGNASSIST_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = SIGNASSIST_DIR.parent
if str(SIGNASSIST_DIR) not in sys.path:
    sys.path.insert(0, str(SIGNASSIST_DIR))

from database import DatabaseManager
from knn_model import KNNModelManager
from sync.auth_manager import CloudAuthManager
from sync.engine import SyncEngine
from sync.keystore import KeyStore
from sync.outbox import OutboxRepository
from sync.sample_sync import (
    COORDINATE_SPACE_NORMALIZED,
    COORDINATE_SPACE_PIXEL_V2,
    SampleSyncService,
    extract_sample_feature_vector,
    validate_v2_sample_payload,
    verify_mathematical_and_knn_parity,
)


def _sample_hand(ox: int, oy: int, off_frame: bool = False):
    pts = [[int(ox + i * 3), int(oy - i * 2), float(-0.02 + i * 0.0031)] for i in range(21)]
    if off_frame:
        pts[8] = [-41, 650, -0.087654321]
    return pts


class Milestone4SampleSyncV2DesktopTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="sa_m41_desk_")
        self.db = DatabaseManager(db_path=os.path.join(self.tmpdir, "m41.db"))
        self.ks = KeyStore(store_dir=os.path.join(self.tmpdir, "ks"), prefer_os_credman=False)
        self.outbox = OutboxRepository(self.db)
        self.uid, _ = self.db.register_user("alice", "Pass123!")

        with self.db.get_connection() as conn:
            conn.execute(
                "INSERT INTO sync_accounts (local_user_id, remote_user_uuid, remote_email, base_url) VALUES (?, ?, ?, ?)",
                (self.uid, "22222222-2222-2222-2222-222222222222", "alice@example.com", "https://api.example.com"),
            )
            conn.execute(
                "INSERT INTO device_credentials (local_user_id, device_uuid, device_name, key_version) VALUES (?, ?, ?, 1)",
                (self.uid, "11111111-1111-1111-1111-111111111111", "Alice-PC"),
            )
            conn.commit()
        self.ks.set_secret(self.uid, "device_secret", "a" * 64)
        self.ks.set_secret(self.uid, "refresh_token", "ref-1")

    def tearDown(self):
        self.db.shutdown()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_mathematical_feature_and_knn_parity_gate_succeeds(self):
        self.assertTrue(verify_mathematical_and_knn_parity())
        svc = SampleSyncService(self.db)
        self.assertTrue(svc.is_parity_verified())

    def test_sample_sync_stays_disabled_when_parity_gate_fails(self):
        gid, _ = self.db.create_gesture(self.uid, "Wave", "single", "Wave")
        with mock.patch("sync.sample_sync.verify_mathematical_and_knn_parity", return_value=False), \
             mock.patch("database.verify_mathematical_and_knn_parity", return_value=False):
            auth = CloudAuthManager(self.db, keystore=self.ks)
            engine = SyncEngine(self.db, auth, enable_sample_sync=True)
            self.assertFalse(engine.sample_sync_enabled)

            sid = self.db.add_gesture_sample(
                gid,
                [_sample_hand(250, 220)],
                user_id=self.uid,
                capture_width=640,
                capture_height=480,
                coordinate_space=COORDINATE_SPACE_PIXEL_V2,
            )
            self.assertIsNotNone(sid)
            # Sample saved locally, but parity failure must prevent sample outbox enqueueing
            with self.db.get_connection() as conn:
                sample_outbox = conn.execute(
                    "SELECT COUNT(*) FROM sync_outbox WHERE local_user_id = ? AND entity_type = 'gesture_sample'",
                    (self.uid,),
                ).fetchone()[0]
            self.assertEqual(sample_outbox, 0)

            with self.assertRaises(RuntimeError):
                engine.pull_gesture_samples(self.uid, "00000000-0000-0000-0000-000000000000")

    def test_v2_samples_enqueue_and_mark_clean_while_historical_stay_local_only(self):
        gid, _ = self.db.create_gesture(self.uid, "Swipe", "single", "Swipe")

        # 1. Historical sample (capture_width IS NULL, coordinate_space IS NULL) -> local only
        hist_sid = self.db.add_gesture_sample(
            gid, [_sample_hand(210, 220)], user_id=self.uid
        )
        self.assertIsNotNone(hist_sid)

        # 2. v2 pixel sample -> enqueued automatically
        v2_sid = self.db.add_gesture_sample(
            gid,
            [_sample_hand(210, 220, off_frame=True)],
            user_id=self.uid,
            capture_width=1280,
            capture_height=720,
            coordinate_space=COORDINATE_SPACE_PIXEL_V2,
        )
        self.assertIsNotNone(v2_sid)

        with self.db.get_connection() as conn:
            queued_samples = conn.execute(
                "SELECT * FROM sync_outbox WHERE local_user_id = ? AND entity_type = 'gesture_sample'",
                (self.uid,),
            ).fetchall()
        self.assertEqual(len(queued_samples), 1)
        payload = json.loads(queued_samples[0]["payload_json"])
        self.assertEqual(payload["coordinate_space"], COORDINATE_SPACE_PIXEL_V2)
        self.assertEqual(payload["capture_width"], 1280)
        self.assertEqual(payload["capture_height"], 720)

        # Backfill with include_samples=True must NOT enqueue historical sample
        # Also simulate an un-queued v2 sample by inserting directly without outbox
        with self.db.get_connection() as conn:
            conn.execute("DELETE FROM sync_outbox WHERE entity_type = 'gesture_sample'")
            conn.commit()
        stats = self.outbox.backfill_pending_entities(self.uid, include_samples=True)
        self.assertEqual(stats["enqueued_samples"], 1)

        # Claiming with allow_samples=True respects gesture -> mapping -> sample ordering
        batch_id, claimed = self.outbox.claim_pending_batch(self.uid, allow_samples=True)
        self.assertIsNotNone(batch_id)
        self.assertEqual([r["entity_type"] for r in claimed], ["gesture", "gesture_sample"])

        self.outbox.mark_sent(self.uid, batch_id, claimed)
        with self.db.get_connection() as conn:
            status_v2 = conn.execute(
                "SELECT sync_status FROM gesture_samples WHERE id = ?", (v2_sid,)
            ).fetchone()[0]
            status_hist = conn.execute(
                "SELECT sync_status FROM gesture_samples WHERE id = ?", (hist_sid,)
            ).fetchone()[0]
        self.assertEqual(status_v2, "CLEAN")
        self.assertEqual(status_hist, "PENDING")  # untouched historical sample

    def test_foreign_normalized_samples_are_excluded_from_phase1_knn_training(self):
        gid, _ = self.db.create_gesture(self.uid, "OpenPalm", "single", "")
        self.db.add_gesture_samples_bulk(
            gid,
            [[_sample_hand(260 + i, 240)] for i in range(3)],
            user_id=self.uid,
            capture_dims=(640, 480),
            coordinate_space=COORDINATE_SPACE_PIXEL_V2,
        )
        # Insert foreign normalized_unit sample into SQLite
        with self.db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO gesture_samples (
                    gesture_id, landmarks_json, image_path, uuid,
                    coordinate_space, is_deleted, sync_status
                )
                VALUES (?, ?, '', '99999999-9999-9999-9999-999999999999', ?, 0, 'CLEAN')
                """,
                (gid, json.dumps([[[0.5, 0.5, 0.0] for _ in range(21)]]), COORDINATE_SPACE_NORMALIZED),
            )
            conn.commit()

        phase1_samples = self.db.get_gesture_samples(gid, user_id=self.uid)
        self.assertEqual(len(phase1_samples), 3)
        self.assertTrue(
            all(s["coordinate_space"] == COORDINATE_SPACE_PIXEL_V2 for s in phase1_samples)
        )
        all_samples = self.db.get_gesture_samples(
            gid, user_id=self.uid, include_foreign_normalized=True
        )
        self.assertEqual(len(all_samples), 4)

    def test_alias_rewrites_queued_gesture_sample_gesture_uuid(self):
        gid, _ = self.db.create_gesture(self.uid, "ThumbsUp", "single", "")
        self.db.add_gesture_sample(
            gid,
            [_sample_hand(220, 220)],
            user_id=self.uid,
            capture_width=640,
            capture_height=480,
            coordinate_space=COORDINATE_SPACE_PIXEL_V2,
        )
        with self.db.get_connection() as conn:
            g_uuid = conn.execute("SELECT uuid FROM gestures WHERE id = ?", (gid,)).fetchone()[0]
            s_row = conn.execute(
                "SELECT * FROM sync_outbox WHERE local_user_id = ? AND entity_type = 'gesture'",
                (self.uid,),
            ).fetchone()

        auth = CloudAuthManager(self.db, keystore=self.ks)
        engine = SyncEngine(self.db, auth, enable_sample_sync=True)
        canonical_uuid = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        engine._apply_push_aliases(
            self.uid,
            [dict(s_row)],
            {str(s_row["id"]): {"status": "ALIASED", "entity_uuid": canonical_uuid}},
        )

        with self.db.get_connection() as conn:
            sample_outbox = conn.execute(
                "SELECT payload_json FROM sync_outbox WHERE local_user_id = ? AND entity_type = 'gesture_sample'",
                (self.uid,),
            ).fetchone()
        self.assertEqual(json.loads(sample_outbox["payload_json"])["gesture_uuid"], canonical_uuid)
        self.assertNotEqual(g_uuid, canonical_uuid)

    def test_production_sqlite_copy_historical_and_orphans_never_backfilled(self):
        src_db = SIGNASSIST_DIR / "database" / "signassist.db"
        if not src_db.exists():
            self.skipTest("Production signassist.db not present")

        copy_path = os.path.join(self.tmpdir, "prod_copy.db")
        src_conn = sqlite3.connect(str(src_db))
        dst_conn = sqlite3.connect(copy_path)
        src_conn.backup(dst_conn)
        dst_conn.close()
        src_conn.close()

        copy_db = DatabaseManager(db_path=copy_path)
        try:
            outbox = OutboxRepository(copy_db)
            with copy_db.get_connection() as conn:
                user_ids = [r[0] for r in conn.execute("SELECT id FROM users").fetchall()]
            for uid in user_ids:
                stats = outbox.backfill_pending_entities(uid, include_samples=True)
                self.assertEqual(stats["enqueued_samples"], 0)

            with copy_db.get_connection() as conn:
                orphan_samples = conn.execute(
                    "SELECT COUNT(*) FROM gesture_samples s LEFT JOIN gestures g ON s.gesture_id = g.id WHERE g.id IS NULL"
                ).fetchone()[0]
                total_samples = conn.execute("SELECT COUNT(*) FROM gesture_samples").fetchone()[0]
            self.assertEqual(orphan_samples, 200)
            self.assertEqual(total_samples, 3610)
        finally:
            copy_db.shutdown()


if __name__ == "__main__":
    unittest.main()
