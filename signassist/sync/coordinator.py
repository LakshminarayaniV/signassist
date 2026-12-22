import queue
import threading

from .api_client import redact_sensitive_text
from .auth_manager import CloudAuthManager
from .engine import SyncEngine
from .keystore import KeyStore
from .model_sync import ModelSyncService
from .outbox import OutboxRepository
from .worker import SyncWorker


class SyncCoordinator:
    """
    Coordinates per-session cloud auth, background SyncWorker lifecycle,
    and ModelSyncService without exposing network I/O to Tkinter or camera loops.
    """

    def __init__(
        self,
        db_manager,
        base_model_dir: str = "models",
        keystore: KeyStore = None,
        allow_insecure_localhost: bool = False,
        poll_interval_sec: float = 30.0,
        enable_sample_sync: bool = True,
    ):
        self.db_manager = db_manager
        self.base_model_dir = base_model_dir
        self.auth_manager = CloudAuthManager(
            db_manager=db_manager,
            keystore=keystore,
            allow_insecure_localhost=allow_insecure_localhost,
        )
        self.model_sync = ModelSyncService(db_manager, base_model_dir=base_model_dir)
        self.outbox = OutboxRepository(db_manager)
        self.sync_engine = SyncEngine(
            db_manager=db_manager,
            auth_manager=self.auth_manager,
            model_sync_service=self.model_sync,
            enable_sample_sync=enable_sample_sync,
        )
        self.ui_queue = queue.Queue()
        self.poll_interval_sec = float(poll_interval_sec)

        self._lock = threading.Lock()
        self._session_generation = 0
        self._active_user_id = None
        self._worker = None

    @property
    def session_generation(self) -> int:
        with self._lock:
            return self._session_generation

    def get_status_snapshot(self, local_user_id: int) -> dict:
        account = self.auth_manager.get_linked_account(local_user_id)
        dev = self.auth_manager.get_device_credentials(local_user_id)
        pending = self.outbox.count_pending(local_user_id)
        failed = 0
        sync_status = "LOCAL_ONLY"
        last_error = ""
        last_pull_at = None
        last_push_at = None

        with self.db_manager.get_connection() as conn:
            row = conn.execute(
                "SELECT sync_status, last_error, last_pull_at, last_push_at FROM sync_state WHERE local_user_id = ?",
                (local_user_id,),
            ).fetchone()
            frow = conn.execute(
                "SELECT COUNT(*) AS cnt FROM sync_outbox WHERE local_user_id = ? AND status = 'FAILED'",
                (local_user_id,),
            ).fetchone()
            if frow:
                failed = int(frow["cnt"] or 0)
            if row:
                sync_status = row["sync_status"] or ("IDLE" if account else "LOCAL_ONLY")
                last_error = row["last_error"] or ""
                last_pull_at = row["last_pull_at"]
                last_push_at = row["last_push_at"]
            elif account:
                sync_status = "IDLE"

        if not account or not account.get("is_cloud_enabled"):
            sync_status = "LOCAL_ONLY"
        elif dev and dev.get("is_revoked"):
            sync_status = "DEVICE_REVOKED"

        safe_err = redact_sensitive_text(last_error, max_len=200)
        status_messages = {
            "SYNCED": "Cloud synced",
            "SYNCING": "Synchronizing...",
            "IDLE": "Cloud ready",
            "OFFLINE": "Offline — retrying automatically",
            "REAUTH_REQUIRED": "Sign-in expired — reconnect in Settings",
            "DEVICE_REVOKED": "Device revoked — reconnect in Settings",
            "ERROR": "Sync error — check connection or retry",
            "LOCAL_ONLY": "Local offline mode",
        }
        status_message = status_messages.get(sync_status, sync_status)

        return {
            "linked": bool(account and account.get("is_cloud_enabled")),
            "remote_email": account["remote_email"] if account else "",
            "base_url": account["base_url"] if account else "",
            "device_uuid": dev["device_uuid"] if dev else "",
            "device_name": dev["device_name"] if dev else "",
            "key_version": dev["key_version"] if dev else None,
            "is_revoked": bool(dev and dev.get("is_revoked")),
            "sync_status": sync_status,
            "status_message": status_message,
            "last_error": safe_err,
            "pending_outbox": pending,
            "failed_outbox": failed,
            "last_pull_at": last_pull_at,
            "last_push_at": last_push_at,
            "sample_sync_enabled": self.sync_engine.sample_sync_enabled,
        }

    def start_for_user(self, local_user_id: int):
        self.stop_worker()
        with self._lock:
            self._session_generation += 1
            self._active_user_id = int(local_user_id)
            gen = self._session_generation

        account = self.auth_manager.get_linked_account(local_user_id)
        dev = self.auth_manager.get_device_credentials(local_user_id)
        if not account or not account.get("is_cloud_enabled") or not dev or dev.get("is_revoked"):
            return

        worker = SyncWorker(
            sync_engine=self.sync_engine,
            local_user_id=local_user_id,
            session_generation=gen,
            ui_queue=self.ui_queue,
            poll_interval_sec=self.poll_interval_sec,
        )
        with self._lock:
            self._worker = worker
        worker.start()

    def trigger_manual_sync(self, explicit: bool = False) -> bool:
        with self._lock:
            worker = self._worker
            uid = self._active_user_id
            gen = self._session_generation
        if worker is not None:
            worker.trigger_sync()
            return True
        if uid is not None:
            account = self.auth_manager.get_linked_account(uid)
            dev = self.auth_manager.get_device_credentials(uid)
            if account and account.get("is_cloud_enabled") and dev and not dev.get("is_revoked"):
                self.start_for_user(uid)
                return True
            if explicit:
                msg = (
                    "Device revoked — re-link cloud account in Settings."
                    if (dev and dev.get("is_revoked"))
                    else "Local offline mode — connect cloud account in Settings to sync."
                )
                self.ui_queue.put(
                    {
                        "type": "SYNC_FEEDBACK",
                        "local_user_id": uid,
                        "session_generation": gen,
                        "level": "warning" if (dev and dev.get("is_revoked")) else "info",
                        "detail": msg,
                    }
                )
        return False

    def _emit_async_error(self, local_user_id: int, gen: int, exc: Exception, persist_state: bool = True):
        safe_detail = redact_sensitive_text(str(exc), max_len=300) or "Synchronization request failed."
        if persist_state:
            try:
                with self.db_manager.get_connection() as conn:
                    has_state = conn.execute(
                        "SELECT 1 FROM sync_state WHERE local_user_id = ?",
                        (local_user_id,),
                    ).fetchone()
                    if has_state:
                        conn.execute(
                            "UPDATE sync_state SET sync_status = 'ERROR', last_error = ? WHERE local_user_id = ?",
                            (safe_detail, local_user_id),
                        )
                        conn.commit()
            except Exception:
                pass
        self.ui_queue.put(
            {
                "type": "SYNC_ERROR",
                "local_user_id": local_user_id,
                "session_generation": gen,
                "detail": safe_detail,
            }
        )

    def link_cloud_account_async(
        self, local_user_id: int, base_url: str, email: str, password: str, device_name: str = None
    ):
        gen = self.session_generation

        def _job():
            try:
                info = self.auth_manager.link_account(
                    local_user_id=local_user_id,
                    base_url=base_url,
                    email=email,
                    password=password,
                    device_name=device_name,
                )
                self.ui_queue.put(
                    {
                        "type": "ACCOUNT_LINKED",
                        "local_user_id": local_user_id,
                        "session_generation": gen,
                        "info": info,
                    }
                )
                if self.session_generation == gen:
                    self.start_for_user(local_user_id)
            except Exception as exc:
                self._emit_async_error(local_user_id, gen, exc, persist_state=False)

        t = threading.Thread(target=_job, name=f"SignAssistLink-u{local_user_id}", daemon=True)
        t.start()
        return t

    def rotate_key_async(self, local_user_id: int):
        gen = self.session_generation

        def _job():
            try:
                conf = self.auth_manager.rotate_device_secret(local_user_id)
                self.ui_queue.put(
                    {
                        "type": "KEY_ROTATED",
                        "local_user_id": local_user_id,
                        "session_generation": gen,
                        "key_version": conf.get("key_version"),
                    }
                )
            except Exception as exc:
                self._emit_async_error(local_user_id, gen, exc, persist_state=True)

        t = threading.Thread(target=_job, name=f"SignAssistRotate-u{local_user_id}", daemon=True)
        t.start()
        return t

    def unlink_cloud_account_async(self, local_user_id: int):
        self.stop_worker()
        gen = self.session_generation

        def _job():
            self.auth_manager.unlink_account(local_user_id)
            self.ui_queue.put(
                {
                    "type": "ACCOUNT_UNLINKED",
                    "local_user_id": local_user_id,
                    "session_generation": gen,
                }
            )

        t = threading.Thread(target=_job, name=f"SignAssistUnlink-u{local_user_id}", daemon=True)
        t.start()
        return t

    def pull_gesture_samples_async(self, local_user_id: int, gesture_uuid: str):
        gen = self.session_generation

        def _job():
            try:
                summary = self.sync_engine.pull_gesture_samples(local_user_id, gesture_uuid)
                self.ui_queue.put(
                    {
                        "type": "SAMPLES_PULLED",
                        "local_user_id": local_user_id,
                        "session_generation": gen,
                        "gesture_uuid": str(gesture_uuid),
                        "summary": summary,
                    }
                )
            except Exception as exc:
                self._emit_async_error(local_user_id, gen, exc, persist_state=True)

        t = threading.Thread(
            target=_job, name=f"SignAssistPullSamples-u{local_user_id}", daemon=True
        )
        t.start()
        return t

    def notify_local_model_trained(self, local_user_id: int):
        dev = self.auth_manager.get_device_credentials(local_user_id)
        device_uuid = dev["device_uuid"] if dev else ""
        self.model_sync.record_local_trained_model(local_user_id, device_uuid=device_uuid)
        self.trigger_manual_sync()

    def stop_worker(self, timeout: float = 2.0):
        with self._lock:
            worker = self._worker
            self._worker = None
        if worker is not None:
            worker.stop(timeout=timeout)

    def stop_for_logout(self):
        with self._lock:
            uid = self._active_user_id
            self._session_generation += 1
            self._active_user_id = None
        self.stop_worker(timeout=2.0)
        if uid is not None:
            self.auth_manager.logout_local_session(uid)
        # Drain any stale queue events
        while True:
            try:
                self.ui_queue.get_nowait()
            except queue.Empty:
                break
