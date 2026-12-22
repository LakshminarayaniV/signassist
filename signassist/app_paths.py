"""
Centralized runtime path resolution and safe legacy database import for SignAssist.

Behavior:
- Development / source mode (default, not frozen):
    Preserves existing repo-relative paths (`database/signassist.db`, `models`,
    `screenshots`) so all Phase 1 workflows and tests behave identically.
- Packaged Windows mode (`getattr(sys, "frozen", False)` is True):
    Stores all mutable user data under `%LOCALAPPDATA%\\SignAssist\\` so
    read-only install directories never break SQLite, models, logs, or sync.
"""

import hashlib
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional


APP_DIR_NAME = "SignAssist"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_source_root() -> Path:
    return Path(__file__).resolve().parent


def get_user_data_root() -> Path:
    if is_frozen():
        local_app_data = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return Path(local_app_data) / APP_DIR_NAME
    return get_source_root()


def get_db_path() -> str:
    override = os.environ.get("SIGNASSIST_DB_PATH", "").strip()
    if override:
        return str(Path(override).expanduser())
    if is_frozen():
        return str(get_user_data_root() / "database" / "signassist.db")
    return "database/signassist.db"


def get_models_dir() -> str:
    if is_frozen():
        return str(get_user_data_root() / "models")
    return "models"


def get_screenshots_dir() -> str:
    if is_frozen():
        return str(get_user_data_root() / "screenshots")
    return "screenshots"


def get_logs_dir() -> str:
    if is_frozen():
        return str(get_user_data_root() / "logs")
    return "logs"


def get_keystore_dir() -> str:
    local_app_data = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return str(Path(local_app_data) / APP_DIR_NAME / "keystore")


def ensure_user_data_dirs() -> None:
    if not is_frozen():
        return
    for d in (
        get_user_data_root(),
        Path(get_db_path()).parent,
        Path(get_models_dir()),
        Path(get_screenshots_dir()),
        Path(get_logs_dir()),
        Path(get_keystore_dir()),
    ):
        d.mkdir(parents=True, exist_ok=True)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _sqlite_integrity_and_counts(db_path: Path) -> Dict:
    conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        tables = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        ]
        counts = {}
        for t in sorted(tables):
            counts[t] = conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        return {"integrity": integrity, "counts": counts}
    finally:
        conn.close()


def _online_backup(src_path: Path, dst_path: Path) -> None:
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{src_path.resolve()}?mode=ro", uri=True)
    dst = sqlite3.connect(str(dst_path.resolve()))
    try:
        src.backup(dst)
        dst.commit()
    finally:
        dst.close()
        src.close()


def _default_legacy_db_candidates() -> List[Path]:
    candidates: List[Path] = []
    if is_frozen():
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "database" / "signassist.db")
    candidates.append(Path.cwd() / "database" / "signassist.db")
    candidates.append(get_source_root() / "database" / "signassist.db")
    return candidates


def import_legacy_database_safely(
    dest_db_path: Path,
    legacy_candidates: Optional[Iterable[Path]] = None,
    backup_dir: Optional[Path] = None,
) -> Dict:
    """
    Safely import an existing legacy SignAssist SQLite database into `dest_db_path`
    using SQLite's online backup API.

    Safety guarantees:
    1. Never overwrites an existing destination database.
    2. Creates a timestamped backup copy before finalizing import.
    3. Leaves the original legacy database completely untouched (read-only open).
    4. Stages into a temp file and verifies PRAGMA integrity_check == 'ok' and
       exact row counts across every table before atomic os.replace() into place.
    5. Computes SHA-256 of the backup and imported database for verification.
    """
    dest = Path(dest_db_path).resolve()
    if dest.exists():
        return {"status": "skipped_dest_exists", "dest_db": str(dest)}

    candidates = list(legacy_candidates) if legacy_candidates is not None else _default_legacy_db_candidates()
    source: Optional[Path] = None
    for cand in candidates:
        c = Path(cand).resolve()
        if c == dest:
            continue
        if c.is_file() and c.stat().st_size > 0:
            source = c
            break

    if source is None:
        return {"status": "no_legacy_db_found", "dest_db": str(dest)}

    dest.parent.mkdir(parents=True, exist_ok=True)
    bkp_root = Path(backup_dir).resolve() if backup_dir else (dest.parent / "backups")
    bkp_root.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_path = bkp_root / f"legacy_import_backup_{timestamp}.db"
    staged_path = dest.parent / f".signassist_import_{timestamp}.tmp.db"

    source_meta = _sqlite_integrity_and_counts(source)
    if source_meta["integrity"] != "ok":
        raise RuntimeError(f"Legacy database failed integrity check: {source_meta['integrity']}")

    try:
        # 1. Verified backup copy from read-only source
        _online_backup(source, backup_path)
        backup_meta = _sqlite_integrity_and_counts(backup_path)
        if backup_meta["integrity"] != "ok" or backup_meta["counts"] != source_meta["counts"]:
            raise RuntimeError("Legacy database backup verification failed.")

        # 2. Stage copy to temp file and verify integrity + counts before commit
        shutil.copy2(backup_path, staged_path)
        staged_meta = _sqlite_integrity_and_counts(staged_path)
        if staged_meta["integrity"] != "ok" or staged_meta["counts"] != source_meta["counts"]:
            raise RuntimeError("Staged database verification failed.")

        backup_sha = sha256_file(backup_path)
        staged_sha = sha256_file(staged_path)
        if backup_sha != staged_sha:
            raise RuntimeError("Staged database SHA-256 does not match backup.")

        # 3. Double-check destination did not appear concurrently before atomic move
        if dest.exists():
            staged_path.unlink(missing_ok=True)
            return {"status": "skipped_dest_exists", "dest_db": str(dest)}

        os.replace(staged_path, dest)

        return {
            "status": "imported",
            "source_db": str(source),
            "dest_db": str(dest),
            "backup_db": str(backup_path),
            "backup_sha256": backup_sha,
            "dest_sha256": sha256_file(dest),
            "integrity": staged_meta["integrity"],
            "table_counts": staged_meta["counts"],
        }
    except Exception:
        if staged_path.exists():
            try:
                staged_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
