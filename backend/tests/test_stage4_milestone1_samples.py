import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import override_settings
from rest_framework.test import APILiveServerTestCase, APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from gestures.models import Gesture, GestureSample
from gestures.serializers import GestureSampleSerializer
from signassist.database import DatabaseManager
from signassist.knn_model import KNNModelManager
from signassist.sync.auth_manager import CloudAuthManager
from signassist.sync.engine import SyncEngine
from signassist.sync.keystore import KeyStore
from signassist.sync.sample_sync import (
    COORDINATE_SPACE_PIXEL_V2,
    extract_sample_feature_vector,
)

User = get_user_model()


def _make_pixel_hand(ox: int, oy: int, scale: int, z_base: float, off_frame_tip: bool = False):
    pts = [
        [
            int(ox + ((i * 7) % 5 - 2) * scale + i * 2),
            int(oy + ((i * 3) % 5 - 2) * scale - i * 3),
            float(z_base + (i - 10) * 0.004321),
        ]
        for i in range(21)
    ]
    if off_frame_tip:
        pts[8] = [-41, 650, -0.087654321]
    return pts


class SampleV2SerializerAndConstraintTests(APITestCase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(email="sv2_owner@example.com", password="Password123!")
        self.gesture = Gesture.objects.create(user=self.user, name="Wave")
        self.other = User.objects.create_user(email="sv2_other@example.com", password="Password123!")
        self.other_gesture = Gesture.objects.create(user=self.other, name="Pinch")
        self.token = str(RefreshToken.for_user(self.user).access_token)
        self.auth_headers = {"HTTP_AUTHORIZATION": f"Bearer {self.token}"}

    def auth_post(self, url, data):
        return self.client.post(url, data, format="json", **self.auth_headers)

    def test_default_normalized_unit_validation_preserved(self):
        # Missing coordinate_space defaults to normalized_unit and rejects >1.0
        bad = self.auth_post(
            "/api/v1/gestures/samples/",
            {
                "gesture_id": self.gesture.id,
                "landmarks_json": [[[120, 240, -0.01] for _ in range(21)]],
            },
        )
        self.assertEqual(bad.status_code, 400)

        good = self.auth_post(
            "/api/v1/gestures/samples/",
            {
                "gesture_id": self.gesture.id,
                "landmarks_json": [[[0.25, 0.5, -0.01] for _ in range(21)]],
            },
        )
        self.assertEqual(good.status_code, 201)
        self.assertEqual(good.data["coordinate_space"], "normalized_unit")
        self.assertIsNone(good.data["capture_width"])
        self.assertIsNone(good.data["capture_height"])

    def test_pixel_v2_validation_accepts_off_frame_and_rejects_bad_dims_or_floats(self):
        # 1. Valid pixel_int_z_float including negative off-frame pixel coords
        hand = _make_pixel_hand(240, 220, 14, -0.02, off_frame_tip=True)
        resp = self.auth_post(
            "/api/v1/gestures/samples/",
            {
                "gesture_id": self.gesture.id,
                "coordinate_space": "pixel_int_z_float",
                "capture_width": 640,
                "capture_height": 480,
                "landmarks_json": [hand],
            },
        )
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["coordinate_space"], "pixel_int_z_float")
        self.assertEqual(resp.data["capture_width"], 640)
        self.assertEqual(resp.data["capture_height"], 480)

        # 2. Reject missing capture dims
        no_dims = self.auth_post(
            "/api/v1/gestures/samples/",
            {
                "gesture_id": self.gesture.id,
                "coordinate_space": "pixel_int_z_float",
                "landmarks_json": [hand],
            },
        )
        self.assertEqual(no_dims.status_code, 400)

        # 3. Reject float pixel x coordinate
        float_hand = [[float(x) + 0.25, y, z] for x, y, z in hand]
        bad_float = self.auth_post(
            "/api/v1/gestures/samples/",
            {
                "gesture_id": self.gesture.id,
                "coordinate_space": "pixel_int_z_float",
                "capture_width": 640,
                "capture_height": 480,
                "landmarks_json": [float_hand],
            },
        )
        self.assertEqual(bad_float.status_code, 400)

        # 4. Reject pixel coordinate beyond [-dim, 2*dim]
        oob_hand = list(hand)
        oob_hand[0] = [1400, 200, 0.0]
        bad_oob = self.auth_post(
            "/api/v1/gestures/samples/",
            {
                "gesture_id": self.gesture.id,
                "coordinate_space": "pixel_int_z_float",
                "capture_width": 640,
                "capture_height": 480,
                "landmarks_json": [oob_hand],
            },
        )
        self.assertEqual(bad_oob.status_code, 400)

    def test_db_check_constraint_enforces_dims_for_pixel_v2(self):
        with self.assertRaises(IntegrityError):
            GestureSample.objects.create(
                user=self.user,
                gesture=self.gesture,
                landmarks_json=[_make_pixel_hand(200, 200, 10, -0.01)],
                coordinate_space="pixel_int_z_float",
                capture_width=None,
                capture_height=None,
            )


class LiveMultiDeviceSampleV2ParityIntegrationTests(APILiveServerTestCase):
    """
    Real HTTP + PostgreSQL multi-device test proving Device A -> PostgreSQL -> Device B
    lossless Sample Sync v2 with exact 0.0 float32 127D feature drift, identical KNN
    training & inference, and strict isolation of historical & foreign normalized samples.
    """

    def setUp(self):
        super().setUp()
        self.media_dir = tempfile.mkdtemp(prefix="sa_m41_media_")
        self._media_override = override_settings(MEDIA_ROOT=self.media_dir)
        self._media_override.enable()

        self.cloud_u1 = User.objects.create_user(
            email="m41_u1@signassist.local",
            password="CloudPassword123!",
            display_name="M41 User 1",
        )
        self.cloud_u2 = User.objects.create_user(
            email="m41_u2@signassist.local",
            password="CloudPassword123!",
            display_name="M41 User 2",
        )

        self.dir_a = tempfile.mkdtemp(prefix="sa_m41_a_")
        self.dir_b = tempfile.mkdtemp(prefix="sa_m41_b_")
        self.dir_c = tempfile.mkdtemp(prefix="sa_m41_c_")

        self.db_a = DatabaseManager(db_path=os.path.join(self.dir_a, "a.db"))
        self.db_b = DatabaseManager(db_path=os.path.join(self.dir_b, "b.db"))
        self.db_c = DatabaseManager(db_path=os.path.join(self.dir_c, "c.db"))

        self.uid_a, _ = self.db_a.register_user("alice_a", "LocalPass1!")
        self.uid_b, _ = self.db_b.register_user("alice_b", "LocalPass1!")
        self.uid_c, _ = self.db_c.register_user("bob_c", "LocalPass1!")

        self.ks_a = KeyStore(store_dir=os.path.join(self.dir_a, "ks"), prefer_os_credman=False)
        self.ks_b = KeyStore(store_dir=os.path.join(self.dir_b, "ks"), prefer_os_credman=False)
        self.ks_c = KeyStore(store_dir=os.path.join(self.dir_c, "ks"), prefer_os_credman=False)

        self.auth_a = CloudAuthManager(self.db_a, keystore=self.ks_a, allow_insecure_localhost=True)
        self.auth_b = CloudAuthManager(self.db_b, keystore=self.ks_b, allow_insecure_localhost=True)
        self.auth_c = CloudAuthManager(self.db_c, keystore=self.ks_c, allow_insecure_localhost=True)

        self.auth_a.link_account(self.uid_a, self.live_server_url, "m41_u1@signassist.local", "CloudPassword123!", "DevA")
        self.auth_b.link_account(self.uid_b, self.live_server_url, "m41_u1@signassist.local", "CloudPassword123!", "DevB")
        self.auth_c.link_account(self.uid_c, self.live_server_url, "m41_u2@signassist.local", "CloudPassword123!", "DevC")

        self.engine_a = SyncEngine(self.db_a, self.auth_a, enable_sample_sync=True)
        self.engine_b = SyncEngine(self.db_b, self.auth_b, enable_sample_sync=True)
        self.engine_c = SyncEngine(self.db_c, self.auth_c, enable_sample_sync=True)

    def tearDown(self):
        for db in (self.db_a, self.db_b, self.db_c):
            db.shutdown()
        self._media_override.disable()
        for d in (self.media_dir, self.dir_a, self.dir_b, self.dir_c):
            shutil.rmtree(d, ignore_errors=True)
        super().tearDown()

    def test_cross_device_sample_sync_v2_knn_parity_and_isolation(self):
        # Device A creates two gestures: single-hand 640x480 and dual-hand 1280x720 w/ off-frame landmarks
        ga_1, _ = self.db_a.create_gesture(self.uid_a, "ALPHA", "single", "Single hand pixel")
        ga_2, _ = self.db_a.create_gesture(self.uid_a, "BETA_TWO", "double", "Two hand off-frame")

        samples_1 = [
            [_make_pixel_hand(280 + i * 2, 220 + i, 12, -0.02 + i * 0.001)]
            for i in range(4)
        ]
        samples_2 = [
            [
                _make_pixel_hand(180 + i * 2, 290, 15, -0.04, off_frame_tip=True),
                _make_pixel_hand(820 - i * 2, 300, 15, 0.015),
            ]
            for i in range(4)
        ]

        self.assertEqual(
            self.db_a.add_gesture_samples_bulk(
                ga_1,
                samples_1,
                user_id=self.uid_a,
                capture_dims=(640, 480),
                coordinate_space=COORDINATE_SPACE_PIXEL_V2,
            ),
            4,
        )
        self.assertEqual(
            self.db_a.add_gesture_samples_bulk(
                ga_2,
                samples_2,
                user_id=self.uid_a,
                capture_dims=(1280, 720),
                coordinate_space=COORDINATE_SPACE_PIXEL_V2,
            ),
            4,
        )

        # Also add a historical dimensionless sample locally on Device A; it MUST NOT be synced
        hist_id = self.db_a.add_gesture_sample(
            ga_1,
            [_make_pixel_hand(300, 240, 11, -0.01)],
            user_id=self.uid_a,
            capture_width=None,
            capture_height=None,
            coordinate_space=None,
        )
        self.assertIsNotNone(hist_id)

        # Push from Device A
        sum_a = self.engine_a.sync_once(self.uid_a)
        self.assertEqual(sum_a["status"], "SYNCED")
        self.assertTrue(sum_a["sample_sync_enabled"])
        self.assertEqual(sum_a["pushed"], 10)  # 2 gestures + 8 v2 samples (NOT the historical sample!)

        # Inject a foreign normalized_unit REST sample into Django for ALPHA to prove B isolates it
        pg_alpha = Gesture.objects.get(user=self.cloud_u1, name="ALPHA")
        GestureSample.objects.create(
            user=self.cloud_u1,
            gesture=pg_alpha,
            landmarks_json=[[[0.2, 0.3, -0.01] for _ in range(21)]],
            coordinate_space="normalized_unit",
        )
        self.assertEqual(GestureSample.objects.filter(user=self.cloud_u1, gesture=pg_alpha).count(), 5)

        # Device B syncs metadata, then lazy-pulls samples for both gestures
        sum_b = self.engine_b.sync_once(self.uid_b)
        self.assertEqual(sum_b["pulled_gestures"], 2)

        g_b_rows = {g["name"]: g for g in self.db_b.get_user_gestures(self.uid_b)}
        pull_1 = self.engine_b.pull_gesture_samples(self.uid_b, g_b_rows["ALPHA"]["uuid"])
        pull_2 = self.engine_b.pull_gesture_samples(self.uid_b, g_b_rows["BETA_TWO"]["uuid"])

        self.assertEqual(pull_1["pulled"], 4)
        self.assertEqual(pull_1["skipped_incompatible"], 1)  # foreign normalized_unit rejected cleanly
        self.assertEqual(pull_2["pulled"], 4)
        self.assertEqual(pull_2["skipped_incompatible"], 0)

        # Second pull on Device B is idempotent
        pull_1_again = self.engine_b.pull_gesture_samples(self.uid_b, g_b_rows["ALPHA"]["uuid"])
        self.assertEqual(pull_1_again["pulled"], 0)
        self.assertEqual(pull_1_again["already_present"], 4)

        # Device C (Cloud User 2) cannot see any of User 1's gestures or samples
        sum_c = self.engine_c.sync_once(self.uid_c)
        self.assertEqual(sum_c["pulled_gestures"], 0)
        self.assertEqual(self.db_c.get_user_gestures(self.uid_c), [])

        # Verify bit-exact 127D feature vector parity & identical KNN prediction between Device A and Device B
        g_a_rows = {g["name"]: g for g in self.db_a.get_user_gestures(self.uid_a)}
        xa, ya = [], []
        xb, yb = [], []

        for gname in ("ALPHA", "BETA_TWO"):
            # Only compare v2 synced samples on A (exclude historical local-only row)
            sa = [
                s for s in self.db_a.get_gesture_samples(g_a_rows[gname]["id"], user_id=self.uid_a)
                if s["coordinate_space"] == COORDINATE_SPACE_PIXEL_V2
            ]
            sb = self.db_b.get_gesture_samples(g_b_rows[gname]["id"], user_id=self.uid_b)
            self.assertEqual(len(sa), 4)
            self.assertEqual(len(sb), 4)

            by_uuid_b = {row["uuid"]: row for row in sb}
            for row_a in sa:
                row_b = by_uuid_b[row_a["uuid"]]
                self.assertEqual(row_a["landmarks"], row_b["landmarks"])
                self.assertEqual(row_a["capture_width"], row_b["capture_width"])
                self.assertEqual(row_a["capture_height"], row_b["capture_height"])

                fa = extract_sample_feature_vector(row_a["landmarks"])
                fb = extract_sample_feature_vector(row_b["landmarks"])
                self.assertTrue(np.array_equal(fa, fb))
                xa.append(fa)
                ya.append(gname)
                xb.append(fb)
                yb.append(gname)

        knn_a = KNNModelManager(base_model_dir=self.dir_a, user_id=self.uid_a)
        knn_b = KNNModelManager(base_model_dir=self.dir_b, user_id=self.uid_b)
        res_a = knn_a.train(xa, ya, k=3)
        res_b = knn_b.train(xb, yb, k=3)
        self.assertEqual(res_a["accuracy"], res_b["accuracy"])
        self.assertEqual(res_a["sample_count"], 8)
        self.assertEqual(res_b["sample_count"], 8)

        probe_alpha = extract_sample_feature_vector(samples_1[1])
        probe_beta = extract_sample_feature_vector(samples_2[2])

        out_a1, conf_a1 = knn_a.predict(probe_alpha)
        out_b1, conf_b1 = knn_b.predict(probe_alpha)
        dist_a1, _ = knn_a.model.kneighbors(probe_alpha.reshape(1, -1), n_neighbors=1)
        dist_b1, _ = knn_b.model.kneighbors(probe_alpha.reshape(1, -1), n_neighbors=1)
        self.assertEqual(out_a1, "ALPHA")
        self.assertEqual(out_a1, out_b1)
        self.assertAlmostEqual(conf_a1, conf_b1, places=7)
        self.assertEqual(float(dist_a1[0][0]), float(dist_b1[0][0]))

        out_a2, conf_a2 = knn_a.predict(probe_beta)
        out_b2, conf_b2 = knn_b.predict(probe_beta)
        dist_a2, _ = knn_a.model.kneighbors(probe_beta.reshape(1, -1), n_neighbors=1)
        dist_b2, _ = knn_b.model.kneighbors(probe_beta.reshape(1, -1), n_neighbors=1)
        self.assertEqual(out_a2, "BETA_TWO")
        self.assertEqual(out_a2, out_b2)
        self.assertAlmostEqual(conf_a2, conf_b2, places=7)
        self.assertEqual(float(dist_a2[0][0]), float(dist_b2[0][0]))
