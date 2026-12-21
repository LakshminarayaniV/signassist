"""
Coordinated snapshot lock for ModelArtifact storage and database consistency.

While backup_coordinated captures a PostgreSQL snapshot and MEDIA_ROOT archive,
it acquires this lock so concurrent artifact uploads, validations, or activations
return HTTP 503 (Retry-After: 5) instead of mutating MEDIA_ROOT mid-snapshot.
"""

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path


LOCK_FILENAME = ".backup_quiesce.lock"
DEFAULT_STALE_SECONDS = 300


class BackupSnapshotInProgressError(RuntimeError):
    """Raised when a coordinated backup snapshot currently quiesces artifact writes."""


def _lock_path(media_root) -> Path:
    return Path(media_root).resolve() / LOCK_FILENAME


def is_backup_quiesce_active(media_root, stale_seconds: int = DEFAULT_STALE_SECONDS) -> bool:
    if not media_root:
        return False
    lock_file = _lock_path(media_root)
    if not lock_file.exists():
        return False
    try:
        age = time.time() - lock_file.stat().st_mtime
        if age > stale_seconds:
            return False
    except OSError:
        return False
    return True


def ensure_no_backup_quiesce(media_root) -> None:
    if is_backup_quiesce_active(media_root):
        raise BackupSnapshotInProgressError(
            "A coordinated backup snapshot is in progress; please retry shortly."
        )


@contextmanager
def backup_quiesce_lock(media_root, stale_seconds: int = DEFAULT_STALE_SECONDS):
    """
    Context manager held by coordinated backup scripts while capturing
    PostgreSQL + MEDIA_ROOT snapshots together.
    """
    root = Path(media_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    lock_file = _lock_path(root)

    if lock_file.exists():
        try:
            age = time.time() - lock_file.stat().st_mtime
            if age > stale_seconds:
                lock_file.unlink(missing_ok=True)
        except OSError:
            pass

    fd = os.open(str(lock_file), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        payload = json.dumps({"pid": os.getpid(), "created_at": time.time()}).encode("utf-8")
        os.write(fd, payload)
        os.close(fd)
        fd = -1
        yield lock_file
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            lock_file.unlink(missing_ok=True)
        except OSError:
            pass
