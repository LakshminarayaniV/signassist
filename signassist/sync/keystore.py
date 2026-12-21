import base64
import ctypes
import ctypes.wintypes as wt
import hashlib
import json
import os
import platform
import tempfile
import threading
import time


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wt.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


class _CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", wt.DWORD),
        ("Type", wt.DWORD),
        ("TargetName", wt.LPWSTR),
        ("Comment", wt.LPWSTR),
        ("LastWritten", wt.FILETIME),
        ("CredentialBlobSize", wt.DWORD),
        ("CredentialBlob", wt.LPBYTE),
        ("Persist", wt.DWORD),
        ("AttributeCount", wt.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wt.LPWSTR),
        ("UserName", wt.LPWSTR),
    ]


class DPAPIVaultBackend:
    """
    Windows DPAPI encrypted secret store (`CryptProtectData` / `CryptUnprotectData`).
    Falls back cleanly only within explicit non-Windows test environments if needed,
    though Windows DPAPI is always preferred on Windows.
    """

    CRYPTPROTECT_UI_FORBIDDEN = 0x01

    def __init__(self, store_dir: str):
        self.store_dir = store_dir
        os.makedirs(self.store_dir, exist_ok=True)
        self._lock = threading.Lock()

    def _entry_path(self, key: str) -> str:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return os.path.join(self.store_dir, f"{digest}.dpapi")

    @classmethod
    def _protect(cls, plaintext_bytes: bytes) -> bytes:
        if platform.system() != "Windows":
            raise RuntimeError("Windows DPAPI is only available on Windows.")
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_string_buffer(plaintext_bytes, len(plaintext_bytes))
        in_blob = _DATA_BLOB(len(plaintext_bytes), buf)
        out_blob = _DATA_BLOB()
        ok = crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            "SignAssistSecret",
            None,
            None,
            None,
            cls.CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
        if not ok:
            raise OSError("CryptProtectData failed.")
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)

    @classmethod
    def _unprotect(cls, encrypted_bytes: bytes) -> bytes:
        if platform.system() != "Windows":
            raise RuntimeError("Windows DPAPI is only available on Windows.")
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_string_buffer(encrypted_bytes, len(encrypted_bytes))
        in_blob = _DATA_BLOB(len(encrypted_bytes), buf)
        out_blob = _DATA_BLOB()
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            None,
            None,
            None,
            cls.CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
        if not ok:
            raise OSError("CryptUnprotectData failed.")
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)

    def set_secret(self, key: str, value: str):
        path = self._entry_path(key)
        encrypted = self._protect(value.encode("utf-8"))
        with self._lock:
            os.makedirs(self.store_dir, exist_ok=True)
            fd, tmp_path = tempfile.mkstemp(dir=self.store_dir, prefix=".tmp_", suffix=".dpapi")
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(encrypted)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp_path, path)
            except Exception:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                raise

    def get_secret(self, key: str):
        path = self._entry_path(key)
        with self._lock:
            if not os.path.exists(path):
                return None
            with open(path, "rb") as fh:
                encrypted = fh.read()
        if not encrypted:
            return None
        return self._unprotect(encrypted).decode("utf-8")

    def delete_secret(self, key: str):
        path = self._entry_path(key)
        with self._lock:
            if os.path.exists(path):
                os.remove(path)


class WinCredBackend:
    """Native Windows Credential Manager backend via advapi32.dll."""

    CRED_TYPE_GENERIC = 1
    CRED_PERSIST_LOCAL_MACHINE = 2

    def __init__(self):
        if platform.system() != "Windows":
            raise RuntimeError("Windows Credential Manager requires Windows.")
        self._adv = ctypes.windll.advapi32
        self._adv.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIALW), wt.DWORD]
        self._adv.CredWriteW.restype = wt.BOOL
        self._adv.CredReadW.argtypes = [
            wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.POINTER(ctypes.POINTER(_CREDENTIALW))
        ]
        self._adv.CredReadW.restype = wt.BOOL
        self._adv.CredDeleteW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD]
        self._adv.CredDeleteW.restype = wt.BOOL
        self._adv.CredFree.argtypes = [ctypes.c_void_p]

    def set_secret(self, key: str, value: str):
        encoded = value.encode("utf-16-le")
        buf = (ctypes.c_ubyte * len(encoded)).from_buffer_copy(encoded)
        cred = _CREDENTIALW(
            0,
            self.CRED_TYPE_GENERIC,
            key,
            None,
            wt.FILETIME(),
            len(encoded),
            ctypes.cast(buf, wt.LPBYTE),
            self.CRED_PERSIST_LOCAL_MACHINE,
            0,
            None,
            None,
            "SignAssist",
        )
        if not self._adv.CredWriteW(ctypes.byref(cred), 0):
            raise OSError("CredWriteW failed.")

    def get_secret(self, key: str):
        pcred = ctypes.POINTER(_CREDENTIALW)()
        if not self._adv.CredReadW(key, self.CRED_TYPE_GENERIC, 0, ctypes.byref(pcred)):
            return None
        try:
            blob = pcred.contents.CredentialBlob
            size = pcred.contents.CredentialBlobSize
            if not blob or size <= 0:
                return None
            return ctypes.string_at(blob, size).decode("utf-16-le")
        finally:
            self._adv.CredFree(pcred)

    def delete_secret(self, key: str):
        self._adv.CredDeleteW(key, self.CRED_TYPE_GENERIC, 0)


class KeyStore:
    """
    User-scoped secure secret store for refresh tokens and device HMAC secrets.
    Never persists raw secrets into SQLite or logs.
    Tries `keyring` / Windows Credential Manager, falling back automatically
    to Windows DPAPI encrypted storage.
    """

    SERVICE_NAME = "SignAssistSync"

    def __init__(self, store_dir: str = None, prefer_os_credman: bool = True):
        if store_dir is None:
            try:
                from ..app_paths import get_keystore_dir
            except Exception:
                from app_paths import get_keystore_dir
            store_dir = get_keystore_dir()
        self._dpapi = DPAPIVaultBackend(store_dir)
        self._wincred = None
        self._keyring = None

        if prefer_os_credman:
            try:
                import keyring  # type: ignore

                self._keyring = keyring
            except Exception:
                self._keyring = None
            if self._keyring is None and platform.system() == "Windows":
                try:
                    self._wincred = WinCredBackend()
                except Exception:
                    self._wincred = None

    @staticmethod
    def _scoped_key(local_user_id: int, name: str) -> str:
        return f"SignAssist:u{int(local_user_id)}:{name}"

    def set_secret(self, local_user_id: int, name: str, value: str):
        key = self._scoped_key(local_user_id, name)
        if self._keyring is not None:
            try:
                self._keyring.set_password(self.SERVICE_NAME, key, value)
                return
            except Exception:
                pass
        if self._wincred is not None:
            try:
                self._wincred.set_secret(key, value)
                return
            except Exception:
                pass
        self._dpapi.set_secret(key, value)

    def get_secret(self, local_user_id: int, name: str):
        key = self._scoped_key(local_user_id, name)
        if self._keyring is not None:
            try:
                val = self._keyring.get_password(self.SERVICE_NAME, key)
                if val is not None:
                    return val
            except Exception:
                pass
        if self._wincred is not None:
            try:
                val = self._wincred.get_secret(key)
                if val is not None:
                    return val
            except Exception:
                pass
        return self._dpapi.get_secret(key)

    def delete_secret(self, local_user_id: int, name: str):
        key = self._scoped_key(local_user_id, name)
        if self._keyring is not None:
            try:
                self._keyring.delete_password(self.SERVICE_NAME, key)
            except Exception:
                pass
        if self._wincred is not None:
            try:
                self._wincred.delete_secret(key)
            except Exception:
                pass
        self._dpapi.delete_secret(key)

    def clear_user_secrets(self, local_user_id: int):
        for name in ("refresh_token", "device_secret", "pending_device_secret"):
            self.delete_secret(local_user_id, name)


class SessionTokenVault:
    """In-memory-only JWT access token store scoped per local user."""

    def __init__(self):
        self._lock = threading.Lock()
        self._tokens = {}

    @staticmethod
    def _extract_exp(access_token: str) -> int:
        try:
            parts = access_token.split(".")
            if len(parts) < 2:
                return 0
            b64 = parts[1] + "=" * ((4 - len(parts[1]) % 4) % 4)
            payload = json.loads(base64.urlsafe_b64decode(b64.encode("utf-8")).decode("utf-8"))
            return int(payload.get("exp", 0))
        except Exception:
            return 0

    def set_access_token(self, local_user_id: int, access_token: str):
        with self._lock:
            self._tokens[int(local_user_id)] = {
                "token": access_token,
                "exp": self._extract_exp(access_token),
            }

    def get_valid_access_token(self, local_user_id: int, min_ttl_seconds: int = 120):
        with self._lock:
            entry = self._tokens.get(int(local_user_id))
            if not entry:
                return None
            exp = entry["exp"]
            if exp and time.time() >= (exp - min_ttl_seconds):
                return None
            return entry["token"]

    def clear(self, local_user_id: int = None):
        with self._lock:
            if local_user_id is None:
                self._tokens.clear()
            else:
                self._tokens.pop(int(local_user_id), None)
