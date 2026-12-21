import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

SIGNASSIST_DIR = Path(__file__).resolve().parent.parent
if str(SIGNASSIST_DIR) not in sys.path:
    sys.path.insert(0, str(SIGNASSIST_DIR))

from database import DatabaseManager
from modules.gesture_mapper import GestureMapperFrame
from sync.mapping_codec import UnsupportedMappingError, to_backend, to_desktop
from sync.outbox import OutboxRepository


def _make_hand(offset_x=100, offset_y=120):
    return [[int(offset_x + (i % 5) * 10), int(offset_y + (i // 5) * 10), -0.02] for i in range(21)]


class Milestone2MigrationAndOrphanTests(unittest.TestCase):
    """Test additive migrations, pre-migration backup, and orphan preservation on copy of live DB."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="sa_m2_mig_")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_additive_migration_on_copy_of_live_db_preserves_data_and_orphans(self):
        live_db = SIGNASSIST_DIR / "database" / "signassist.db"
        if not live_db.exists():
            self.skipTest("Live signassist.db not present")

        copy_path = os.path.join(self.tmpdir, "signassist_copy.db")
        src = sqlite3.connect(f"file:{live_db}?mode=ro", uri=True)
        dst = sqlite3.connect(copy_path)
        try:
            src.backup(dst)
            dst.commit()
        finally:
            dst.close()
            src.close()

        # Record original gesture IDs and sample coordinates
        ro_conn = sqlite3.connect(copy_path)
        orig_gesture_ids = [r[0] for r in ro_conn.execute("SELECT id FROM gestures ORDER BY id").fetchall()]
        orig_sample_1 = ro_conn.execute("SELECT id, landmarks_json FROM gesture_samples ORDER BY id LIMIT 1").fetchone()
        ro_conn.close()

        # Running DatabaseManager triggers pre-M2 online backup + additive migration
        db = DatabaseManager(db_path=copy_path)
        try:
            # Verify pre-M2 backup was automatically created and verified
            backup_dir = os.path.join(self.tmpdir, "backups")
            self.assertTrue(os.path.isdir(backup_dir))
            backups = [f for f in os.listdir(backup_dir) if f.endswith(".db")]
            self.assertEqual(len(backups), 1)

            with db.get_connection() as conn:
                # 1. All 5 new sync tables + migration ledger exist
                tables = {
                    r[0]
                    for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                }
                for required in (
                    "sync_schema_migrations",
                    "sync_accounts",
                    "device_credentials",
                    "sync_outbox",
                    "sync_state",
                    "local_model_artifacts",
                ):
                    self.assertIn(required, tables)

                # 2. Historical integer IDs, counts & coordinates untouched; capture_width/height stay NULL
                self.assertEqual([r[0] for r in conn.execute("SELECT id FROM gestures ORDER BY id").fetchall()], orig_gesture_ids)
                after_sample_1 = conn.execute("SELECT id, landmarks_json FROM gesture_samples ORDER BY id LIMIT 1").fetchone()
                self.assertEqual(tuple(after_sample_1), tuple(orig_sample_1))

                self.assertEqual(conn.execute("SELECT COUNT(*) FROM gestures").fetchone()[0], 20)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM gesture_samples").fetchone()[0], 3610)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM gesture_mappings").fetchone()[0], 20)
                self.assertEqual(
                    conn.execute("SELECT COUNT(*) FROM gesture_samples WHERE capture_width IS NOT NULL OR capture_height IS NOT NULL").fetchone()[0],
                    0,
                )

                # 3. UUIDs assigned ONLY to valid owned rows; orphans remain uuid IS NULL
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM gestures WHERE uuid IS NOT NULL").fetchone()[0], 20)
                self.assertEqual(
                    conn.execute(
                        "SELECT COUNT(*) FROM gesture_samples WHERE gesture_id IN (SELECT id FROM gestures) AND uuid IS NOT NULL"
                    ).fetchone()[0],
                    3410,
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT COUNT(*) FROM gesture_samples WHERE gesture_id NOT IN (SELECT id FROM gestures) AND uuid IS NULL"
                    ).fetchone()[0],
                    200,
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT COUNT(*) FROM gesture_mappings WHERE gesture_id IN (SELECT id FROM gestures) AND uuid IS NOT NULL"
                    ).fetchone()[0],
                    16,
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT COUNT(*) FROM gesture_mappings WHERE gesture_id NOT IN (SELECT id FROM gestures) AND uuid IS NULL"
                    ).fetchone()[0],
                    4,
                )

                report = db.get_database_integrity_report()
                self.assertEqual(report["fk_violations_count"], 204)
                self.assertEqual(conn.execute("PRAGMA integrity_check;").fetchone()[0], "ok")

            # Re-running init_db is repeatable and creates no duplicate pre-M2 backups
            db.init_db()
            self.assertEqual(len([f for f in os.listdir(backup_dir) if f.endswith(".db")]), 1)
        finally:
            db.shutdown()


class Milestone2MappingCodecTests(unittest.TestCase):
    """Test lossless bidirectional Phase 1 <-> Backend mapping codec and rejections."""

    def test_all_phase1_actions_roundtrip_losslessly(self):
        for category, actions in GestureMapperFrame.ACTIONS_CONFIG.items():
            for action_name in actions:
                param = r"C:\Apps\demo.exe" if action_name == "Custom EXE" else ""
                encoded = to_backend(category, action_name, param)
                self.assertIn("action_type", encoded)
                self.assertIn("action_param", encoded)
                dec_cat, dec_act, dec_param = to_desktop(encoded["action_type"], encoded["action_param"])
                self.assertEqual((dec_cat, dec_act, dec_param), (category, action_name, param))

    def test_unsupported_mappings_explicitly_rejected(self):
        with self.assertRaises(UnsupportedMappingError):
            to_backend("UnknownCat", "Click")
        with self.assertRaises(UnsupportedMappingError):
            to_backend("Mouse", "Triple Click")
        with self.assertRaises(UnsupportedMappingError):
            to_backend("Applications", "Custom EXE", "x" * 500)
        with self.assertRaises(UnsupportedMappingError):
            to_backend("Keyboard", "Copy", "bad\nline")
        with self.assertRaises(UnsupportedMappingError):
            to_desktop("none", "")
        with self.assertRaises(UnsupportedMappingError):
            to_desktop("keyboard_shortcut", "UnrecognizedBackendShortcut")
        with self.assertRaises(UnsupportedMappingError):
            to_desktop("mouse_click", "Keyboard:Copy")


class Milestone2DaoHardeningAndOutboxTests(unittest.TestCase):
    """Test DAO ownership hardening, SQL allowlist, and transactional outbox lifecycle."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="sa_m2_dao_")
        self.db = DatabaseManager(db_path=os.path.join(self.tmpdir, "m2.db"))
        self.outbox = OutboxRepository(self.db)
        self.u1, _ = self.db.register_user("alice", "Pass123!")
        self.u2, _ = self.db.register_user("bob", "Pass123!")
        self.g1, _ = self.db.create_gesture(self.u1, "Palm", "single", "Open hand")

    def tearDown(self):
        self.db.shutdown()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_add_samples_and_update_settings_and_training_history_security(self):
        with self.assertRaises(ValueError):
            self.db.add_gesture_sample(self.g1, [_make_hand()])
        with self.assertRaises(ValueError):
            self.db.add_gesture_samples_bulk(self.g1, [[_make_hand()]])

        # Cross-user sample injection rejected
        self.assertIsNone(self.db.add_gesture_sample(self.g1, [_make_hand()], user_id=self.u2))
        self.assertEqual(self.db.add_gesture_samples_bulk(self.g1, [[_make_hand()]], user_id=self.u2), 0)

        # Owner bulk insert preserves capture dims for new samples only
        added = self.db.add_gesture_samples_bulk(
            self.g1,
            [[_make_hand()]] * 2,
            user_id=self.u1,
            capture_dims=(640, 480),
            coordinate_space="pixel_int_z_float",
        )
        self.assertEqual(added, 2)
        samples = self.db.get_gesture_samples(self.g1, user_id=self.u1)
        self.assertEqual(len(samples), 2)
        self.assertEqual(samples[0]["capture_width"], 640)
        self.assertEqual(samples[0]["capture_height"], 480)
        self.assertEqual(samples[0]["coordinate_space"], "pixel_int_z_float")

        # update_settings SQL injection allowlist check
        with self.assertRaises(ValueError):
            self.db.update_settings(self.u1, camera_id=1, **{"theme = 'Dark' WHERE 1=1; --": "x"})
        self.assertTrue(self.db.update_settings(self.u1, camera_id=2, theme="Light"))
        self.assertEqual(self.db.get_settings(self.u1)["camera_id"], 2)

        # training_history DAO ownership
        hid = self.db.record_training_history(self.u1, 0.95, 24, 0.12)
        self.assertIsNotNone(hid)
        self.assertEqual(len(self.db.get_training_history(self.u1)), 1)
        self.assertEqual(len(self.db.get_training_history(self.u2)), 0)
        self.assertIsNone(self.db.record_training_history(999999, 0.9, 10, 0.1))

    def test_outbox_enqueue_claim_retry_recovery_and_delete_reuse_name(self):
        # 1. create_gesture enqueued an UPSERT
        self.assertTrue(self.db.save_action_mapping(self.u1, self.g1, "Keyboard", "Copy"))
        pending = self.outbox.list_pending(self.u1)
        self.assertEqual([p["entity_type"] for p in pending], ["gesture", "gesture_mapping"])

        # 2. Claim batch -> assigns persistent batch_id and marks IN_FLIGHT
        batch_id, claimed = self.outbox.claim_pending_batch(self.u1, limit=100, allow_samples=False)
        self.assertIsNotNone(batch_id)
        self.assertEqual(len(claimed), 2)
        self.assertEqual(claimed[0]["entity_type"], "gesture")
        self.assertEqual(claimed[1]["entity_type"], "gesture_mapping")
        self.assertEqual(claimed[0]["status"], "IN_FLIGHT")

        # 3. Simulate crash/restart -> recover_stale_in_flight reverts to PENDING keeping batch_id
        recovered = self.outbox.recover_stale_in_flight(self.u1)
        self.assertEqual(recovered, 2)
        retry_batch_id, retry_claimed = self.outbox.claim_pending_batch(self.u1, limit=100)
        self.assertEqual(retry_batch_id, batch_id)

        # 4. Simulate transient failure -> returns to PENDING with retry_count=1 and same batch_id
        self.outbox.mark_failed(self.u1, [c["id"] for c in retry_claimed], "503 timeout", terminal=False)
        pending_after_fail = self.outbox.list_pending(self.u1)
        self.assertEqual(pending_after_fail[0]["retry_count"], 1)
        self.assertEqual(pending_after_fail[0]["batch_id"], batch_id)

        # 5. Claim and mark_sent -> marks SENT and local entities CLEAN
        b2, c2 = self.outbox.claim_pending_batch(self.u1, limit=100)
        self.assertEqual(b2, batch_id)
        self.outbox.mark_sent(self.u1, b2, c2)
        self.assertEqual(self.outbox.count_pending(self.u1), 0)
        with self.db.get_connection() as conn:
            self.assertEqual(conn.execute("SELECT sync_status FROM gestures WHERE id=?", (self.g1,)).fetchone()[0], "CLEAN")
            self.assertEqual(conn.execute("SELECT sync_status FROM gesture_mappings WHERE gesture_id=?", (self.g1,)).fetchone()[0], "CLEAN")

        # 6. Deleting gesture enqueues DELETE tombstones AND allows offline re-creation with same name
        self.assertTrue(self.db.delete_gesture(self.g1, user_id=self.u1))
        ops = [(r["entity_type"], r["operation"]) for r in self.outbox.list_pending(self.u1)]
        self.assertIn(("gesture", "DELETE"), ops)
        self.assertIn(("gesture_mapping", "DELETE"), ops)

        new_gid, msg = self.db.create_gesture(self.u1, "Palm", "single")
        self.assertIsNotNone(new_gid, msg)


if __name__ == "__main__":
    unittest.main()
