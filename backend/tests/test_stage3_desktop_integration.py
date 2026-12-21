import os
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APILiveServerTestCase

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from signassist.database import DatabaseManager
from signassist.knn_model import KNNModelManager
from signassist.sync.api_client import DeviceRevokedError
from signassist.sync.auth_manager import CloudAuthManager
from signassist.sync.engine import SyncEngine
from signassist.sync.keystore import KeyStore
from signassist.sync.model_sync import ModelSyncService

User = get_user_model()


class LiveDesktopBackendSyncIntegrationTests(APILiveServerTestCase):
    """
    Real HTTP + PostgreSQL end-to-end integration tests exercising desktop
    DatabaseManager, KeyStore (DPAPI), DesktopDeviceHMACSigner, CloudAuthManager,
    SyncEngine, and ModelSyncService against live Django REST endpoints.
    """

    def setUp(self):
        super().setUp()
        self.media_dir = tempfile.mkdtemp(prefix="sa_e2e_media_")
        self._media_override = override_settings(MEDIA_ROOT=self.media_dir)
        self._media_override.enable()

        self.cloud_u1 = User.objects.create_user(
            email="u1_cloud@signassist.local",
            password="CloudPassword123!",
            display_name="Cloud User One",
        )
        self.cloud_u2 = User.objects.create_user(
            email="u2_cloud@signassist.local",
            password="CloudPassword123!",
            display_name="Cloud User Two",
        )

        # Device A, Device B (for Cloud User 1), and Device C (for Cloud User 2)
        self.dir_a = tempfile.mkdtemp(prefix="sa_dev_a_")
        self.dir_b = tempfile.mkdtemp(prefix="sa_dev_b_")
        self.dir_c = tempfile.mkdtemp(prefix="sa_dev_c_")

        self.db_a = DatabaseManager(db_path=os.path.join(self.dir_a, "dev_a.db"))
        self.db_b = DatabaseManager(db_path=os.path.join(self.dir_b, "dev_b.db"))
        self.db_c = DatabaseManager(db_path=os.path.join(self.dir_c, "dev_c.db"))

        self.uid_a, _ = self.db_a.register_user("alice_a", "LocalPass1!")
        self.uid_b, _ = self.db_b.register_user("alice_b", "LocalPass1!")
        self.uid_c, _ = self.db_c.register_user("bob_c", "LocalPass1!")

        self.ks_a = KeyStore(store_dir=os.path.join(self.dir_a, "ks"), prefer_os_credman=False)
        self.ks_b = KeyStore(store_dir=os.path.join(self.dir_b, "ks"), prefer_os_credman=False)
        self.ks_c = KeyStore(store_dir=os.path.join(self.dir_c, "ks"), prefer_os_credman=False)

        self.auth_a = CloudAuthManager(self.db_a, keystore=self.ks_a, allow_insecure_localhost=True)
        self.auth_b = CloudAuthManager(self.db_b, keystore=self.ks_b, allow_insecure_localhost=True)
        self.auth_c = CloudAuthManager(self.db_c, keystore=self.ks_c, allow_insecure_localhost=True)

        self.models_a = os.path.join(self.dir_a, "models")
        self.models_b = os.path.join(self.dir_b, "models")
        self.models_c = os.path.join(self.dir_c, "models")

        self.ms_a = ModelSyncService(self.db_a, base_model_dir=self.models_a)
        self.ms_b = ModelSyncService(self.db_b, base_model_dir=self.models_b)
        self.ms_c = ModelSyncService(self.db_c, base_model_dir=self.models_c)

        self.engine_a = SyncEngine(self.db_a, self.auth_a, model_sync_service=self.ms_a)
        self.engine_b = SyncEngine(self.db_b, self.auth_b, model_sync_service=self.ms_b)
        self.engine_c = SyncEngine(self.db_c, self.auth_c, model_sync_service=self.ms_c)

    def tearDown(self):
        for db in (self.db_a, self.db_b, self.db_c):
            db.shutdown()
        self._media_override.disable()
        for d in (self.media_dir, self.dir_a, self.dir_b, self.dir_c):
            shutil.rmtree(d, ignore_errors=True)
        super().tearDown()

    def test_two_users_multi_device_sync_models_conflicts_rotation_and_revocation(self):
        base_url = self.live_server_url

        # 1. Link Device A and Device B to Cloud User 1; Device C to Cloud User 2
        info_a = self.auth_a.link_account(self.uid_a, base_url, "u1_cloud@signassist.local", "CloudPassword123!", "Rig-A")
        info_b = self.auth_b.link_account(self.uid_b, base_url, "u1_cloud@signassist.local", "CloudPassword123!", "Laptop-B")
        info_c = self.auth_c.link_account(self.uid_c, base_url, "u2_cloud@signassist.local", "CloudPassword123!", "Rig-C")
        self.assertNotEqual(info_a["device_uuid"], info_b["device_uuid"])

        # 2. Device A creates gestures, mappings, and trains a 127D KNN model
        gid_palm, _ = self.db_a.create_gesture(self.uid_a, "OpenPalm", "single", "Open hand")
        gid_fist, _ = self.db_a.create_gesture(self.uid_a, "Fist", "single", "Closed fist")
        self.assertTrue(self.db_a.save_action_mapping(self.uid_a, gid_palm, "Keyboard", "Copy"))
        self.assertTrue(self.db_a.save_action_mapping(self.uid_a, gid_fist, "Mouse", "Left Click"))

        rng = np.random.RandomState(10)
        X = np.zeros((24, 127), dtype=np.float32)
        y_names = []
        for i in range(24):
            cls_idx = i % 2
            y_names.append("OpenPalm" if cls_idx == 0 else "Fist")
            X[i] = rng.normal(loc=float(cls_idx) * 3.0, scale=0.05, size=127).astype(np.float32)

        knn_a = KNNModelManager(base_model_dir=self.models_a, user_id=self.uid_a)
        knn_a.train(X, y_names, k=3, test_size=0.2)
        self.ms_a.record_local_trained_model(self.uid_a, device_uuid=info_a["device_uuid"])
        pred_a, conf_a = knn_a.predict(X[0])

        # 3. Sync Device A -> pushes gestures/mappings & uploads/validates/activates NPZ model
        sum_a = self.engine_a.sync_once(self.uid_a)
        self.assertEqual(sum_a["status"], "SYNCED")
        self.assertEqual(sum_a["pushed"], 4)
        self.assertEqual(sum_a["model_sync"]["action"], "uploaded")
        self.assertTrue(sum_a["model_sync"]["server_active"])

        # 4. Sync Device B -> pulls gestures, mappings & downloads/reconstructs NPZ model
        sum_b = self.engine_b.sync_once(self.uid_b)
        self.assertEqual(sum_b["status"], "SYNCED")
        self.assertEqual(sum_b["pulled_gestures"], 2)
        self.assertEqual(sum_b["pulled_mappings"], 2)
        self.assertEqual(sum_b["model_sync"]["action"], "downloaded")
        self.assertTrue(sum_b["model_sync"]["activated"])

        knn_b = KNNModelManager(base_model_dir=self.models_b, user_id=self.uid_b)
        pred_b, conf_b = knn_b.predict(X[0])
        self.assertEqual((pred_b, round(conf_b, 5)), (pred_a, round(conf_a, 5)))

        # Device B second sync is no-op up_to_date
        sum_b2 = self.engine_b.sync_once(self.uid_b)
        self.assertEqual(sum_b2["model_sync"]["action"], "up_to_date")

        # 5. Cross-user isolation: Device C (User 2) syncs and sees ZERO gestures/models from User 1
        sum_c = self.engine_c.sync_once(self.uid_c)
        self.assertEqual(sum_c["pulled_gestures"], 0)
        self.assertEqual(self.db_c.get_user_gestures(self.uid_c), [])
        knn_c = KNNModelManager(base_model_dir=self.models_c, user_id=self.uid_c)
        self.assertIsNone(knn_c.model)

        # 6. Offline name collision aliasing & delete tombstone propagation
        gid_alias_b, _ = self.db_b.create_gesture(self.uid_b, "OpenPalm", "single", "Alias check")
        sum_b3 = self.engine_b.sync_once(self.uid_b)
        self.assertEqual(sum_b3["status"], "SYNCED")

        # Device A deletes Fist -> Device B deletes Fist after pull
        self.assertTrue(self.db_a.delete_gesture(gid_fist, user_id=self.uid_a))
        self.engine_a.sync_once(self.uid_a)
        sum_b4 = self.engine_b.sync_once(self.uid_b)
        self.assertGreaterEqual(sum_b4["tombstones_applied"], 1)
        b_names = {g["name"] for g in self.db_b.get_user_gestures(self.uid_b)}
        self.assertNotIn("Fist", b_names)
        self.assertIn("OpenPalm", b_names)

        # 7. Two-phase HMAC key rotation live on Device A
        rot = self.auth_a.rotate_device_secret(self.uid_a)
        self.assertEqual(rot["key_version"], 2)
        self.assertEqual(self.engine_a.sync_once(self.uid_a)["status"], "SYNCED")

        # 8. Device revocation on server blocks Device B cleanly
        from devices.models import Device
        Device.objects.filter(id=info_b["device_uuid"]).update(is_active=False)
        with self.assertRaises(DeviceRevokedError):
            self.engine_b.sync_once(self.uid_b)
        self.assertEqual(self.auth_b.get_device_credentials(self.uid_b)["is_revoked"], 1)
