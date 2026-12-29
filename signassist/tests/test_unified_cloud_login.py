import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from database import DatabaseManager
from modules.login import LoginFrame
from sync.api_client import AuthenticationError, NetworkUnavailableError


class _FakeLabel:
    def __init__(self):
        self.text = ""
        self.text_color = ""

    def configure(self, **kwargs):
        if "text" in kwargs:
            self.text = kwargs["text"]
        if "text_color" in kwargs:
            self.text_color = kwargs["text_color"]


class _FakeEntry:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value


class TestUnifiedCloudLogin(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test.db")
        self.db = DatabaseManager(db_path=self.db_path)

        # Build LoginFrame without spinning up a Tk window
        self.frame = object.__new__(LoginFrame)
        self.frame.db_manager = self.db
        self.frame.login_status = _FakeLabel()
        self.frame.login_user = _FakeEntry()
        self.frame.login_pass = _FakeEntry()
        self.frame.update_idletasks = lambda: None
        self.on_success = MagicMock()
        self.frame.on_login_success = self.on_success

        self.sync_coordinator = MagicMock()
        self.sync_coordinator.auth_manager.allow_insecure_localhost = True
        self.frame.sync_coordinator = self.sync_coordinator

    def tearDown(self):
        self.tmpdir.cleanup()

    def _count_users(self, email):
        with self.db.get_connection() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM users WHERE LOWER(username) = LOWER(?)", (email,)
            ).fetchone()[0]

    @patch("sync.api_client.CloudAPIClient")
    def test_successful_cloud_login_reuses_tokens(self, mock_client_cls):
        tokens = {"access": "acc-123", "refresh": "ref-456"}
        mock_client_cls.return_value.obtain_token.return_value = tokens

        self.frame.login_user = _FakeEntry("  Alice@Example.com  ")
        self.frame.login_pass = _FakeEntry("ValidPass123!")
        self.frame._handle_login()

        mock_client_cls.return_value.obtain_token.assert_called_once_with(
            "alice@example.com", "ValidPass123!"
        )
        self.sync_coordinator.auth_manager.link_account.assert_called_once()
        kwargs = self.sync_coordinator.auth_manager.link_account.call_args.kwargs
        self.assertEqual(kwargs["email"], "alice@example.com")
        self.assertEqual(kwargs["tokens"], tokens)
        self.on_success.assert_called_once()
        self.assertEqual(self.frame.login_status.text, "Login successful!")
        self.assertEqual(self._count_users("alice@example.com"), 1)

    @patch("sync.api_client.CloudAPIClient")
    def test_incorrect_password_rejected_without_local_user(self, mock_client_cls):
        mock_client_cls.return_value.obtain_token.side_effect = AuthenticationError(
            "No active account found with the given credentials"
        )
        self.frame.login_user = _FakeEntry("bob@example.com")
        self.frame.login_pass = _FakeEntry("WrongPass!")
        self.frame._handle_login()

        self.on_success.assert_not_called()
        self.sync_coordinator.auth_manager.link_account.assert_not_called()
        self.assertEqual(self.frame.login_status.text_color, "#EF4444")
        self.assertEqual(self._count_users("bob@example.com"), 0)

    @patch("sync.api_client.CloudAPIClient")
    def test_network_failure_does_not_create_user(self, mock_client_cls):
        mock_client_cls.return_value.obtain_token.side_effect = NetworkUnavailableError("offline")
        self.frame.login_user = _FakeEntry("netfail@example.com")
        self.frame.login_pass = _FakeEntry("Pass123!")
        self.frame._handle_login()

        self.on_success.assert_not_called()
        self.assertIn("cannot reach cloud server", self.frame.login_status.text.lower())
        self.assertEqual(self._count_users("netfail@example.com"), 0)

    @patch("sync.api_client.CloudAPIClient")
    def test_link_failure_rolls_back_new_local_user(self, mock_client_cls):
        mock_client_cls.return_value.obtain_token.return_value = {
            "access": "acc-1",
            "refresh": "ref-1",
        }
        self.sync_coordinator.auth_manager.link_account.side_effect = RuntimeError("Link failed")

        self.frame.login_user = _FakeEntry("rollback@example.com")
        self.frame.login_pass = _FakeEntry("Pass123!")
        self.frame._handle_login()

        self.on_success.assert_not_called()
        self.assertIn("Cloud sign-in failed", self.frame.login_status.text)
        self.assertEqual(self._count_users("rollback@example.com"), 0)

    @patch("sync.api_client.CloudAPIClient")
    def test_existing_local_user_offline_login(self, mock_client_cls):
        uid, _ = self.db.register_user("local@example.com", "LocalPass123!")
        self.assertIsNotNone(uid)

        self.frame.login_user = _FakeEntry("local@example.com")
        self.frame.login_pass = _FakeEntry("LocalPass123!")
        self.frame._handle_login()

        mock_client_cls.assert_not_called()
        self.on_success.assert_called_once()
        self.assertEqual(self.on_success.call_args.args[0]["id"], uid)


if __name__ == "__main__":
    unittest.main()
