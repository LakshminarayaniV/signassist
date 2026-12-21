import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import numpy as np

SIGNASSIST_DIR = Path(__file__).resolve().parent.parent
if str(SIGNASSIST_DIR) not in sys.path:
    sys.path.insert(0, str(SIGNASSIST_DIR))

from database import DatabaseManager
from knn_model import KNNModelManager
from sync.coordinator import SyncCoordinator
from sync.keystore import KeyStore
from sync.model_sync import ModelSyncService, ModelValidationError


def _synthetic_dataset(n_samples=30, n_classes=3):
    rng = np.random.RandomState(42)
    X = np.zeros((n_samples, 127), dtype=np.float32)
    y_names = []
    class_names = [f"Gesture_{c}" for c in range(n_classes)]
    for i in range(n_samples):
        cls_idx = i % n_classes
        y_names.append(class_names[cls_idx])
        X[i] = rng.normal(loc=float(cls_idx) * 3.0, scale=0.05, size=127).astype(np.float32)
    return X, y_names


class Milestone5ModelSyncSecurityTests(unittest.TestCase):
    """Test NPZ export, strict client-side validation, pickle rejection, and atomic activation."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="sa_m5_mod_")
        self.db = DatabaseManager(db_path=os.path.join(self.tmpdir, "m5.db"))
        self.models_dir = os.path.join(self.tmpdir, "models")
        self.ks = KeyStore(store_dir=os.path.join(self.tmpdir, "ks"), prefer_os_credman=False)
        self.u1, _ = self.db.register_user("alice", "Pass123!")
        self.u2, _ = self.db.register_user("bob", "Pass123!")
        self.model_sync = ModelSyncService(self.db, base_model_dir=self.models_dir)

    def tearDown(self):
        self.db.shutdown()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _train_user_model(self, user_id):
        X, y_names = _synthetic_dataset()
        knn = KNNModelManager(base_model_dir=self.models_dir, user_id=user_id)
        knn.train(X, y_names, k=3, test_size=0.2)
        row_id = self.model_sync.record_local_trained_model(user_id, device_uuid="dev-local")
        return knn, X, y_names, row_id

    def test_atomic_train_npz_export_and_malicious_payload_rejections(self):
        knn, X, _, row_id = self._train_user_model(self.u1)
        self.assertIsNotNone(row_id)

        user_dir = os.path.join(self.models_dir, f"user_{self.u1}")
        with open(os.path.join(user_dir, "model.npz"), "rb") as fh:
            valid_npz = fh.read()
        with open(os.path.join(user_dir, "artifact_meta.json"), "r", encoding="utf-8") as fh:
            meta_rec = json.load(fh)
        meta = meta_rec["metadata"]
        w_hash = meta_rec["weights_checksum"]
        m_hash = meta_rec["metadata_checksum"]

        # 1. Valid package succeeds
        X_v, y_v, _, _ = ModelSyncService.validate_npz_package(valid_npz, meta, w_hash, m_hash)
        np.testing.assert_array_equal(X_v, X)

        # 2. Checksum mismatch
        with self.assertRaises(ModelValidationError):
            ModelSyncService.validate_npz_package(valid_npz + b"x", meta, w_hash, m_hash)
        with self.assertRaises(ModelValidationError):
            ModelSyncService.validate_npz_package(valid_npz, meta, w_hash, "0" * 64)

        # 3. Wrong pipeline version & dimension
        bad_meta = dict(meta, pipeline_version="v2-evil")
        bad_m_hash = hashlib.sha256(json.dumps(bad_meta, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with self.assertRaises(ModelValidationError):
            ModelSyncService.validate_npz_package(valid_npz, bad_meta, w_hash, bad_m_hash)

        # 4. Object/pickled array payload strictly rejected
        obj_buf = io.BytesIO()
        X_obj = np.array([[{"evil": 1}]] * 30, dtype=object)
        y_int = np.array([i % 3 for i in range(30)], dtype=np.int32)
        np.savez(obj_buf, X=X_obj, y=y_int)
        obj_bytes = obj_buf.getvalue()
        with self.assertRaises(ModelValidationError):
            ModelSyncService.validate_npz_package(
                obj_bytes, meta, hashlib.sha256(obj_bytes).hexdigest(), m_hash
            )

        # 5. Unexpected entry / path traversal entry rejected
        evil_zip_buf = io.BytesIO()
        with zipfile.ZipFile(evil_zip_buf, "w") as zf:
            zf.writestr("X.npy", b"1")
            zf.writestr("y.npy", b"2")
            zf.writestr("../pwn.pkl", b"pickle")
        evil_zip = evil_zip_buf.getvalue()
        with self.assertRaises(ModelValidationError):
            ModelSyncService.validate_npz_package(
                evil_zip, meta, hashlib.sha256(evil_zip).hexdigest(), m_hash
            )

        # 6. NaN feature matrix rejected
        nan_X = X.copy()
        nan_X[0, 0] = np.nan
        nan_buf = io.BytesIO()
        np.savez(nan_buf, X=nan_X, y=y_int)
        nan_bytes = nan_buf.getvalue()
        with self.assertRaises(ModelValidationError):
            ModelSyncService.validate_npz_package(
                nan_bytes, meta, hashlib.sha256(nan_bytes).hexdigest(), m_hash
            )

    def test_failed_download_or_validation_preserves_working_local_model_and_isolation(self):
        # Train User 1's working local model
        knn1, X, _, orig_art_id = self._train_user_model(self.u1)
        baseline_pred, baseline_conf = knn1.predict(X[0])
        self.assertEqual(baseline_pred, "Gesture_0")

        # User 2 has NO model and must stay isolated
        knn2 = KNNModelManager(base_model_dir=self.models_dir, user_id=self.u2)
        self.assertIsNone(knn2.model)
        self.assertEqual(knn2.predict(X[0])[0], "Unknown")

        # Simulate remote download delivering tampered checksum -> must abort cleanly
        fake_client = mock.MagicMock()
        fake_client.get_model_artifact_detail.return_value = {
            "id": "remote-bad-1",
            "validation_status": "VALIDATED",
            "is_active": True,
            "pipeline_version": "v1-127d",
            "feature_dimension": 127,
            "n_samples": 30,
            "n_classes": 3,
            "knn_k": 3,
            "knn_weights": "distance",
            "knn_metric": "euclidean",
            "confidence_threshold": 0.8,
            "distance_threshold": 0.55,
            "margin_threshold": 0.15,
            "label_map": {"Gesture_0": 0, "Gesture_1": 1, "Gesture_2": 2},
            "inv_label_map": {"0": "Gesture_0", "1": "Gesture_1", "2": "Gesture_2"},
            "weights_checksum": "f" * 64,
            "metadata_checksum": "e" * 64,
        }
        fake_client.download_model_artifact.return_value = (b"corrupt-bytes", {})

        with self.assertRaises(ModelValidationError):
            self.model_sync.download_and_activate_remote(self.u1, fake_client, "remote-bad-1")

        # User 1's existing local model and active DB row remain untouched & functional
        reloaded = KNNModelManager(base_model_dir=self.models_dir, user_id=self.u1)
        pred_after, conf_after = reloaded.predict(X[0])
        self.assertEqual((pred_after, conf_after), (baseline_pred, baseline_conf))
        active_row = self.model_sync._get_active_local_record(self.u1)
        self.assertEqual(active_row["id"], orig_art_id)
        self.assertEqual(active_row["is_active"], 1)

    def test_coordinator_account_switching_and_session_generation_guard(self):
        coord = SyncCoordinator(
            db_manager=self.db,
            base_model_dir=self.models_dir,
            keystore=self.ks,
            allow_insecure_localhost=True,
        )
        coord.start_for_user(self.u1)
        gen1 = coord.session_generation
        coord.stop_for_logout()
        coord.start_for_user(self.u2)
        gen2 = coord.session_generation
        self.assertGreater(gen2, gen1)
        coord.stop_for_logout()

    def test_desktop_modules_compile_and_stale_queue_events_are_ignored(self):
        import importlib
        import queue

        # Verify desktop integration modules import cleanly without side-effect network calls
        for mod_name in ("main", "modules.sync_panel", "modules.settings_module", "modules.knn_training"):
            mod = importlib.import_module(mod_name)
            self.assertIsNotNone(mod)

        # Verify session_generation guard drops cross-user stale queue events
        coord = SyncCoordinator(
            db_manager=self.db,
            base_model_dir=self.models_dir,
            keystore=self.ks,
            allow_insecure_localhost=True,
        )
        coord.start_for_user(self.u1)
        gen1 = coord.session_generation
        coord.ui_queue.put({"type": "MODEL_ACTIVATED", "local_user_id": self.u1, "session_generation": gen1})
        coord.stop_for_logout()  # Bumps generation & drains stale events
        with self.assertRaises(queue.Empty):
            coord.ui_queue.get_nowait()


if __name__ == "__main__":
    unittest.main()
