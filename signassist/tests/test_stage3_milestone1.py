import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path

import numpy as np

# Ensure signassist/ is importable exactly as when launching signassist/main.py
SIGNASSIST_DIR = Path(__file__).resolve().parent.parent
if str(SIGNASSIST_DIR) not in sys.path:
    sys.path.insert(0, str(SIGNASSIST_DIR))

from database import DatabaseManager
from knn_model import KNNModelManager
from landmark_utils import extract_two_hand_features, normalize_landmarks


def _make_hand(offset_x=100, offset_y=120, scale=10.0, z_val=-0.02):
    """Build a valid 21-point synthetic hand landmark list."""
    pts = []
    for idx in range(21):
        pts.append([int(offset_x + (idx % 5) * scale), int(offset_y + (idx // 5) * scale), z_val * (idx + 1) / 21.0])
    return pts


class DaoOwnershipTests(unittest.TestCase):
    """Task 2: Verify user ownership enforcement on fixed DatabaseManager methods."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="sa_dao_test_")
        self.db_path = os.path.join(self.tmpdir, "test.db")
        self.db = DatabaseManager(db_path=self.db_path)

        self.u1_id, _ = self.db.register_user("alice", "AlicePass1!")
        self.u2_id, _ = self.db.register_user("bob", "BobPass1!")

        self.g1_id, _ = self.db.create_gesture(self.u1_id, "Wave", "single", "Alice wave")
        self.g1_other_id, _ = self.db.create_gesture(self.u1_id, "Fist", "single", "Alice fist")
        self.g2_id, _ = self.db.create_gesture(self.u2_id, "Peace", "single", "Bob peace")

        self.sample_landmarks = [_make_hand(100, 100)]
        self.s1_id = self.db.add_gesture_sample(self.g1_id, self.sample_landmarks, user_id=self.u1_id)
        self.db.save_action_mapping(self.u1_id, self.g1_id, "Mouse", "Left Click", "")

    def tearDown(self):
        self.db.shutdown()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_delete_gesture_enforces_user_ownership_and_missing(self):
        with self.assertRaises(ValueError):
            self.db.delete_gesture(self.g1_id)

        # Cross-user delete must fail and leave gesture + samples untouched
        self.assertFalse(self.db.delete_gesture(self.g1_id, user_id=self.u2_id))
        self.assertEqual(len(self.db.get_gesture_samples(self.g1_id, user_id=self.u1_id)), 1)

        # Missing gesture returns False
        self.assertFalse(self.db.delete_gesture(999999, user_id=self.u1_id))

        # Owner delete succeeds and cascades
        self.assertTrue(self.db.delete_gesture(self.g1_id, user_id=self.u1_id))
        self.assertFalse(self.db.delete_gesture(self.g1_id, user_id=self.u1_id))
        self.assertEqual(self.db.get_gesture_samples(self.g1_id, user_id=self.u1_id), [])

    def test_rename_gesture_enforces_user_ownership_and_uniqueness(self):
        with self.assertRaises(ValueError):
            self.db.rename_gesture(self.g1_id, "Hijacked")

        # Cross-user rename denied
        self.assertFalse(self.db.rename_gesture(self.g1_id, "Hijacked", user_id=self.u2_id))
        names_u1 = {g["id"]: g["name"] for g in self.db.get_user_gestures(self.u1_id)}
        self.assertEqual(names_u1[self.g1_id], "Wave")

        # Duplicate name within same user handled safely
        self.assertFalse(self.db.rename_gesture(self.g1_id, "Fist", user_id=self.u1_id))
        # Blank name denied
        self.assertFalse(self.db.rename_gesture(self.g1_id, "   ", user_id=self.u1_id))
        # Missing gesture denied
        self.assertFalse(self.db.rename_gesture(999999, "Ghost", user_id=self.u1_id))

        # Owner rename succeeds
        self.assertTrue(self.db.rename_gesture(self.g1_id, "Open Palm", user_id=self.u1_id))
        names_u1 = {g["id"]: g["name"] for g in self.db.get_user_gestures(self.u1_id)}
        self.assertEqual(names_u1[self.g1_id], "Open Palm")

    def test_save_action_mapping_enforces_gesture_and_mapping_ownership(self):
        with self.assertRaises(ValueError):
            self.db.save_action_mapping(None, self.g1_id, "Mouse", "Right Click")

        # Cross-user attempt to overwrite User 1's gesture mapping must be rejected
        self.assertFalse(self.db.save_action_mapping(self.u2_id, self.g1_id, "System", "Lock Screen"))
        u1_maps = self.db.get_action_mappings(self.u1_id)
        self.assertEqual(len(u1_maps), 1)
        self.assertEqual(u1_maps[0]["action_name"], "Left Click")
        self.assertEqual(self.db.get_action_mappings(self.u2_id), [])

        # Missing gesture rejected safely
        self.assertFalse(self.db.save_action_mapping(self.u2_id, 999999, "Mouse", "Left Click"))

        # Owner update succeeds
        self.assertTrue(self.db.save_action_mapping(self.u1_id, self.g1_id, "Keyboard", "Copy"))
        u1_maps = self.db.get_action_mappings(self.u1_id)
        self.assertEqual(u1_maps[0]["action_name"], "Copy")

    def test_get_gesture_samples_enforces_user_ownership(self):
        with self.assertRaises(ValueError):
            self.db.get_gesture_samples(self.g1_id)

        self.assertEqual(self.db.get_gesture_samples(self.g1_id, user_id=self.u2_id), [])
        self.assertEqual(self.db.get_gesture_samples(999999, user_id=self.u1_id), [])
        samples = self.db.get_gesture_samples(self.g1_id, user_id=self.u1_id)
        self.assertEqual(len(samples), 1)
        self.assertEqual(samples[0]["landmarks"], self.sample_landmarks)

    def test_get_logs_enforces_user_isolation_even_for_zero_or_none(self):
        self.db.log_event(self.u1_id, "INFO", "Alice secret log")
        self.db.log_event(self.u2_id, "WARNING", "Bob private log")

        with self.assertRaises(ValueError):
            self.db.get_logs(None)

        # Falsy user_id=0 must NOT leak other users' logs
        self.assertEqual(self.db.get_logs(0), [])

        u1_logs = self.db.get_logs(self.u1_id)
        self.assertEqual(len(u1_logs), 1)
        self.assertEqual(u1_logs[0]["message"], "Alice secret log")

        u2_logs = self.db.get_logs(self.u2_id)
        self.assertEqual(len(u2_logs), 1)
        self.assertEqual(u2_logs[0]["message"], "Bob private log")


class SqliteConnectionAndBackupTests(unittest.TestCase):
    """Task 3: Connection isolation, foreign keys, WAL, online backup, orphan preservation."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="sa_sqlite_test_")
        self.db_path = os.path.join(self.tmpdir, "test.db")
        self.db = DatabaseManager(db_path=self.db_path)

    def tearDown(self):
        self.db.shutdown()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_wal_fk_and_context_exit_closes_connection(self):
        with self.db.get_connection() as conn:
            fk = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
            jm = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            bt = conn.execute("PRAGMA busy_timeout;").fetchone()[0]
            self.assertEqual(fk, 1)
            self.assertEqual(jm.lower(), "wal")
            self.assertEqual(bt, 5000)

        # Exiting the `with` block must have closed the connection cleanly
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1;")

    def test_connection_cannot_be_shared_across_threads(self):
        conn = self.db.get_connection()
        thread_errors = []

        def worker():
            try:
                conn.execute("SELECT 1;")
            except Exception as exc:
                thread_errors.append(exc)

        t = threading.Thread(target=worker)
        t.start()
        t.join()
        conn.close()

        self.assertEqual(len(thread_errors), 1)
        self.assertIsInstance(thread_errors[0], sqlite3.ProgrammingError)

    def test_multithread_separate_connections_succeed(self):
        uid, _ = self.db.register_user("threaded", "Pass123!")
        errors = []

        def writer(idx):
            try:
                self.db.log_event(uid, "INFO", f"thread-msg-{idx}")
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=writer, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        self.assertEqual(len(self.db.get_logs(uid, limit=20)), 6)

    def test_online_backup_creates_verified_consistent_copy(self):
        uid, _ = self.db.register_user("backup_user", "Pass123!")
        gid, _ = self.db.create_gesture(uid, "ThumbsUp", "single")
        self.db.add_gesture_sample(gid, [_make_hand()], user_id=uid)

        backup_file = os.path.join(self.tmpdir, "backups", "consistent.db")
        info = self.db.create_backup(backup_file, verify=True)

        self.assertEqual(info["integrity_check"], "ok")
        self.assertTrue(os.path.exists(backup_file))
        self.assertFalse(os.path.exists(f"{backup_file}.tmp"))

        verify_conn = sqlite3.connect(backup_file)
        try:
            self.assertEqual(verify_conn.execute("PRAGMA integrity_check;").fetchone()[0], "ok")
            self.assertEqual(verify_conn.execute("SELECT COUNT(*) FROM gestures;").fetchone()[0], 1)
            self.assertEqual(verify_conn.execute("SELECT COUNT(*) FROM gesture_samples;").fetchone()[0], 1)
        finally:
            verify_conn.close()

    def test_copy_of_live_db_preserves_204_orphans_under_dao_operations(self):
        live_db = SIGNASSIST_DIR / "database" / "signassist.db"
        if not live_db.exists():
            self.skipTest("Live signassist.db not present")

        copy_path = os.path.join(self.tmpdir, "live_copy.db")
        src = sqlite3.connect(f"file:{live_db}?mode=ro", uri=True)
        dst = sqlite3.connect(copy_path)
        try:
            src.backup(dst)
            dst.commit()
        finally:
            dst.close()
            src.close()

        copy_db = DatabaseManager(db_path=copy_path)
        try:
            report_before = copy_db.get_database_integrity_report()
            self.assertEqual(report_before["fk_violations_count"], 204)

            # Querying orphan gesture_id=1 must safely return [] and NOT delete orphans
            self.assertEqual(copy_db.get_gesture_samples(1, user_id=1), [])
            self.assertFalse(copy_db.delete_gesture(1, user_id=1))
            self.assertFalse(copy_db.save_action_mapping(1, 1, "Mouse", "Left Click"))

            report_after = copy_db.get_database_integrity_report()
            self.assertEqual(report_after["fk_violations_count"], 204)
        finally:
            copy_db.shutdown()


class LandmarkCompatibilityTests(unittest.TestCase):
    """Task 4: Verify Phase 1 geometry sensitivity and incompatibility of blind conversion."""

    def test_phase1_feature_extraction_is_sensitive_to_nonuniform_pixel_to_unit_scaling(self):
        # Construct realistic 640x480 hand with moderate depth dz
        px_hand = []
        for idx in range(21):
            px_hand.append([
                320 + (idx % 5) * 35,
                240 + (idx // 5) * 35,
                -0.02 - idx * 0.005,
            ])

        unit_hand = [[p[0] / 640.0, p[1] / 480.0, p[2]] for p in px_hand]

        f_px = extract_two_hand_features(px_hand)
        f_unit = extract_two_hand_features(unit_hand)

        self.assertEqual(f_px.shape, (127,))
        self.assertEqual(f_px.dtype, np.float32)

        l2_diff = float(np.linalg.norm(f_px - f_unit))
        z_norm_px = float(np.linalg.norm(f_px[2:63:3]))
        z_norm_unit = float(np.linalg.norm(f_unit[2:63:3]))

        # Scaling x/640 and y/480 while z stays unchanged breaks distance_threshold=0.55 parity
        self.assertGreater(l2_diff, 0.55)
        self.assertGreater(z_norm_unit / max(z_norm_px, 1e-9), 100.0)

    def test_historical_out_of_640x480_samples_fail_unit_bounds_if_blindly_divided(self):
        # Observed historical range bounds in signassist.db: x in [0, 650], y in [-41, 602]
        sample_oob = [[650, -41, -0.1]] + _make_hand(400, 400)[:20]
        divided = [[p[0] / 640.0, p[1] / 480.0, p[2]] for p in sample_oob]
        self.assertGreater(divided[0][0], 1.0)
        self.assertLess(divided[0][1], 0.0)


class Phase1RegressionSmokeTests(unittest.TestCase):
    """End-to-end Phase 1 non-UI smoke regression on isolated temp DB & models."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="sa_p1_smoke_")
        self.db = DatabaseManager(db_path=os.path.join(self.tmpdir, "p1.db"))
        self.models_dir = os.path.join(self.tmpdir, "models")

    def tearDown(self):
        self.db.shutdown()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_user_auth_gesture_mapping_train_predict_unload_flow(self):
        uid, msg = self.db.register_user("p1user", "Secret123!")
        self.assertIsNotNone(uid, msg)
        auth = self.db.authenticate_user("p1user", "Secret123!")
        self.assertEqual(auth["id"], uid)
        self.assertIsNone(self.db.authenticate_user("p1user", "WrongPass"))

        g1, _ = self.db.create_gesture(uid, "OpenPalm", "single")
        g2, _ = self.db.create_gesture(uid, "FistPose", "single")

        h1 = _make_hand(100, 100, scale=25.0)
        h2 = _make_hand(400, 200, scale=5.0, z_val=0.04)
        # Swap wrist/palm spread so normalized vectors differ clearly between g1 and g2
        h2_distinct = [[400 + (i * 3), 200 + ((i % 2) * 80), 0.0] for i in range(21)]

        self.assertEqual(self.db.add_gesture_samples_bulk(g1, [[h1]] * 12, user_id=uid), 12)
        self.assertEqual(self.db.add_gesture_samples_bulk(g2, [[h2_distinct]] * 12, user_id=uid), 12)
        self.assertTrue(self.db.save_action_mapping(uid, g1, "Keyboard", "Copy"))

        X, y = [], []
        for g in self.db.get_user_gestures(uid):
            for s in self.db.get_gesture_samples(g["id"], user_id=uid):
                X.append(extract_two_hand_features(s["landmarks"][0], None))
                y.append(g["name"])

        knn = KNNModelManager(base_model_dir=self.models_dir, user_id=uid)
        metrics = knn.train(X, y, k=3, test_size=0.25)
        self.assertEqual(metrics["sample_count"], 24)
        self.assertTrue(os.path.exists(os.path.join(self.models_dir, f"user_{uid}", "model.pkl")))

        pred, conf = knn.predict(extract_two_hand_features(h1, None))
        self.assertEqual(pred, "OpenPalm")
        self.assertGreaterEqual(conf, 0.80)

        # Unload clears in-memory state; switching to another user without a model stays isolated
        knn.unload_model()
        self.assertIsNone(knn.model)
        self.assertEqual(knn.label_map, {})
        self.assertFalse(knn.set_user(999))
        unknown_pred, _ = knn.predict(extract_two_hand_features(h1, None))
        self.assertEqual(unknown_pred, "Unknown")


if __name__ == "__main__":
    unittest.main()
