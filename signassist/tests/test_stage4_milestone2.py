import hashlib
import importlib
import json
import os
import py_compile
import sqlite3
import shutil
import sys
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest import mock

SIGNASSIST_DIR = Path(__file__).resolve().parent.parent
if str(SIGNASSIST_DIR) not in sys.path:
    sys.path.insert(0, str(SIGNASSIST_DIR))

from database import DatabaseManager
from sync.api_client import CloudAPIError, redact_sensitive_text
from sync.coordinator import SyncCoordinator
from sync.keystore import KeyStore
from sync.worker import SyncWorker


class Milestone42PasswordSecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="sa_m42_pwd_")
        self.db = DatabaseManager(db_path=os.path.join(self.tmpdir, "m42.db"))

    def tearDown(self):
        self.db.shutdown()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_new_user_uses_unique_salted_pbkdf2_sha256(self):
        u1, _ = self.db.register_user("alice", "SharedPass123!")
        u2, _ = self.db.register_user("bob", "SharedPass123!")
        self.assertIsNotNone(u1)
        self.assertIsNotNone(u2)

        r1 = self.db.get_user_by_id(u1)
        r2 = self.db.get_user_by_id(u2)
        self.assertTrue(r1["password_hash"].startswith("pbkdf2_sha256$310000$"))
        self.assertTrue(r2["password_hash"].startswith("pbkdf2_sha256$310000$"))
        self.assertNotEqual(r1["password_hash"], r2["password_hash"])

        self.assertIsNone(self.db.authenticate_user("alice", "WrongPass"))
        self.assertEqual(self.db.authenticate_user("alice", "SharedPass123!")["id"], u1)

    def test_legacy_sha256_password_upgrades_on_valid_login_only(self):
        uid, _ = self.db.register_user("legacy_user", "TmpPass1!")
        legacy_hash = DatabaseManager.legacy_sha256_hash("LegacySecret99!")
        with self.db.get_connection() as conn:
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (legacy_hash, uid),
            )
            conn.commit()

        # Failed login must preserve hash and reject access
        self.assertIsNone(self.db.authenticate_user("legacy_user", "BadPass!"))
        self.assertEqual(self.db.get_user_by_id(uid)["password_hash"], legacy_hash)

        # Valid login must succeed AND transparently upgrade stored hash to PBKDF2-HMAC-SHA256
        user = self.db.authenticate_user("legacy_user", "LegacySecret99!")
        self.assertIsNotNone(user)
        self.assertEqual(user["id"], uid)
        self.assertTrue(user["password_hash"].startswith("pbkdf2_sha256$310000$"))

        stored_after = self.db.get_user_by_id(uid)["password_hash"]
        self.assertEqual(stored_after, user["password_hash"])
        self.assertNotEqual(stored_after, legacy_hash)

        # Subsequent login works cleanly against upgraded hash
        user_again = self.db.authenticate_user("legacy_user", "LegacySecret99!")
        self.assertEqual(user_again["id"], uid)
        self.assertEqual(user_again["password_hash"], stored_after)

    def test_low_iteration_pbkdf2_rehashes_on_login(self):
        uid, _ = self.db.register_user("weak_pbkdf2", "TmpPass1!")
        weak_hash = DatabaseManager.hash_password("RehashMe123!", iterations=5000)
        with self.db.get_connection() as conn:
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (weak_hash, uid),
            )
            conn.commit()

        user = self.db.authenticate_user("weak_pbkdf2", "RehashMe123!")
        self.assertIsNotNone(user)
        self.assertTrue(user["password_hash"].startswith("pbkdf2_sha256$310000$"))
        self.assertNotEqual(user["password_hash"], weak_hash)


class Milestone42SyncTriggersAndErrorFeedbackTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="sa_m42_sync_")
        self.db = DatabaseManager(db_path=os.path.join(self.tmpdir, "m42_sync.db"))
        self.ks = KeyStore(store_dir=os.path.join(self.tmpdir, "ks"), prefer_os_credman=False)
        self.uid, _ = self.db.register_user("sync_ui", "Pass123!")
        self.coord = SyncCoordinator(
            db_manager=self.db,
            base_model_dir=os.path.join(self.tmpdir, "models"),
            keystore=self.ks,
        )

    def tearDown(self):
        self.coord.stop_for_logout()
        self.db.shutdown()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_sensitive_token_and_secret_redaction_in_errors_and_sync_state(self):
        raw_jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VyIjoxMjN9.abcdef1234567890"
        raw_hex = "ab" * 32
        raw_msg = f"Bearer {raw_jwt} failed; raw_secret={raw_hex} password=MySecretPassword"
        redacted = redact_sensitive_text(raw_msg)
        self.assertNotIn(raw_jwt, redacted)
        self.assertNotIn(raw_hex, redacted)
        self.assertNotIn("MySecretPassword", redacted)
        self.assertIn("REDACTED", redacted)

        with self.db.get_connection() as conn:
            conn.execute(
                "INSERT INTO sync_state (local_user_id, device_uuid, sync_status) VALUES (?, 'dev-1', 'IDLE')",
                (self.uid,),
            )
            conn.commit()

        self.coord._emit_async_error(
            self.uid,
            self.coord.session_generation,
            CloudAPIError(raw_msg, status_code=500),
            persist_state=True,
        )

        ev = self.coord.ui_queue.get_nowait()
        self.assertEqual(ev["type"], "SYNC_ERROR")
        self.assertNotIn(raw_jwt, ev["detail"])
        self.assertNotIn(raw_hex, ev["detail"])
        self.assertNotIn("MySecretPassword", ev["detail"])

        snap = self.coord.get_status_snapshot(self.uid)
        self.assertEqual(snap["sync_status"], "LOCAL_ONLY")
        self.assertEqual(snap["status_message"], "Local offline mode")
        self.assertNotIn(raw_jwt, snap["last_error"])
        self.assertNotIn(raw_hex, snap["last_error"])

    def test_explicit_manual_sync_when_unlinked_emits_feedback(self):
        with self.coord._lock:
            self.coord._active_user_id = self.uid
        started = self.coord.trigger_manual_sync(explicit=True)
        self.assertFalse(started)
        ev = self.coord.ui_queue.get_nowait()
        self.assertEqual(ev["type"], "SYNC_FEEDBACK")
        self.assertIn("Local offline mode", ev["detail"])

    def test_dataset_and_mapping_frames_trigger_immediate_sync(self):
        from modules.dataset_manager import DatasetManagerFrame
        from modules.gesture_mapper import GestureMapperFrame
        from modules.gesture_registration import GestureRegistrationFrame

        gid, _ = self.db.create_gesture(self.uid, "Wave", "single", "")
        self.assertIsNotNone(gid)

        mock_coord = mock.MagicMock()

        # DatasetManagerFrame delete/rename/import sync triggers
        dm = DatasetManagerFrame.__new__(DatasetManagerFrame)
        dm.db_manager = self.db
        dm.user = {"id": self.uid}
        dm.sync_coordinator = mock_coord
        dm.load_dataset_table = mock.MagicMock()

        with mock.patch("modules.dataset_manager.messagebox") as mb:
            mb.askyesno.return_value = True
            with mock.patch("modules.dataset_manager.ctk.CTkInputDialog") as dlg_cls:
                dlg_cls.return_value.get_input.return_value = "WaveRenamed"
                dm.rename_gesture(gid, "Wave")
            self.assertEqual(mock_coord.trigger_manual_sync.call_count, 1)

            import_file = os.path.join(self.tmpdir, "import.json")
            with open(import_file, "w") as f:
                json.dump([{"name": "Pinch", "hand_type": "single", "samples": []}], f)
            with mock.patch("modules.dataset_manager.filedialog.askopenfilename", return_value=import_file):
                dm.import_dataset()
            self.assertEqual(mock_coord.trigger_manual_sync.call_count, 2)

            dm.delete_gesture(gid)
            self.assertEqual(mock_coord.trigger_manual_sync.call_count, 3)

        # GestureMapperFrame save_mapping sync trigger
        pinch_id = [g["id"] for g in self.db.get_user_gestures(self.uid) if g["name"] == "Pinch"][0]
        gm = GestureMapperFrame.__new__(GestureMapperFrame)
        gm.db_manager = self.db
        gm.user = {"id": self.uid}
        gm.gestures = self.db.get_user_gestures(self.uid)
        gm.predictor = mock.MagicMock()
        gm.sync_coordinator = mock_coord
        gm.combo_gesture = mock.MagicMock()
        gm.combo_gesture.get.return_value = "Pinch"
        gm.combo_category = mock.MagicMock()
        gm.combo_category.get.return_value = "Keyboard"
        gm.combo_action = mock.MagicMock()
        gm.combo_action.get.return_value = "Copy"
        gm.lbl_status = mock.MagicMock()
        gm.load_mappings = mock.MagicMock()

        gm.save_mapping()
        self.assertEqual(mock_coord.trigger_manual_sync.call_count, 4)
        self.assertEqual(self.db.get_action_mappings(self.uid)[0]["gesture_id"], pinch_id)

        # GestureRegistrationFrame _flush_samples sync trigger
        gr = GestureRegistrationFrame.__new__(GestureRegistrationFrame)
        gr.db_manager = self.db
        gr.user = {"id": self.uid}
        gr.sync_coordinator = mock_coord
        gr.current_gesture_id = pinch_id
        gr._capture_dims = (640, 480)
        gr._sample_buffer = [[[[200 + i, 200, -0.01] for i in range(21)]]]
        gr.lbl_progress = mock.MagicMock()

        gr._flush_samples()
        self.assertEqual(mock_coord.trigger_manual_sync.call_count, 5)


class Milestone42EntrypointDeprecationTests(unittest.TestCase):
    def test_app_py_exists_compiles_emits_deprecation_and_delegates_to_main(self):
        app_path = SIGNASSIST_DIR / "app.py"
        self.assertTrue(app_path.exists())
        py_compile.compile(str(app_path), doraise=True)

        for rel in (
            "database.py",
            "main.py",
            "app.py",
            "modules/dataset_manager.py",
            "modules/gesture_mapper.py",
            "modules/gesture_registration.py",
            "modules/sync_panel.py",
            "sync/api_client.py",
            "sync/auth_manager.py",
            "sync/engine.py",
            "sync/coordinator.py",
            "sync/worker.py",
        ):
            py_compile.compile(str(SIGNASSIST_DIR / rel), doraise=True)

        sys.modules.pop("app", None)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", DeprecationWarning)
            app_mod = importlib.import_module("app")
            main_mod = importlib.import_module("main")

        self.assertTrue(any(issubclass(w.category, DeprecationWarning) for w in caught))
        self.assertTrue(issubclass(app_mod.SignAssistApp, main_mod.SignAssistApp))


if __name__ == "__main__":
    unittest.main()
