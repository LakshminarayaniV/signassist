import queue
import random
import threading

from .api_client import (
    AuthenticationError,
    CloudAPIError,
    DeviceRevokedError,
    NetworkUnavailableError,
    TransientServerError,
    redact_sensitive_text,
)


class SyncWorker:
    """
    Single background daemon worker owning all network synchronization calls.
    Pushes status & model-reload notifications onto `ui_queue` for the Tkinter
    main thread to drain safely via `root.after()`.
    """

    def __init__(
        self,
        sync_engine,
        local_user_id: int,
        session_generation: int,
        ui_queue: queue.Queue,
        poll_interval_sec: float = 30.0,
        base_backoff_sec: float = 2.0,
        max_backoff_sec: float = 300.0,
    ):
        self.sync_engine = sync_engine
        self.local_user_id = int(local_user_id)
        self.session_generation = int(session_generation)
        self.ui_queue = ui_queue
        self.poll_interval_sec = float(poll_interval_sec)
        self.base_backoff_sec = float(base_backoff_sec)
        self.max_backoff_sec = float(max_backoff_sec)

        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread = None
        self._consecutive_failures = 0

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name=f"SignAssistSyncWorker-u{self.local_user_id}",
            daemon=True,
        )
        self._thread.start()

    def trigger_sync(self):
        self._wake_event.set()

    def stop(self, timeout: float = 2.0):
        self._stop_event.set()
        self._wake_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def _emit(self, event_type: str, **payload):
        self.ui_queue.put(
            {
                "type": event_type,
                "local_user_id": self.local_user_id,
                "session_generation": self.session_generation,
                **payload,
            }
        )

    def _compute_backoff(self) -> float:
        exp = min(self.max_backoff_sec, self.base_backoff_sec * (2 ** max(0, self._consecutive_failures - 1)))
        jitter = exp * random.uniform(0.0, 0.25)
        return min(self.max_backoff_sec, exp + jitter)

    def _run_loop(self):
        # Run an initial sync cycle immediately on worker start
        self._wake_event.set()
        while not self._stop_event.is_set():
            self._wake_event.wait(timeout=self.poll_interval_sec)
            self._wake_event.clear()
            if self._stop_event.is_set():
                break

            wait_override = None
            try:
                self._emit("SYNC_STATUS", status="SYNCING", detail="Synchronizing...")
                summary = self.sync_engine.sync_once(self.local_user_id)
                self._consecutive_failures = 0
                self._emit("SYNC_STATUS", status=summary.get("status", "SYNCED"), summary=summary)
                if summary.get("model_sync", {}).get("activated"):
                    self._emit("MODEL_ACTIVATED", user_id=self.local_user_id, model_sync=summary["model_sync"])
                if summary.get("pulled_mappings") or summary.get("tombstones_applied"):
                    self._emit("MAPPINGS_UPDATED", user_id=self.local_user_id)
            except DeviceRevokedError as exc:
                self._emit("SYNC_STATUS", status="DEVICE_REVOKED", detail=redact_sensitive_text(str(exc), 200))
                break
            except AuthenticationError as exc:
                self._emit("SYNC_STATUS", status="REAUTH_REQUIRED", detail=redact_sensitive_text(str(exc), 200))
                break
            except (NetworkUnavailableError, TransientServerError) as exc:
                self._consecutive_failures += 1
                wait_override = self._compute_backoff()
                self._emit("SYNC_STATUS", status="OFFLINE", detail=redact_sensitive_text(str(exc), 200), retry_in=wait_override)
            except CloudAPIError as exc:
                self._consecutive_failures += 1
                wait_override = self._compute_backoff()
                self._emit("SYNC_STATUS", status="ERROR", detail=redact_sensitive_text(str(exc), 200), retry_in=wait_override)
            except Exception as exc:
                self._consecutive_failures += 1
                wait_override = self._compute_backoff()
                self._emit("SYNC_STATUS", status="ERROR", detail=redact_sensitive_text(str(exc), 200), retry_in=wait_override)

            if wait_override is not None and not self._stop_event.is_set():
                self._wake_event.wait(timeout=wait_override)
                self._wake_event.clear()
