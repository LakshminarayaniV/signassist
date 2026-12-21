"""
Pre-launch configuration validator: ensures placeholder domains/emails are replaced
before deploying SignAssist to production.
"""

import argparse
import json
from pathlib import Path


PLACEHOLDER_TOKENS = ("yourdomain.example", "[SUPPORT EMAIL TO BE ADDED BEFORE PUBLIC LAUNCH]")


def validate_launch_files(files: list[Path]) -> dict:
    findings = []
    for path in files:
        p = Path(path)
        if not p.is_file():
            findings.append({"file": str(p), "issue": "missing_file"})
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        for token in PLACEHOLDER_TOKENS:
            if token in text:
                findings.append({"file": str(p), "issue": f"placeholder_present:{token}"})
    return {"ready": len(findings) == 0, "findings": findings}


def main():
    parser = argparse.ArgumentParser(description="Verify production config files have no placeholders.")
    parser.add_argument("files", nargs="+")
    args = parser.parse_args()
    res = validate_launch_files([Path(f) for f in args.files])
    print(json.dumps(res, indent=2))
    raise SystemExit(0 if res["ready"] else 1)


if __name__ == "__main__":
    main()
