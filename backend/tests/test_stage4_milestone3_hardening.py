import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import timedelta
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core import checks
from django.core.exceptions import ImproperlyConfigured
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APILiveServerTestCase
from rest_framework_simplejwt.tokens import RefreshToken

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from config.settings import DEV_FALLBACK_DEVICE_MASTER_KEY, validate_production_secrets
from devices.authentication import DeviceHMACSigner
from devices.models import Device
from gestures.models import Gesture, GestureMapping, GestureSample
from idempotency.models import IdempotencyRecord, OutboxMessage, TombstoneCompactionCheckpoint
from model_artifacts.models import ModelArtifact
from signassist.database import DatabaseManager
from signassist.knn_model import KNNModelManager
from signassist.sync.auth_manager import CloudAuthManager
from signassist.sync.engine import SyncEngine
from signassist.sync.keystore import KeyStore
from signassist.sync.sample_sync import COORDINATE_SPACE_PIXEL_V2
from tests.helpers import generate_device_hmac_headers

import numpy as np


def _create_valid_npz_bytes(seed: int = 1):
    rng = np.random.default_rng(seed)
    X = rng.normal(size=(10, 127)).astype(np.float32)
    y = np.array([0] * 5 + [1] * 5, dtype=np.int32)
    pkg = KNNModelManager.build_npz_package(
        X=X,
        y_encoded=y,
        label_map={"Wave": 0, "Pinch": 1},
        inv_label_map={0: "Wave", 1: "Pinch"},
        knn_k=3,
        confidence_threshold=0.8,
        distance_threshold=0.55,
        margin_threshold=0.15,
    )
    return pkg["npz_bytes"], pkg["metadata"], pkg["weights_checksum"], pkg["metadata_checksum"]

User = get_user_model()


class ProductionSecretAndConfigHardeningTests(TestCase):
    def test_validate_production_secrets_rejects_missing_weak_or_dev_keys(self):
        strong_key = "xK9#pQ2!vL8$zR4@nM7^wJ5&yT1*bC6%qF3"

        # Dev / Testing bypasses strict prod refusal
        validate_production_secrets(
            debug=True,
            testing=False,
            secret_key="short",
            device_master_key="",
        )
        validate_production_secrets(
            debug=False,
            testing=True,
            secret_key="short",
            device_master_key=DEV_FALLBACK_DEVICE_MASTER_KEY,
        )

        # Missing DEVICE_MASTER_KEY in prod -> ImproperlyConfigured, secret not leaked
        with self.assertRaises(ImproperlyConfigured) as ctx1:
            validate_production_secrets(
                debug=False,
                testing=False,
                secret_key=strong_key,
                device_master_key="",
                allowed_hosts=["api.signassist.example"],
            )
        self.assertIn("DEVICE_MASTER_KEY", str(ctx1.exception))
        self.assertNotIn(strong_key, str(ctx1.exception))

        # Dev fallback DEVICE_MASTER_KEY explicitly rejected in prod
        with self.assertRaises(ImproperlyConfigured) as ctx2:
            validate_production_secrets(
                debug=False,
                testing=False,
                secret_key=strong_key,
                device_master_key=DEV_FALLBACK_DEVICE_MASTER_KEY,
                allowed_hosts=["api.signassist.example"],
            )
        self.assertNotIn(DEV_FALLBACK_DEVICE_MASTER_KEY, str(ctx2.exception))

        # Weak django-insecure SECRET_KEY rejected
        with self.assertRaises(ImproperlyConfigured):
            validate_production_secrets(
                debug=False,
                testing=False,
                secret_key="django-insecure-not-safe-for-prod-1234567890",
                device_master_key=strong_key,
                allowed_hosts=["api.signassist.example"],
            )

        # Wildcard ALLOWED_HOSTS rejected
        with self.assertRaises(ImproperlyConfigured):
            validate_production_secrets(
                debug=False,
                testing=False,
                secret_key=strong_key,
                device_master_key=strong_key,
                allowed_hosts=["*"],
            )

        # Explicit strong prod config passes
        validate_production_secrets(
            debug=False,
            testing=False,
            secret_key=strong_key,
            device_master_key="mP4!rT8#xW2$nK7@qV9^yB5&cL1*zJ6%dF3",
            allowed_hosts=["api.signassist.example"],
        )

    def test_signer_and_django_check_fail_closed_when_debug_false_without_master_key(self):
        strong_key = "xK9#pQ2!vL8$zR4@nM7^wJ5&yT1*bC6%qF3"
        with override_settings(
            DEBUG=False,
            TESTING=False,
            SECRET_KEY=strong_key,
            DEVICE_MASTER_KEY="",
            DEVICE_MASTER_KEYS={},
            ALLOWED_HOSTS=["api.signassist.example"],
        ):
            with self.assertRaises(ImproperlyConfigured):
                DeviceHMACSigner.get_master_key("v1")
            sec_errors = [
                e for e in checks.run_checks(tags=[checks.Tags.security]) if e.id == "devices.E001"
            ]
            self.assertEqual(len(sec_errors), 1)
            self.assertNotIn(strong_key, sec_errors[0].msg)

        with override_settings(
            DEBUG=False,
            TESTING=False,
            SECRET_KEY=strong_key,
            DEVICE_MASTER_KEY="mP4!rT8#xW2$nK7@qV9^yB5&cL1*zJ6%dF3",
            DEVICE_MASTER_KEYS={},
            ALLOWED_HOSTS=["api.signassist.example"],
            CACHES={
                "default": {
                    "BACKEND": "django.core.cache.backends.db.DatabaseCache",
                    "LOCATION": "signassist_cache",
                }
            },
        ):
            key = DeviceHMACSigner.get_master_key("v1")
            self.assertEqual(key, b"mP4!rT8#xW2$nK7@qV9^yB5&cL1*zJ6%dF3")
            sec_errors = [
                e for e in checks.run_checks(tags=[checks.Tags.security]) if e.id == "devices.E001"
            ]
            self.assertEqual(sec_errors, [])

    def test_startup_refuses_debug_false_without_device_master_key_in_subprocess(self):
        env = os.environ.copy()
        env["DEBUG"] = "False"
        env["DEVICE_MASTER_KEY"] = ""
        env.pop("PYTEST_CURRENT_TEST", None)
        proc = subprocess.run(
            [sys.executable, "-c", "import config.settings"],
            cwd=str(REPO_ROOT / "backend"),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("ImproperlyConfigured", proc.stderr)
        self.assertIn("DEVICE_MASTER_KEY", proc.stderr)


class DeterministicIdempotencyAndCursorCompactionTests(TestCase):
    def setUp(self):
        self.media_dir = tempfile.mkdtemp(prefix="sa_m43_media_")
        self._media_override = override_settings(MEDIA_ROOT=self.media_dir)
        self._media_override.enable()

        self.client = APIClient()
        self.user = User.objects.create_user(
            email="m43_user@signassist.local",
            password="StrongPassword123!",
            display_name="M43 User",
        )
        self.token = str(RefreshToken.for_user(self.user).access_token)
        self.auth_headers = {"HTTP_AUTHORIZATION": f"Bearer {self.token}"}
        self.device = Device.objects.create(
            user=self.user,
            device_name="M43 Device",
            device_type="desktop",
            secret_hash="a" * 64,
            is_active=True,
        )

    def tearDown(self):
        self._media_override.disable()
        shutil.rmtree(self.media_dir, ignore_errors=True)

    def test_model_upload_and_validate_support_deterministic_idempotency(self):
        npz_bytes, meta, _, _ = _create_valid_npz_bytes()
        meta_json = json.dumps(meta, sort_keys=True, separators=(",", ":"))
        idem_key = "det-upload-key-001"

        res1 = self.client.post(
            "/api/v1/model-artifacts/upload/",
            data={
                "device_id": str(self.device.id),
                "metadata_json": meta_json,
                "weights_file": SimpleUploadedFile("model.npz", npz_bytes, content_type="application/octet-stream"),
            },
            HTTP_X_IDEMPOTENCY_KEY=idem_key,
            **self.auth_headers,
        )
        self.assertEqual(res1.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(ModelArtifact.objects.filter(user=self.user).count(), 1)

        # Exact retry with same X-Idempotency-Key + same weights returns cached 202 without duplicate artifact
        res2 = self.client.post(
            "/api/v1/model-artifacts/upload/",
            data={
                "device_id": str(self.device.id),
                "metadata_json": meta_json,
                "weights_file": SimpleUploadedFile("model.npz", npz_bytes, content_type="application/octet-stream"),
            },
            HTTP_X_IDEMPOTENCY_KEY=idem_key,
            **self.auth_headers,
        )
        self.assertEqual(res2.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(res2.headers.get("Idempotent-Replay"), "true")
        self.assertEqual(res2.data["id"], res1.data["id"])
        self.assertEqual(ModelArtifact.objects.filter(user=self.user).count(), 1)

        # Reusing key with modified bytes returns 422
        other_bytes, other_meta, _, _ = _create_valid_npz_bytes(seed=99)
        res_mismatch = self.client.post(
            "/api/v1/model-artifacts/upload/",
            data={
                "device_id": str(self.device.id),
                "metadata_json": json.dumps(other_meta, sort_keys=True, separators=(",", ":")),
                "weights_file": SimpleUploadedFile("model.npz", other_bytes, content_type="application/octet-stream"),
            },
            HTTP_X_IDEMPOTENCY_KEY=idem_key,
            **self.auth_headers,
        )
        self.assertEqual(res_mismatch.status_code, status.HTTP_422_UNPROCESSABLE_ENTITY)

        # Validate endpoint idempotency replay
        val_url = f"/api/v1/model-artifacts/{res1.data['id']}/validate/"
        v1 = self.client.post(val_url, {}, format="json", HTTP_X_IDEMPOTENCY_KEY="val-key-1", **self.auth_headers)
        v2 = self.client.post(val_url, {}, format="json", HTTP_X_IDEMPOTENCY_KEY="val-key-1", **self.auth_headers)
        self.assertEqual(v1.status_code, 200)
        self.assertEqual(v2.status_code, 200)
        self.assertEqual(v2.headers.get("Idempotent-Replay"), "true")

    def test_compact_tombstones_and_stale_cursor_detection(self):
        # Create two tombstones: one recent SENT (kept), one old SENT (>35d, compacted), one old PENDING (kept)
        g_uuid_recent = str(uuid.uuid4())
        g_uuid_old = str(uuid.uuid4())
        g_uuid_pending = str(uuid.uuid4())

        t_recent = OutboxMessage.objects.create(
            user=self.user, event_type="gesture.deleted", payload={"uuid": g_uuid_recent}, dedup_key="k1", status="SENT"
        )
        t_old = OutboxMessage.objects.create(
            user=self.user, event_type="gesture.deleted", payload={"uuid": g_uuid_old}, dedup_key="k2", status="SENT"
        )
        t_pend = OutboxMessage.objects.create(
            user=self.user, event_type="mapping.deleted", payload={"uuid": g_uuid_pending}, dedup_key="k3", status="PENDING"
        )
        old_dt = timezone.now() - timedelta(days=40)
        OutboxMessage.objects.filter(id__in=[t_old.id, t_pend.id]).update(created_at=old_dt)

        # Device pulled 35 days ago -> must be flagged requires_full_resync
        pull_url = reverse("sync:sync-pull")
        first_headers = generate_device_hmac_headers(
            self.device, "GET", pull_url, query_params={"device_id": str(self.device.id)}
        )
        r_init = self.client.get(pull_url, {"device_id": str(self.device.id)}, **self.auth_headers, **first_headers)
        self.assertEqual(r_init.status_code, 200)
        self.assertTrue(r_init.data["full_snapshot"])

        Device.objects.filter(id=self.device.id).update(
            last_cursor_timestamp=old_dt, last_sync_pull_at=old_dt
        )

        # Dry-run leaves DB untouched
        call_command("compact_tombstones", "--retention-days", "30", "--dry-run")
        self.assertTrue(OutboxMessage.objects.filter(id=t_old.id).exists())

        # Actual compaction deletes ONLY expired SENT tombstone & sets checkpoint + requires_full_resync
        call_command("compact_tombstones", "--retention-days", "30")
        self.assertFalse(OutboxMessage.objects.filter(id=t_old.id).exists())
        self.assertTrue(OutboxMessage.objects.filter(id=t_recent.id).exists())
        self.assertTrue(OutboxMessage.objects.filter(id=t_pend.id).exists())
        self.device.refresh_from_db()
        self.assertTrue(self.device.requires_full_resync)
        self.assertIsNotNone(TombstoneCompactionCheckpoint.objects.get(key="global").compacted_before)

        # Pull with old or malformed cursor returns 410 CURSOR_STALE
        stale_cursor = (timezone.now() - timedelta(days=35)).isoformat()
        h_stale = generate_device_hmac_headers(
            self.device,
            "GET",
            pull_url,
            query_params={"device_id": str(self.device.id), "cursor": stale_cursor},
        )
        r_stale = self.client.get(
            pull_url, {"device_id": str(self.device.id), "cursor": stale_cursor}, **self.auth_headers, **h_stale
        )
        self.assertEqual(r_stale.status_code, status.HTTP_410_GONE)
        self.assertEqual(r_stale.data["code"], "CURSOR_STALE")
        self.assertTrue(r_stale.data["requires_full_resync"])

        # Resetting to empty cursor recovers cleanly & clears requires_full_resync
        h_reset = generate_device_hmac_headers(
            self.device, "GET", pull_url, query_params={"device_id": str(self.device.id)}
        )
        r_reset = self.client.get(pull_url, {"device_id": str(self.device.id)}, **self.auth_headers, **h_reset)
        self.assertEqual(r_reset.status_code, 200)
        self.device.refresh_from_db()
        self.assertFalse(self.device.requires_full_resync)


class LiveEndToEndStaleCursorResyncTests(APILiveServerTestCase):
    def setUp(self):
        super().setUp()
        self.media_dir = tempfile.mkdtemp(prefix="sa_m43_live_media_")
        self._media_override = override_settings(MEDIA_ROOT=self.media_dir)
        self._media_override.enable()

        self.cloud_user = User.objects.create_user(
            email="m43_live@signassist.local",
            password="CloudPassword123!",
            display_name="Live M43 User",
        )
        self.dir_a = tempfile.mkdtemp(prefix="sa_m43_a_")
        self.dir_b = tempfile.mkdtemp(prefix="sa_m43_b_")
        self.db_a = DatabaseManager(db_path=os.path.join(self.dir_a, "a.db"))
        self.db_b = DatabaseManager(db_path=os.path.join(self.dir_b, "b.db"))
        self.uid_a, _ = self.db_a.register_user("alice_a", "LocalPass1!")
        self.uid_b, _ = self.db_b.register_user("alice_b", "LocalPass1!")

        self.ks_a = KeyStore(store_dir=os.path.join(self.dir_a, "ks"), prefer_os_credman=False)
        self.ks_b = KeyStore(store_dir=os.path.join(self.dir_b, "ks"), prefer_os_credman=False)
        self.auth_a = CloudAuthManager(self.db_a, keystore=self.ks_a, allow_insecure_localhost=True)
        self.auth_b = CloudAuthManager(self.db_b, keystore=self.ks_b, allow_insecure_localhost=True)

        self.auth_a.link_account(self.uid_a, self.live_server_url, "m43_live@signassist.local", "CloudPassword123!", "DevA")
        self.auth_b.link_account(self.uid_b, self.live_server_url, "m43_live@signassist.local", "CloudPassword123!", "DevB")

        self.engine_a = SyncEngine(self.db_a, self.auth_a, enable_sample_sync=True)
        self.engine_b = SyncEngine(self.db_b, self.auth_b, enable_sample_sync=True)

    def tearDown(self):
        self.db_a.shutdown()
        self.db_b.shutdown()
        self._media_override.disable()
        for d in (self.media_dir, self.dir_a, self.dir_b):
            shutil.rmtree(d, ignore_errors=True)
        super().tearDown()

    def test_stale_cursor_triggers_full_resync_and_prevents_deleted_reappearance(self):
        # 1. Device A creates KEEP and DELETE_ME gestures + mapping + 2 v2 samples, pushes to server
        ga_keep, _ = self.db_a.create_gesture(self.uid_a, "KEEP", "single", "")
        ga_del, _ = self.db_a.create_gesture(self.uid_a, "DELETE_ME", "single", "")
        self.db_a.save_action_mapping(self.uid_a, ga_del, "Keyboard", "Copy")

        hand = [[240 + i, 220 - i, -0.02] for i in range(21)]
        s_keep = self.db_a.add_gesture_sample(
            ga_keep, [hand], user_id=self.uid_a, capture_width=640, capture_height=480, coordinate_space=COORDINATE_SPACE_PIXEL_V2
        )
        s_del = self.db_a.add_gesture_sample(
            ga_keep, [hand], user_id=self.uid_a, capture_width=640, capture_height=480, coordinate_space=COORDINATE_SPACE_PIXEL_V2
        )
        self.assertIsNotNone(s_keep)
        self.assertIsNotNone(s_del)

        self.engine_a.sync_once(self.uid_a)
        self.engine_b.sync_once(self.uid_b)
        g_b_keep = [g for g in self.db_b.get_user_gestures(self.uid_b) if g["name"] == "KEEP"][0]
        self.engine_b.pull_gesture_samples(self.uid_b, g_b_keep["uuid"])
        self.assertEqual(len(self.db_b.get_gesture_samples(g_b_keep["id"], user_id=self.uid_b)), 2)

        # Also add a historical local-only sample on Device B that MUST survive full resync untouched
        hist_b = self.db_b.add_gesture_sample(g_b_keep["id"], [hand], user_id=self.uid_b)
        self.assertIsNotNone(hist_b)

        # 2. Server deletes DELETE_ME (plus its mapping) and s_del; compacts tombstones past retention
        self.db_a.delete_gesture(ga_del, user_id=self.uid_a)
        s_del_uuid = self.db_a.get_gesture_samples(ga_keep, user_id=self.uid_a)[1]["uuid"]
        GestureSample.objects.filter(user=self.cloud_user, uuid=s_del_uuid).delete()
        OutboxMessage.objects.create(
            user=self.cloud_user,
            event_type="sample.deleted",
            payload={"uuid": s_del_uuid},
            dedup_key=f"manual-sdel-{s_del_uuid}",
            status="SENT",
        )
        self.engine_a.sync_once(self.uid_a)

        # Simulate >40 days offline for Device B and compact SENT tombstones
        call_command("process_outbox", "--once")
        old_dt = timezone.now() - timedelta(days=40)
        OutboxMessage.objects.filter(
            user=self.cloud_user,
            event_type__in=["gesture.deleted", "mapping.deleted", "sample.deleted"],
        ).update(created_at=old_dt, status="SENT")
        Device.objects.filter(user=self.cloud_user, device_name="DevB").update(
            last_cursor_timestamp=old_dt, last_sync_pull_at=old_dt
        )
        call_command("compact_tombstones", "--retention-days", "30")

        # 3. Device B creates an offline unsent gesture LOCAL_ONLY before syncing back up
        self.db_b.create_gesture(self.uid_b, "LOCAL_UNSENT", "single", "")

        # Device B syncs: hits 410 CURSOR_STALE -> recovers via full resync without re-creating DELETE_ME or s_del!
        res_b = self.engine_b.sync_once(self.uid_b)
        self.assertEqual(res_b["status"], "SYNCED")
        self.assertTrue(res_b["full_resync"])

        names_b = {g["name"] for g in self.db_b.get_user_gestures(self.uid_b)}
        self.assertEqual(names_b, {"KEEP", "LOCAL_UNSENT"})
        self.assertEqual(self.db_b.get_action_mappings(self.uid_b), [])

        samples_b = self.db_b.get_gesture_samples(g_b_keep["id"], user_id=self.uid_b)
        # Remaining v2 s_keep + local historical hist_b preserved; deleted v2 s_del reconciled out!
        self.assertEqual(len(samples_b), 2)
        self.assertEqual({s["id"] for s in samples_b if s["capture_width"] is None}, {hist_b})
        self.assertEqual(Gesture.objects.filter(user=self.cloud_user, name="DELETE_ME").count(), 0)
