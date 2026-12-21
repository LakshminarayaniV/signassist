"""
Coordinated, checksum-verified restore tool for encrypted SignAssist backup bundles.
"""

import argparse
import json
import os
import subprocess
import tarfile
import tempfile
from pathlib import Path

import psycopg2

from backup_coordinated import find_binary, sha256_file
from backup_crypto import decrypt_file


def restore_coordinated_backup(
    *,
    bundle_path: Path,
    checksum_path: Path,
    db_name: str,
    db_user: str,
    db_password: str,
    db_host: str,
    db_port: str,
    target_media_root: Path,
    encryption_key: str,
    pg_restore_bin: str = "",
) -> dict:
    if not encryption_key or len(encryption_key.strip()) < 16:
        raise ValueError("BACKUP_ENCRYPTION_KEY (>= 16 chars) is required for backup decryption.")

    bundle_path = Path(bundle_path).resolve()
    checksum_path = Path(checksum_path).resolve()
    target_media_root = Path(target_media_root).resolve()
    target_media_root.mkdir(parents=True, exist_ok=True)

    expected_bundle_sha = checksum_path.read_text(encoding="utf-8").strip().split()[0]
    actual_bundle_sha = sha256_file(bundle_path)
    if actual_bundle_sha != expected_bundle_sha:
        raise RuntimeError("Encrypted backup bundle SHA-256 verification failed.")

    pg_restore_exe = find_binary(pg_restore_bin, "pg_restore")

    with tempfile.TemporaryDirectory(prefix="signassist_rst_") as tmp:
        tmp_dir = Path(tmp)
        payload_tar_path = tmp_dir / "payload.tar"

        decrypt_file(bundle_path, payload_tar_path, encryption_key)

        with tarfile.open(payload_tar_path, "r") as bundle_tar:
            for member in bundle_tar.getmembers():
                if Path(member.name).is_absolute() or ".." in Path(member.name).parts:
                    raise RuntimeError(f"Unsafe path in backup bundle: {member.name}")
            bundle_tar.extractall(tmp_dir)

        manifest = json.loads((tmp_dir / "manifest.json").read_text(encoding="utf-8"))
        db_dump_path = tmp_dir / "db.dump"
        media_tar_path = tmp_dir / "media.tar.gz"

        if sha256_file(db_dump_path) != manifest["db_dump_sha256"]:
            raise RuntimeError("Decrypted db.dump SHA-256 mismatch against manifest.")
        if sha256_file(media_tar_path) != manifest["media_tar_sha256"]:
            raise RuntimeError("Decrypted media.tar.gz SHA-256 mismatch against manifest.")

        # Restore database cleanly
        pg_env = os.environ.copy()
        pg_env["PGPASSWORD"] = db_password
        subprocess.run(
            [
                pg_restore_exe,
                "-h",
                db_host,
                "-p",
                str(db_port),
                "-U",
                db_user,
                "--clean",
                "--if-exists",
                "--no-owner",
                "-d",
                db_name,
                str(db_dump_path),
            ],
            env=pg_env,
            check=True,
            capture_output=True,
            text=True,
        )

        # Safely extract MEDIA_ROOT archive
        with tarfile.open(media_tar_path, "r:gz") as media_tar:
            for member in media_tar.getmembers():
                member_path = Path(member.name)
                if member_path.is_absolute() or ".." in member_path.parts or member.issym() or member.islnk():
                    raise RuntimeError(f"Unsafe archive entry in media snapshot: {member.name}")
            media_tar.extractall(target_media_root)

        # Verify restored artifacts against manifest and DB
        verified_artifacts = 0
        for item in manifest.get("artifacts", []):
            if item.get("storage") == "db_blob" or not item.get("rel_path"):
                verified_artifacts += 1
                continue
            restored_file = (target_media_root / item["rel_path"]).resolve()
            if not restored_file.is_relative_to(target_media_root) or not restored_file.is_file():
                raise RuntimeError(f"Restored artifact missing: {item['id']}")
            if sha256_file(restored_file) != item["weights_checksum"]:
                raise RuntimeError(f"Restored artifact checksum mismatch: {item['id']}")
            verified_artifacts += 1

        conn = psycopg2.connect(
            dbname=db_name,
            user=db_user,
            password=db_password,
            host=db_host,
            port=db_port,
        )
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM model_artifacts_modelartifact")
                db_artifact_count = cur.fetchone()[0]
        finally:
            conn.close()

    return {
        "status": "restored",
        "verified_artifacts": verified_artifacts,
        "db_artifact_count": db_artifact_count,
        "manifest_created_at": manifest["created_at"],
    }


def main():
    parser = argparse.ArgumentParser(description="Restore encrypted SignAssist backup.")
    parser.add_argument("--bundle", required=True)
    parser.add_argument("--checksum-file", default="")
    parser.add_argument("--db-name", default=os.getenv("DB_NAME", "postgres"))
    parser.add_argument("--db-user", default=os.getenv("DB_USER", "postgres"))
    parser.add_argument("--db-host", default=os.getenv("DB_HOST", "127.0.0.1"))
    parser.add_argument("--db-port", default=os.getenv("DB_PORT", "5432"))
    parser.add_argument("--target-media-root", required=True)
    parser.add_argument("--pg-restore-bin", default="")
    args = parser.parse_args()

    bundle_path = Path(args.bundle)
    checksum_path = Path(args.checksum_file) if args.checksum_file else Path(f"{args.bundle}.sha256")
    result = restore_coordinated_backup(
        bundle_path=bundle_path,
        checksum_path=checksum_path,
        db_name=args.db_name,
        db_user=args.db_user,
        db_password=os.environ.get("DB_PASSWORD") or os.environ["PGPASSWORD"],
        db_host=args.db_host,
        db_port=args.db_port,
        target_media_root=Path(args.target_media_root),
        encryption_key=os.environ["BACKUP_ENCRYPTION_KEY"],
        pg_restore_bin=args.pg_restore_bin,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
