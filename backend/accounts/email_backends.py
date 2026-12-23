"""
Brevo Transactional Email HTTP API v3 backend for Django.

Used on Render Free where outbound SMTP ports (25, 465, 587) are blocked.
Communicates exclusively over HTTPS (port 443) using BREVO_API_KEY from env.
Never logs API keys, passwords, or email body tokens.
"""

import http.client
import json
import logging
import os
import socket
import time
import urllib.error
import urllib.request
from email.utils import parseaddr
from typing import Iterable

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend
from django.core.mail.message import EmailMessage

logger = logging.getLogger("signassist.security")


class AmbiguousEmailDeliveryError(RuntimeError):
    """Raised when the provider may have accepted the email but the response was lost."""


def _is_pre_transmission_error(exc: BaseException) -> bool:
    reason = getattr(exc, "reason", exc)
    return isinstance(reason, (ConnectionRefusedError, socket.gaierror))


def _is_ambiguous_delivery_error(exc: BaseException) -> bool:
    reason = getattr(exc, "reason", exc)
    return isinstance(
        reason,
        (
            TimeoutError,
            socket.timeout,
            http.client.RemoteDisconnected,
            http.client.IncompleteRead,
            ConnectionResetError,
        ),
    )


class BrevoAPIEmailBackend(BaseEmailBackend):
    API_URL = "https://api.brevo.com/v3/smtp/email"

    def __init__(
        self,
        api_key: str = None,
        timeout: float = 10.0,
        max_retries: int = 2,
        fail_silently: bool = False,
        **kwargs,
    ):
        super().__init__(fail_silently=fail_silently, **kwargs)
        self.api_key = (
            api_key
            if api_key is not None
            else getattr(settings, "BREVO_API_KEY", os.getenv("BREVO_API_KEY", ""))
        ).strip()
        self.timeout = float(timeout)
        self.max_retries = max(0, int(max_retries))

    def send_messages(self, email_messages: Iterable[EmailMessage]) -> int:
        if not email_messages:
            return 0
        if not self.api_key:
            if self.fail_silently:
                return 0
            raise RuntimeError("BREVO_API_KEY is not configured.")

        sent_count = 0
        for message in email_messages:
            if self._send_single(message):
                sent_count += 1
        return sent_count

    def _send_single(self, message: EmailMessage) -> bool:
        sender_name, sender_email = parseaddr(
            message.from_email or getattr(settings, "DEFAULT_FROM_EMAIL", "")
        )
        if not sender_email:
            if self.fail_silently:
                return False
            raise ValueError("A valid sender email address is required.")

        to_list = []
        for recipient in message.to or []:
            r_name, r_email = parseaddr(recipient)
            if r_email:
                entry = {"email": r_email}
                if r_name:
                    entry["name"] = r_name
                to_list.append(entry)

        if not to_list:
            return False

        payload = {
            "sender": {"email": sender_email, **({"name": sender_name} if sender_name else {})},
            "to": to_list,
            "subject": message.subject or "",
            "textContent": message.body or "",
        }
        body_bytes = json.dumps(payload).encode("utf-8")
        headers = {
            "accept": "application/json",
            "content-type": "application/json",
            "api-key": self.api_key,
        }

        last_exc = None
        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(
                self.API_URL,
                data=body_bytes,
                headers=headers,
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    if 200 <= resp.status < 300:
                        return True
                    last_exc = RuntimeError(f"Brevo API returned unexpected status {resp.status}")
            except urllib.error.HTTPError as exc:
                # 4xx client errors (except 429) are definite non-retryable rejections
                if 400 <= exc.code < 500 and exc.code != 429:
                    logger.warning("Brevo API rejected request with HTTP %s", exc.code)
                    if self.fail_silently:
                        return False
                    raise RuntimeError(f"Brevo API error HTTP {exc.code}") from exc
                last_exc = RuntimeError(f"Brevo API transient HTTP {exc.code}")
            except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
                if _is_pre_transmission_error(exc):
                    # Connection failed before request transmission: safe to retry
                    last_exc = exc
                elif _is_ambiguous_delivery_error(exc):
                    # Provider may have accepted and queued the email; do NOT blindly retry
                    logger.warning("Brevo API delivery outcome ambiguous (%s); not retrying.", type(exc).__name__)
                    if self.fail_silently:
                        return False
                    raise AmbiguousEmailDeliveryError(
                        "Brevo API delivery outcome is ambiguous due to timeout/disconnect."
                    ) from exc
                else:
                    logger.warning("Brevo API transport error (%s); not retrying.", type(exc).__name__)
                    if self.fail_silently:
                        return False
                    raise AmbiguousEmailDeliveryError(
                        f"Brevo API transport error: {type(exc).__name__}"
                    ) from exc

            if attempt < self.max_retries:
                time.sleep(0.2 * (attempt + 1))

        logger.warning("Brevo API delivery failed after %d attempts.", self.max_retries + 1)
        if self.fail_silently:
            return False
        raise RuntimeError(f"Brevo API delivery failed: {last_exc}") from last_exc


class ResendAPIEmailBackend(BaseEmailBackend):
    """
    Resend Transactional Email HTTPS API backend for Django.

    Communicates exclusively over HTTPS (port 443) using RESEND_API_KEY from env.
    Never logs API keys, passwords, or email body tokens.
    """

    API_URL = "https://api.resend.com/emails"

    def __init__(
        self,
        api_key: str = None,
        timeout: float = 10.0,
        max_retries: int = 2,
        fail_silently: bool = False,
        **kwargs,
    ):
        super().__init__(fail_silently=fail_silently, **kwargs)
        self.api_key = (
            api_key
            if api_key is not None
            else getattr(settings, "RESEND_API_KEY", os.getenv("RESEND_API_KEY", ""))
        ).strip()
        self.timeout = float(timeout)
        self.max_retries = max(0, int(max_retries))

    def send_messages(self, email_messages: Iterable[EmailMessage]) -> int:
        if not email_messages:
            return 0
        if not self.api_key:
            if self.fail_silently:
                return 0
            raise RuntimeError("RESEND_API_KEY is not configured.")

        sent_count = 0
        for message in email_messages:
            if self._send_single(message):
                sent_count += 1
        return sent_count

    def _send_single(self, message: EmailMessage) -> bool:
        from_header = (message.from_email or getattr(settings, "DEFAULT_FROM_EMAIL", "")).strip()
        _, sender_email = parseaddr(from_header)
        if not sender_email:
            if self.fail_silently:
                return False
            raise ValueError("A valid sender email address is required.")

        to_list = [r_email for recipient in (message.to or []) if (r_email := parseaddr(recipient)[1])]
        if not to_list:
            return False

        payload = {
            "from": from_header,
            "to": to_list,
            "subject": message.subject or "",
            "text": message.body or "",
        }
        body_bytes = json.dumps(payload).encode("utf-8")
        headers = {
            "accept": "application/json",
            "content-type": "application/json",
            "authorization": f"Bearer {self.api_key}",
        }

        last_exc = None
        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(
                self.API_URL,
                data=body_bytes,
                headers=headers,
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    if 200 <= resp.status < 300:
                        return True
                    last_exc = RuntimeError(f"Resend API returned unexpected status {resp.status}")
            except urllib.error.HTTPError as exc:
                if 400 <= exc.code < 500 and exc.code != 429:
                    logger.warning("Resend API rejected request with HTTP %s", exc.code)
                    if self.fail_silently:
                        return False
                    raise RuntimeError(f"Resend API error HTTP {exc.code}") from exc
                last_exc = RuntimeError(f"Resend API transient HTTP {exc.code}")
            except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
                if _is_pre_transmission_error(exc):
                    last_exc = exc
                elif _is_ambiguous_delivery_error(exc):
                    logger.warning("Resend API delivery outcome ambiguous (%s); not retrying.", type(exc).__name__)
                    if self.fail_silently:
                        return False
                    raise AmbiguousEmailDeliveryError(
                        "Resend API delivery outcome is ambiguous due to timeout/disconnect."
                    ) from exc
                else:
                    logger.warning("Resend API transport error (%s); not retrying.", type(exc).__name__)
                    if self.fail_silently:
                        return False
                    raise AmbiguousEmailDeliveryError(
                        f"Resend API transport error: {type(exc).__name__}"
                    ) from exc

            if attempt < self.max_retries:
                time.sleep(0.2 * (attempt + 1))

        logger.warning("Resend API delivery failed after %d attempts.", self.max_retries + 1)
        if self.fail_silently:
            return False
        raise RuntimeError(f"Resend API delivery failed: {last_exc}") from last_exc
