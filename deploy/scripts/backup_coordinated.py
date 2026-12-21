"""
Coordinated, encrypted PostgreSQL + MEDIA_ROOT snapshot backup tool for SignAssist.

Guarantees:
1. Acquires MEDIA_ROOT/.backup_quiesce.lock before snapshotting so no ModelArtifact
   upload, validation, or activation modifies disk/DB mid-backup.
2. Captures a consistent pg_dump (-Fc) snapshot and MEDIA_ROOT tar archive together.
3. Explicitly excludes all secret files (.env*, *.key, *.pem, *secret*, lock files).
4. Verifies every ModelArtifact DB row against archived file checksums.
5. Encrypts the final bundle with OpenSSL AES-256-CBC PBKDF2 and removes all plaintext
   temporary artifacts before returning.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg2

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from model_artifacts.snapshot_lock import backup_quiesce_lock
from backup_crypto import encrypt_file


EXCLUDED_NAMES = {
    ".env",
    ".env.production",
    ".backup_quiesce.lock",
    ".snapshot.lock",
}
EXCLUDED_SUFFIXES = (".key", ".pem", ".env", ".p12", ".pfx")
EXCLUDED_SUBSTRINGS = ("secret", "credential", "device_master_key")


def is_excluded_path(rel_path: Path) -> bool:
    for part in rel_path.parts:
        low = part.lower()
        if low in EXCLUDED_NAMES or low.startswith(".env"):
            return True
        if low.endswith(EXCLUDED_SUFFIXES):
            return True
        if any(tok in low for tok in EXCLUDED_SUBSTRINGS):
            return True
    return False


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


def find_binary(explicit_path: str, name: str) -> str:
    if explicit_path:
        return explicit_path
    found = shutil.which(name)
    if found:
        return found
    if name == "openssl":
        git_openssl = Path(r"C:\Program Files\Git\usr\bin\openssl.exe")
        if git_openssl.exists():
            return str(git_openssl)
    if name in ("pg_dump", "pg_restore"):
        for ver in ("18", "17", "16", "15"):
            candidate = Path(rf"C:\Program Files\PostgreSQL\{ver}\bin\{name}.exe")
            if candidate.exists():
                return str(candidate)
    raise FileNotFoundError(f"Required binary '{name}' not found on PATH.")


def create_coordinated_backup(
    *,
    db_name: str,
    db_user: str,
    db_password: str,
    db_host: str,
    db_port: str,
    media_root: Path,
    output_dir: Path,
    encryption_key: str,
    pg_dump_bin: str = "",
) -> dict:
    if not encryption_key or len(encryption_key.strip()) < 16:
        raise ValueError("BACKUP_ENCRYPTION_KEY (>= 16 chars) is required for backup encryption.")

    pg_dump_exe = find_binary(pg_dump_bin, "pg_dump")

    media_root = Path(media_root).resolve()
    media_root.mkdir(parents=True, exist_ok=True)
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bundle_name = f"signassist_backup_{timestamp}.tar.enc"
    encrypted_path = output_dir / bundle_name
    checksum_path = output_dir / f"{bundle_name}.sha256"

    with tempfile.TemporaryDirectory(prefix="signassist_bkp_") as tmp:
        tmp_dir = Path(tmp)
        db_dump_path = tmp_dir / "db.dump"
        media_tar_path = tmp_dir / "media.tar.gz"
        manifest_path = tmp_dir / "manifest.json"
        payload_tar_path = tmp_dir / "payload.tar"

        archived_files = {}
        artifact_records = []

        with backup_quiesce_lock(media_root):
            # 1. PostgreSQL consistent snapshot
            env = os.environ.copy()
            env["PGPASSWORD"] = db_password
            subprocess.run(
                [
                    pg_dump_exe,
                    "-h",
                    db_host,
                    "-p",
                    str(db_port),
                    "-U",
                    db_user,
                    "-Fc",
                    "-f",
                    str(db_dump_path),
                    db_name,
                ],
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )

            # 2. MEDIA_ROOT snapshot excluding secrets and locks
            with tarfile.open(media_tar_path, "w:gz") as tar:
                for root, _, files in os.walk(media_root):
                    root_path = Path(root)
                    for fname in sorted(files):
                        full = root_path / fname
                        if full.is_symlink():
                            continue
                        rel = full.relative_to(media_root)
                        if is_excluded_path(rel):
                            continue
                        rel_posix = rel.as_posix()
                        archived_files[rel_posix] = sha256_file(full)
                        tar.add(full, arcname=rel_posix, recursive=False)

            # 3. Verify DB ModelArtifact references match archived MEDIA_ROOT files
            conn = psycopg2.connect(
                dbname=db_name,
                user=db_user,
                password=db_password,
                host=db_host,
                port=db_port,
            )
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT id::text, weights_path, weights_checksum, (weights_blob IS NOT NULL) "
                        "FROM model_artifacts_modelartifact"
                    )
                    rows = cur.fetchall()
            finally:
                conn.close()

            for art_id, weights_path, weights_checksum, has_blob in rows:
                wpath = (weights_path or "").strip()
                if not wpath:
                    if has_blob:
                        artifact_records.append(
                            {
                                "id": art_id,
                                "rel_path": "",
                                "storage": "db_blob",
                                "weights_checksum": weights_checksum,
                            }
                        )
                    continue
                resolved = Path(wpath).resolve(strict=False)
                if not resolved.is_relative_to(media_root):
                    raise RuntimeError(
                        f"Artifact {art_id} references path outside MEDIA_ROOT."
                    )
                rel_key = resolved.relative_to(media_root).as_posix()
                actual_hash = archived_files.get(rel_key)
                if not actual_hash:
                    raise RuntimeError(
                        f"Inconsistent snapshot: artifact {art_id} missing from MEDIA_ROOT archive."
                    )
                if weights_checksum and actual_hash != weights_checksum:
                    raise RuntimeError(
                        f"Inconsistent snapshot: checksum mismatch for artifact {art_id}."
                    )
                artifact_records.append(
                    {
                        "id": art_id,
                        "rel_path": rel_key,
                        "weights_checksum": actual_hash,
                    }
                )

        manifest = {
            "created_at": timestamp,
            "db_name": db_name,
            "db_dump_sha256": sha256_file(db_dump_path),
            "media_tar_sha256": sha256_file(media_tar_path),
            "archived_file_count": len(archived_files),
            "artifact_count": len(artifact_records),
            "artifacts": artifact_records,
            "secrets_excluded": True,
        }
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        with tarfile.open(payload_tar_path, "w") as bundle_tar:
            bundle_tar.add(db_dump_path, arcname="db.dump")
            bundle_tar.add(media_tar_path, arcname="media.tar.gz")
            bundle_tar.add(manifest_path, arcname="manifest.json")

        encrypt_file(payload_tar_path, encrypted_path, encryption_key)

        bundle_sha = sha256_file(encrypted_path)
        checksum_path.write_text(f"{bundle_sha}  {bundle_name}\n", encoding="utf-8")

    return {
        "bundle_path": str(encrypted_path),
        "checksum_path": str(checksum_path),
        "bundle_sha256": bundle_sha,
        "manifest": manifest,
    }


def prune_expired_backups(output_dir: Path, retain_days: int) -> int:
    """Delete encrypted backup bundles & .sha256 sidecars older than retain_days."""
    if retain_days <= 0:
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=retain_days)
    removed = 0
    for bundle in sorted(Path(output_dir).glob("signassist_backup_*.tar.enc")):
        mtime = datetime.fromtimestamp(bundle.stat().st_mtime, tz=timezone.utc)
        if mtime < cutoff:
            bundle.unlink(missing_ok=True)
            sidecar = Path(f"{bundle}.sha256")
            sidecar.unlink(missing_ok=True)
            removed += 1
    return removed


def main():
    parser = argparse.ArgumentParser(description="Create coordinated encrypted SignAssist backup.")
    parser.add_argument("--db-name", default=os.getenv("DB_NAME", "postgres"))
    parser.add_argument("--db-user", default=os.getenv("DB_USER", "postgres"))
    parser.add_argument("--db-host", default=os.getenv("DB_HOST", "127.0.0.1"))
    parser.add_argument("--db-port", default=os.getenv("DB_PORT", "5432"))
    parser.add_argument("--media-root", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--pg-dump-bin", default="")
    parser.add_argument("--retain-days", type=int, default=14)
    args = parser.parse_args()

    result = create_coordinated_backup(
        db_name=args.db_name,
        db_user=args.db_user,
        db_password=os.environ.get("DB_PASSWORD") or os.environ["PGPASSWORD"],
        db_host=args.db_host,
        db_port=args.db_port,
        media_root=Path(args.media_root),
        output_dir=Path(args.output_dir),
        encryption_key=os.environ["BACKUP_ENCRYPTION_KEY"],
        pg_dump_bin=args.pg_dump_bin,
    )
    pruned = prune_expired_backups(Path(args.output_dir), args.retain_days)
    print(json.dumps({"status": "ok", "bundle_sha256": result["bundle_sha256"], "pruned": pruned}, indent=2))


if __name__ == "__main__":
    main()
