"""
Structured logging filter that scrubs sensitive credentials, JWTs, HMAC keys,
and reset/verification tokens before log records are emitted.
"""

import logging
import re


_PATTERNS = [
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+"), r"\1***REDACTED***"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+\b"), "***REDACTED_JWT***"),
    (
        re.compile(
            r"(?i)((?:password|secret_key|device_master_key|backup_encryption_key|"
            r"refresh|access|token|raw_secret|new_raw_secret|signature|authorization)"
            r"\s*[=:]\s*['\"]?)[^'\"\s,;]+"
        ),
        r"\1***REDACTED***",
    ),
    (re.compile(r"([?&](?:token|reset_token|verify_token)=)[^&\s]+", re.IGNORECASE), r"\1***REDACTED***"),
]


def redact_log_text(text: str) -> str:
    cleaned = str(text or "")
    for pattern, repl in _PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    return cleaned


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            redacted = redact_log_text(msg)
            if redacted != msg:
                record.msg = redacted
                record.args = ()
        except Exception:
            pass
        return True
