"""
Operations health-check script for SignAssist production VPS.

Checks:
1. Disk free space threshold on MEDIA_ROOT / backup volume (< max_disk_percent).
2. Latest encrypted backup bundle age (< max_backup_age_hours).
3. Optional HTTP readiness probe (/api/v1/health/ready/).
"""

import argparse
import json
import shutil
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


def check_ops_health(
    *,
    disk_path: Path,
    backup_dir: Path,
    max_disk_percent: float = 85.0,
    max_backup_age_hours: float = 26.0,
    ready_url: str = "",
) -> dict:
    issues = []

    usage = shutil.disk_usage(disk_path)
    used_pct = round((usage.used / usage.total) * 100.0, 2) if usage.total else 0.0
    if used_pct >= max_disk_percent:
        issues.append(f"Disk usage {used_pct}% >= {max_disk_percent}%")

    bundles = sorted(
        Path(backup_dir).glob("signassist_backup_*.tar.enc"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    backup_age_hours = None
    if not bundles:
        issues.append("No encrypted backup bundle found")
    else:
        latest = bundles[0]
        mtime = datetime.fromtimestamp(latest.stat().st_mtime, tz=timezone.utc)
        backup_age_hours = round((datetime.now(timezone.utc) - mtime).total_seconds() / 3600.0, 2)
        if backup_age_hours > max_backup_age_hours:
            issues.append(f"Latest backup age {backup_age_hours}h > {max_backup_age_hours}h")

    ready_status = "skipped"
    if ready_url:
        try:
            with urllib.request.urlopen(ready_url, timeout=5) as resp:
                ready_status = "ok" if resp.status == 200 else f"http_{resp.status}"
                if resp.status != 200:
                    issues.append(f"Readiness endpoint returned HTTP {resp.status}")
        except Exception as exc:
            ready_status = "error"
            issues.append(f"Readiness probe failed: {type(exc).__name__}")

    return {
        "healthy": len(issues) == 0,
        "disk_used_percent": used_pct,
        "latest_backup_age_hours": backup_age_hours,
        "ready_status": ready_status,
        "issues": issues,
    }


def main():
    parser = argparse.ArgumentParser(description="Check SignAssist operational health.")
    parser.add_argument("--disk-path", default=".")
    parser.add_argument("--backup-dir", required=True)
    parser.add_argument("--max-disk-percent", type=float, default=85.0)
    parser.add_argument("--max-backup-age-hours", type=float, default=26.0)
    parser.add_argument("--ready-url", default="")
    args = parser.parse_args()

    res = check_ops_health(
        disk_path=Path(args.disk_path),
        backup_dir=Path(args.backup_dir),
        max_disk_percent=args.max_disk_percent,
        max_backup_age_hours=args.max_backup_age_hours,
        ready_url=args.ready_url,
    )
    print(json.dumps(res, indent=2))
    raise SystemExit(0 if res["healthy"] else 1)


if __name__ == "__main__":
    main()
