import re
import socket
import threading
from email import policy
from email.parser import BytesParser
from urllib.parse import unquote

from django.core.cache import cache
from django.test import TransactionTestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import User


class _MiniSMTPServer:
    """
    Minimal RFC-5321 TCP SMTP server for testing real Django SMTP EmailBackend
    protocol serialization and message delivery without external network access.
    """

    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        self.messages = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        try:
            self.sock.close()
        except OSError:
            pass
        self._thread.join(timeout=2.0)

    def _serve(self):
        while not self._stop.is_set():
            try:
                self.sock.settimeout(0.2)
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                self._handle_client(conn)

    def _handle_client(self, conn):
        conn.sendall(b"220 127.0.0.1 SignAssist-Test-SMTP ESMTP\r\n")
        buf = b""
        in_data = False
        data_lines = []
        mail_from = ""
        rcpt_to = []

        while True:
            chunk = conn.recv(4096)
            if not chunk:
                break
            buf += chunk
            while b"\r\n" in buf:
                line, buf = buf.split(b"\r\n", 1)
                if in_data:
                    if line == b".":
                        raw_msg = b"\r\n".join(data_lines)
                        parsed = BytesParser(policy=policy.default).parsebytes(raw_msg)
                        self.messages.append(
                            {
                                "mail_from": mail_from,
                                "rcpt_to": list(rcpt_to),
                                "subject": parsed["Subject"],
                                "body": parsed.get_body(preferencelist=("plain",)).get_content(),
                            }
                        )
                        in_data = False
                        data_lines = []
                        conn.sendall(b"250 2.0.0 OK queued\r\n")
                    else:
                        if line.startswith(b".."):
                            line = line[1:]
                        data_lines.append(line)
                    continue

                cmd_upper = line.decode("utf-8", errors="replace").upper()
                if cmd_upper.startswith("EHLO"):
                    conn.sendall(b"250-127.0.0.1\r\n250 SIZE 10485760\r\n")
                elif cmd_upper.startswith("HELO"):
                    conn.sendall(b"250 127.0.0.1\r\n")
                elif cmd_upper.startswith("MAIL FROM:"):
                    mail_from = line.decode("utf-8", errors="replace")[10:].strip()
                    conn.sendall(b"250 2.1.0 OK\r\n")
                elif cmd_upper.startswith("RCPT TO:"):
                    rcpt_to.append(line.decode("utf-8", errors="replace")[8:].strip())
                    conn.sendall(b"250 2.1.5 OK\r\n")
                elif cmd_upper == "DATA":
                    in_data = True
                    data_lines = []
                    conn.sendall(b"354 End data with <CR><LF>.<CR><LF>\r\n")
                elif cmd_upper == "QUIT":
                    conn.sendall(b"221 2.0.0 Bye\r\n")
                    return
                else:
                    conn.sendall(b"250 OK\r\n")


class Stage54SmtpAndCorsIntegrationTests(TransactionTestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.smtp = _MiniSMTPServer()
        self.smtp.start()

    def tearDown(self):
        self.smtp.stop()

    def test_real_smtp_registration_verification_and_password_reset_flow(self):
        with override_settings(
            EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
            EMAIL_HOST="127.0.0.1",
            EMAIL_PORT=self.smtp.port,
            EMAIL_USE_TLS=False,
            EMAIL_USE_SSL=False,
            EMAIL_HOST_USER="",
            EMAIL_HOST_PASSWORD="",
            DEFAULT_FROM_EMAIL="SignAssist <noreply@signassist.example>",
            FRONTEND_BASE_URL="https://app.signassist.example",
        ):
            # 1. Register triggers real TCP SMTP delivery
            reg = self.client.post(
                "/api/v1/accounts/register/",
                {
                    "email": "smtpuser@signassist.example",
                    "password": "StrongPassword!2026",
                    "display_name": "SMTP User",
                },
                format="json",
            )
            self.assertEqual(reg.status_code, status.HTTP_201_CREATED)
            self.assertEqual(len(self.smtp.messages), 1)
            verify_mail = self.smtp.messages[0]
            self.assertIn("smtpuser@signassist.example", verify_mail["rcpt_to"][0])
            self.assertIn("https://app.signassist.example/verify-email?token=", verify_mail["body"])

            verify_token = unquote(
                re.search(r"/verify-email\?token=([A-Za-z0-9_\-]+)", verify_mail["body"]).group(1)
            )

            # 2. Verify via token parsed from real SMTP payload
            ver_resp = self.client.post(
                "/api/v1/accounts/verify-email/",
                {"token": verify_token},
                format="json",
            )
            self.assertEqual(ver_resp.status_code, status.HTTP_200_OK)

            # 3. Verified user logs in
            login_resp = self.client.post(
                "/api/v1/auth/token/",
                {"email": "smtpuser@signassist.example", "password": "StrongPassword!2026"},
                format="json",
            )
            self.assertEqual(login_resp.status_code, status.HTTP_200_OK)

            # 4. Forgot password triggers real TCP SMTP reset link
            forgot_resp = self.client.post(
                "/api/v1/accounts/forgot-password/",
                {"email": "smtpuser@signassist.example"},
                format="json",
            )
            self.assertEqual(forgot_resp.status_code, status.HTTP_200_OK)
            self.assertEqual(len(self.smtp.messages), 2)
            reset_mail = self.smtp.messages[1]
            self.assertIn("https://app.signassist.example/reset-password?token=", reset_mail["body"])

            reset_token = unquote(
                re.search(r"/reset-password\?token=([A-Za-z0-9_\-]+)", reset_mail["body"]).group(1)
            )

            # 5. Complete reset with token parsed from real SMTP payload
            reset_resp = self.client.post(
                "/api/v1/accounts/reset-password/",
                {"token": reset_token, "new_password": "NewStrongPassword!2026"},
                format="json",
            )
            self.assertEqual(reset_resp.status_code, status.HTTP_200_OK)

            new_login = self.client.post(
                "/api/v1/auth/token/",
                {"email": "smtpuser@signassist.example", "password": "NewStrongPassword!2026"},
                format="json",
            )
            self.assertEqual(new_login.status_code, status.HTTP_200_OK)
            self.assertTrue(User.objects.get(email="smtpuser@signassist.example").email_verified)

    @override_settings(
        CORS_ALLOWED_ORIGINS=["https://app.signassist.example"],
        CORS_ALLOW_ALL_ORIGINS=False,
    )
    def test_cors_allows_production_origin_and_blocks_unauthorized_origin(self):
        allowed_preflight = self.client.options(
            "/api/v1/auth/token/",
            HTTP_ORIGIN="https://app.signassist.example",
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS="authorization,content-type,x-idempotency-key",
        )
        self.assertEqual(
            allowed_preflight.headers.get("Access-Control-Allow-Origin"),
            "https://app.signassist.example",
        )

        disallowed_preflight = self.client.options(
            "/api/v1/auth/token/",
            HTTP_ORIGIN="https://evil.example",
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
        )
        self.assertIsNone(disallowed_preflight.headers.get("Access-Control-Allow-Origin"))
