import platform
import socket
import threading
import uuid

from .api_client import (
    AuthenticationError,
    CloudAPIClient,
    CloudAPIError,
    DeviceRevokedError,
    redact_sensitive_text,
    validate_base_url,
)
from .keystore import KeyStore, SessionTokenVault


class CloudAuthManager:
    """
    Manages local-user <-> cloud-account linking, JWT session tokens,
    device registration, HMAC secret storage, and two-phase key rotation.
    """

    def __init__(
        self,
        db_manager,
        keystore: KeyStore = None,
        allow_insecure_localhost: bool = False,
        session_factory=None,
    ):
        self.db_manager = db_manager
        self.keystore = keystore or KeyStore()
        self.allow_insecure_localhost = allow_insecure_localhost
        self.session_factory = session_factory
        self.token_vault = SessionTokenVault()
        self._refresh_locks = {}
        self._lock = threading.Lock()

    def _get_user_lock(self, local_user_id: int) -> threading.Lock:
        with self._lock:
            uid = int(local_user_id)
            if uid not in self._refresh_locks:
                self._refresh_locks[uid] = threading.Lock()
            return self._refresh_locks[uid]

    def get_linked_account(self, local_user_id: int):
        with self.db_manager.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM sync_accounts WHERE local_user_id = ?",
                (local_user_id,),
            ).fetchone()
            return dict(row) if row else None

    def get_device_credentials(self, local_user_id: int):
        with self.db_manager.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM device_credentials WHERE local_user_id = ?",
                (local_user_id,),
            ).fetchone()
            return dict(row) if row else None

    def _ensure_sync_state(self, conn, local_user_id: int, device_uuid: str = ""):
        conn.execute(
            """
            INSERT INTO sync_state (local_user_id, device_uuid, sync_status)
            VALUES (?, ?, 'IDLE')
            ON CONFLICT(local_user_id) DO UPDATE SET
                device_uuid = CASE
                    WHEN excluded.device_uuid != '' THEN excluded.device_uuid
                    ELSE sync_state.device_uuid
                END
            """,
            (local_user_id, device_uuid),
        )

    def _build_raw_client(self, base_url: str, local_user_id: int = None) -> CloudAPIClient:
        session = self.session_factory() if self.session_factory else None
        clock_offset = 0.0
        if local_user_id is not None:
            with self.db_manager.get_connection() as conn:
                row = conn.execute(
                    "SELECT clock_offset_sec FROM sync_state WHERE local_user_id = ?",
                    (local_user_id,),
                ).fetchone()
                if row:
                    clock_offset = float(row["clock_offset_sec"] or 0.0)

        def _token_provider(force_refresh: bool = False):
            if local_user_id is None:
                return None
            return self.get_valid_access_token(local_user_id, force_refresh=force_refresh)

        def _device_secret_provider():
            if local_user_id is None:
                return None
            return self.keystore.get_secret(local_user_id, "device_secret")

        def _clock_cb(new_offset: float):
            if local_user_id is None:
                return
            with self.db_manager.get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO sync_state (local_user_id, clock_offset_sec)
                    VALUES (?, ?)
                    ON CONFLICT(local_user_id) DO UPDATE SET clock_offset_sec = excluded.clock_offset_sec
                    """,
                    (local_user_id, float(new_offset)),
                )
                conn.commit()

        return CloudAPIClient(
            base_url=base_url,
            allow_insecure_localhost=self.allow_insecure_localhost,
            session=session,
            token_provider=_token_provider,
            device_secret_provider=_device_secret_provider,
            clock_offset_callback=_clock_cb,
            clock_offset_sec=clock_offset,
        )

    def get_valid_access_token(self, local_user_id: int, force_refresh: bool = False):
        if not force_refresh:
            cached = self.token_vault.get_valid_access_token(local_user_id)
            if cached:
                return cached

        with self._get_user_lock(local_user_id):
            if not force_refresh:
                cached = self.token_vault.get_valid_access_token(local_user_id)
                if cached:
                    return cached

            account = self.get_linked_account(local_user_id)
            if not account or not account.get("is_cloud_enabled"):
                return None

            refresh_tok = self.keystore.get_secret(local_user_id, "refresh_token")
            if not refresh_tok:
                return None

            client = self._build_raw_client(account["base_url"], local_user_id=None)
            try:
                tokens = client.refresh_token(refresh_tok)
            except CloudAPIError as exc:
                if exc.status_code in (400, 401):
                    self.token_vault.clear(local_user_id)
                    self.keystore.delete_secret(local_user_id, "refresh_token")
                    with self.db_manager.get_connection() as conn:
                        conn.execute(
                            "UPDATE sync_state SET sync_status = 'REAUTH_REQUIRED', last_error = ? WHERE local_user_id = ?",
                            (str(exc)[:300], local_user_id),
                        )
                        conn.commit()
                    return None
                raise

            new_access = tokens.get("access")
            new_refresh = tokens.get("refresh") or refresh_tok
            if not new_access:
                return None

            self.token_vault.set_access_token(local_user_id, new_access)
            self.keystore.set_secret(local_user_id, "refresh_token", new_refresh)
            return new_access

    def link_account(
        self,
        local_user_id: int,
        base_url: str,
        email: str,
        password: str,
        device_name: str = None,
        tokens: dict = None,
    ) -> dict:
        """
        Authenticates against an admin-provisioned cloud account via JWT, links it
        strictly to `local_user_id`, and registers this desktop device if not registered.
        If `tokens` is provided from an already-validated obtain_token() call, it is
        reused to avoid a duplicate authentication request.
        """
        clean_url = validate_base_url(
            base_url, allow_insecure_localhost=self.allow_insecure_localhost
        )
        existing = self.get_linked_account(local_user_id)

        if tokens is None:
            raw_client = self._build_raw_client(clean_url, local_user_id=None)
            tokens = raw_client.obtain_token(email.strip(), password)
        access_tok = tokens["access"]
        refresh_tok = tokens["refresh"]

        me_client = CloudAPIClient(
            base_url=clean_url,
            allow_insecure_localhost=self.allow_insecure_localhost,
            session=self.session_factory() if self.session_factory else None,
            token_provider=lambda force_refresh=False: access_tok,
        )
        profile = me_client.get_me()
        remote_uuid = str(profile["uuid"])
        remote_email = profile["email"]

        if existing and existing["remote_user_uuid"] != remote_uuid:
            raise AuthenticationError(
                "Local user is already linked to a different cloud account. Unlink first."
            )

        # Persist link metadata & store refresh token outside SQLite
        self.keystore.set_secret(local_user_id, "refresh_token", refresh_tok)
        self.token_vault.set_access_token(local_user_id, access_tok)

        with self.db_manager.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO sync_accounts (local_user_id, remote_user_uuid, remote_email, base_url, last_auth_at, is_cloud_enabled)
                VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP, 1)
                ON CONFLICT(local_user_id) DO UPDATE SET
                    remote_email = excluded.remote_email,
                    base_url = excluded.base_url,
                    last_auth_at = CURRENT_TIMESTAMP,
                    is_cloud_enabled = 1
                """,
                (local_user_id, remote_uuid, remote_email, clean_url),
            )
            self._ensure_sync_state(conn, local_user_id)
            conn.commit()

        # Register device if missing or previously revoked
        dev = self.get_device_credentials(local_user_id)
        secret_present = bool(self.keystore.get_secret(local_user_id, "device_secret"))
        if not dev or dev.get("is_revoked") or not secret_present:
            chosen_name = (device_name or f"{socket.gethostname()}-desktop")[:120]
            os_info = f"{platform.system()} {platform.release()}"[:120]
            reg_data = me_client.register_device(
                device_name=chosen_name,
                device_type="desktop",
                os_info=os_info,
                idempotency_key=str(uuid.uuid4()),
            )
            device_uuid = str(reg_data["id"])
            raw_secret = reg_data.get("raw_secret")
            if not raw_secret:
                raise CloudAPIError("Device registration did not return raw_secret.")

            self.keystore.set_secret(local_user_id, "device_secret", raw_secret)
            self.keystore.delete_secret(local_user_id, "pending_device_secret")

            with self.db_manager.get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO device_credentials (
                        local_user_id, device_uuid, device_name, device_type, os_info, key_version, is_revoked
                    )
                    VALUES (?, ?, ?, 'desktop', ?, ?, 0)
                    ON CONFLICT(local_user_id) DO UPDATE SET
                        device_uuid = excluded.device_uuid,
                        device_name = excluded.device_name,
                        os_info = excluded.os_info,
                        key_version = excluded.key_version,
                        pending_key_version = NULL,
                        is_revoked = 0,
                        registered_at = CURRENT_TIMESTAMP
                    """,
                    (
                        local_user_id,
                        device_uuid,
                        chosen_name,
                        os_info,
                        int(reg_data.get("key_version", 1)),
                    ),
                )
                self._ensure_sync_state(conn, local_user_id, device_uuid=device_uuid)
                conn.execute(
                    "UPDATE sync_state SET sync_status = 'IDLE', last_error = '' WHERE local_user_id = ?",
                    (local_user_id,),
                )
                conn.commit()

            # Immediate HMAC verification & initial clock skew synchronization
            client = self.get_client(local_user_id)
            verify_res = client.verify_device(device_uuid)
            with self.db_manager.get_connection() as conn:
                conn.execute(
                    "UPDATE device_credentials SET last_verified_at = CURRENT_TIMESTAMP WHERE local_user_id = ?",
                    (local_user_id,),
                )
                conn.commit()
            dev = self.get_device_credentials(local_user_id)
        else:
            # Verify existing device cleanly
            client = self.get_client(local_user_id)
            try:
                client.verify_device(dev["device_uuid"])
            except DeviceRevokedError:
                self.mark_device_revoked(local_user_id, "Device was revoked on server.")
                raise

        return {
            "remote_user_uuid": remote_uuid,
            "remote_email": remote_email,
            "device_uuid": dev["device_uuid"],
            "device_name": dev["device_name"],
            "key_version": dev["key_version"],
        }

    def get_client(self, local_user_id: int) -> CloudAPIClient:
        account = self.get_linked_account(local_user_id)
        if not account or not account.get("is_cloud_enabled"):
            raise AuthenticationError("Cloud account is not linked.")
        return self._build_raw_client(account["base_url"], local_user_id=local_user_id)

    def mark_device_revoked(self, local_user_id: int, reason: str = "Device revoked"):
        self.token_vault.clear(local_user_id)
        safe_reason = redact_sensitive_text(reason or "Device revoked", max_len=300)
        with self.db_manager.get_connection() as conn:
            conn.execute(
                "UPDATE device_credentials SET is_revoked = 1 WHERE local_user_id = ?",
                (local_user_id,),
            )
            conn.execute(
                "UPDATE sync_state SET sync_status = 'DEVICE_REVOKED', last_error = ? WHERE local_user_id = ?",
                (safe_reason, local_user_id),
            )
            conn.commit()

    def rotate_device_secret(self, local_user_id: int) -> dict:
        """
        Two-phase HMAC secret rotation:
        1. Request pending secret -> store pending_device_secret before confirming.
        2. Sign confirm-rotation with pending_device_secret.
        3. Promote pending -> active in KeyStore and SQLite metadata.
        """
        dev = self.get_device_credentials(local_user_id)
        if not dev or dev.get("is_revoked"):
            raise DeviceRevokedError("No active registered device to rotate.")

        client = self.get_client(local_user_id)
        device_uuid = dev["device_uuid"]

        # Recover any staged pending rotation first
        staged_secret = self.keystore.get_secret(local_user_id, "pending_device_secret")
        if dev.get("pending_key_version") and staged_secret:
            confirm_key = str(
                uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    f"signassist:confirm-rotate:{device_uuid}:v{int(dev['pending_key_version'])}",
                )
            )
            try:
                conf = client.confirm_device_rotation(
                    device_uuid, staged_secret, idempotency_key=confirm_key
                )
                return self._promote_rotated_secret(local_user_id, staged_secret, conf)
            except CloudAPIError:
                self.keystore.delete_secret(local_user_id, "pending_device_secret")
                with self.db_manager.get_connection() as conn:
                    conn.execute(
                        "UPDATE device_credentials SET pending_key_version = NULL WHERE local_user_id = ?",
                        (local_user_id,),
                    )
                    conn.commit()

        rot_key = str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"signassist:rotate:{device_uuid}:v{int(dev['key_version'])}",
            )
        )
        rot = client.rotate_device_secret(device_uuid, idempotency_key=rot_key)
        pending_ver = int(rot["pending_key_version"])
        new_secret = rot["new_raw_secret"]

        # Persist pending secret BEFORE confirm so crash recovery can finish promotion
        self.keystore.set_secret(local_user_id, "pending_device_secret", new_secret)
        with self.db_manager.get_connection() as conn:
            conn.execute(
                "UPDATE device_credentials SET pending_key_version = ? WHERE local_user_id = ?",
                (pending_ver, local_user_id),
            )
            conn.commit()

        confirm_key = str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"signassist:confirm-rotate:{device_uuid}:v{pending_ver}",
            )
        )
        conf = client.confirm_device_rotation(
            device_uuid, new_secret, idempotency_key=confirm_key
        )
        return self._promote_rotated_secret(local_user_id, new_secret, conf)

    def _promote_rotated_secret(self, local_user_id: int, new_secret: str, conf: dict) -> dict:
        new_ver = int(conf["key_version"])
        self.keystore.set_secret(local_user_id, "device_secret", new_secret)
        self.keystore.delete_secret(local_user_id, "pending_device_secret")
        with self.db_manager.get_connection() as conn:
            conn.execute(
                """
                UPDATE device_credentials
                SET key_version = ?, pending_key_version = NULL, last_verified_at = CURRENT_TIMESTAMP
                WHERE local_user_id = ?
                """,
                (new_ver, local_user_id),
            )
            conn.commit()
        return conf

    def logout_local_session(self, local_user_id: int = None):
        """Clear in-memory JWT access tokens on desktop sign-out without deleting offline link."""
        self.token_vault.clear(local_user_id)

    def unlink_account(self, local_user_id: int):
        """
        Best-effort refresh token blacklist, removes KeyStore secrets for this user,
        and clears sync_accounts / device_credentials / sync_state without touching
        local Phase 1 gestures, samples, or mappings.
        """
        account = self.get_linked_account(local_user_id)
        refresh_tok = self.keystore.get_secret(local_user_id, "refresh_token")
        if account and refresh_tok:
            try:
                client = self._build_raw_client(account["base_url"], local_user_id=None)
                client.blacklist_token(refresh_tok)
            except Exception:
                pass

        self.token_vault.clear(local_user_id)
        self.keystore.clear_user_secrets(local_user_id)

        with self.db_manager.get_connection() as conn:
            conn.execute("DELETE FROM sync_accounts WHERE local_user_id = ?", (local_user_id,))
            conn.execute("DELETE FROM device_credentials WHERE local_user_id = ?", (local_user_id,))
            conn.execute("DELETE FROM sync_state WHERE local_user_id = ?", (local_user_id,))
            conn.commit()
