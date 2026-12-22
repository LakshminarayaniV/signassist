import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

DESKTOP_ROOT = Path(__file__).resolve().parents[1]
if str(DESKTOP_ROOT) not in sys.path:
    sys.path.insert(0, str(DESKTOP_ROOT))

import app_paths
from database import DatabaseManager
from knn_model import KNNModelManager
from system_actions import SystemActionExecutor


def _table_counts_and_orphans(db_path: Path):
    conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
    try:
        ic = conn.execute("PRAGMA integrity_check").fetchone()[0]
        tables = [
            "users",
            "gestures",
            "gesture_samples",
            "gesture_mappings",
            "training_history",
            "app_logs",
            "user_settings",
        ]
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
        orph_samples = conn.execute(
            "SELECT COUNT(*) FROM gesture_samples WHERE gesture_id IS NULL OR gesture_id NOT IN (SELECT id FROM gestures)"
        ).fetchone()[0]
        orph_mappings = conn.execute(
            "SELECT COUNT(*) FROM gesture_mappings WHERE user_id IS NULL OR gesture_id IS NULL OR gesture_id NOT IN (SELECT id FROM gestures)"
        ).fetchone()[0]
        return ic, counts, orph_samples, orph_mappings
    finally:
        conn.close()


class Stage55PackagingPathsAndImportTests(unittest.TestCase):
    def test_dev_mode_preserves_existing_relative_defaults(self):
        with patch.object(sys, "frozen", False, create=True), patch.dict(
            os.environ, {"SIGNASSIST_DB_PATH": ""}
        ):
            self.assertFalse(app_paths.is_frozen())
            self.assertEqual(app_paths.get_db_path(), "database/signassist.db")
            self.assertEqual(app_paths.get_models_dir(), "models")
            self.assertEqual(app_paths.get_screenshots_dir(), "screenshots")

    def test_db_path_env_override_works_in_source_and_frozen_modes(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            custom_db = str(Path(tmp_dir) / "custom_signassist.db")
            with patch.dict(os.environ, {"SIGNASSIST_DB_PATH": custom_db}):
                with patch.object(sys, "frozen", False, create=True):
                    self.assertEqual(app_paths.get_db_path(), custom_db)
                with patch.object(sys, "frozen", True, create=True):
                    self.assertEqual(app_paths.get_db_path(), custom_db)

    def test_frozen_mode_redirects_all_mutable_paths_to_localappdata(self):
        with tempfile.TemporaryDirectory() as tmp_local:
            with patch.object(sys, "frozen", True, create=True), patch.dict(
                os.environ, {"LOCALAPPDATA": tmp_local}
            ):
                self.assertTrue(app_paths.is_frozen())
                expected_root = Path(tmp_local) / "SignAssist"
                self.assertEqual(app_paths.get_user_data_root(), expected_root)
                self.assertEqual(Path(app_paths.get_db_path()), expected_root / "database" / "signassist.db")
                self.assertEqual(Path(app_paths.get_models_dir()), expected_root / "models")
                self.assertEqual(Path(app_paths.get_screenshots_dir()), expected_root / "screenshots")
                self.assertEqual(Path(app_paths.get_logs_dir()), expected_root / "logs")
                self.assertEqual(Path(app_paths.get_keystore_dir()), expected_root / "keystore")

                app_paths.ensure_user_data_dirs()
                self.assertTrue((expected_root / "database").is_dir())
                self.assertTrue((expected_root / "models").is_dir())
                self.assertTrue((expected_root / "screenshots").is_dir())
                self.assertTrue((expected_root / "logs").is_dir())
                self.assertTrue((expected_root / "keystore").is_dir())

                # Verify managers honor frozen defaults without touching repo root
                km = KNNModelManager()
                self.assertEqual(Path(km.base_model_dir), expected_root / "models")
                sa = SystemActionExecutor()
                self.assertEqual(Path(sa.screenshot_dir), expected_root / "screenshots")

    def test_legacy_db_import_preserves_all_records_orphans_and_source_hash(self):
        real_db = DESKTOP_ROOT / "database" / "signassist.db"
        self.assertTrue(real_db.is_file())

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # Operate on an isolated copy as the simulated legacy DB
            legacy_copy = tmp_path / "legacy_signassist.db"
            app_paths._online_backup(real_db, legacy_copy)
            src_sha_before = app_paths.sha256_file(legacy_copy)

            dest_db = tmp_path / "installed_appdata" / "database" / "signassist.db"
            result = app_paths.import_legacy_database_safely(
                dest_db_path=dest_db,
                legacy_candidates=[legacy_copy],
            )
            self.assertEqual(result["status"], "imported")
            self.assertEqual(result["integrity"], "ok")
            self.assertEqual(result["backup_sha256"], result["dest_sha256"])
            self.assertTrue(Path(result["backup_db"]).is_file())
            # Original legacy copy must remain byte-for-byte unchanged
            self.assertEqual(app_paths.sha256_file(legacy_copy), src_sha_before)

            ic, counts, orph_s, orph_m = _table_counts_and_orphans(dest_db)
            self.assertEqual(ic, "ok")
            self.assertEqual(orph_s, 200)
            self.assertEqual(orph_m, 4)
            self.assertEqual(counts["users"], 3)
            self.assertEqual(counts["gestures"], 20)
            self.assertEqual(counts["gesture_samples"], 3610)
            self.assertEqual(counts["gesture_mappings"], 20)
            self.assertEqual(counts["training_history"], 24)
            self.assertEqual(counts["app_logs"], 372)
            self.assertEqual(counts["user_settings"], 3)

            # Second call must NEVER overwrite existing destination database
            second = app_paths.import_legacy_database_safely(
                dest_db_path=dest_db,
                legacy_candidates=[legacy_copy],
            )
            self.assertEqual(second["status"], "skipped_dest_exists")

            # Opening with DatabaseManager applies all additive migrations without losing any record
            dm = DatabaseManager(db_path=str(dest_db))
            try:
                ic2, counts2, orph_s2, orph_m2 = _table_counts_and_orphans(dest_db)
                self.assertEqual(ic2, "ok")
                self.assertEqual(counts2, counts)
                self.assertEqual(orph_s2, 200)
                self.assertEqual(orph_m2, 4)
            finally:
                dm.shutdown()

    def test_packaging_specs_exclude_secrets_and_preserve_user_data(self):
        spec_text = (DESKTOP_ROOT / "packaging" / "signassist.spec").read_text(encoding="utf-8")
        iss_text = (DESKTOP_ROOT / "packaging" / "signassist.iss").read_text(encoding="utf-8")

        self.assertIn('main.py', spec_text)
        self.assertIn('[str(app_dir / "main.py")]', spec_text)
        self.assertNotIn('"app.py"', spec_text)
        self.assertIn("mediapipe", spec_text)
        self.assertIn("customtkinter", spec_text)
        self.assertIn("certifi", spec_text)

        self.assertIn("PrivilegesRequired=lowest", iss_text)
        self.assertIn("*.db", iss_text)
        self.assertIn("*.pkl", iss_text)
        self.assertIn(".env*", iss_text)
        self.assertNotIn('Name: "{localappdata}\\SignAssist"', iss_text)


if __name__ == "__main__":
    unittest.main()
