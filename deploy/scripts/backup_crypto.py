"""
Cross-platform authenticated backup encryption using OpenSSL libcrypto (AES-256-GCM)
with PBKDF2-HMAC-SHA256 key derivation. Zero third-party packages required.
"""

import ctypes
import ctypes.util
import hashlib
import os
import secrets
import ssl
from pathlib import Path


MAGIC_HEADER = b"SABKP01\x00"  # 8 bytes
SALT_LEN = 16
NONCE_LEN = 12
TAG_LEN = 16
PBKDF2_ITERATIONS = 200_000
EVP_CTRL_GCM_SET_IVLEN = 0x9
EVP_CTRL_GCM_GET_TAG = 0x10
EVP_CTRL_GCM_SET_TAG = 0x11


def _load_libcrypto():
    if os.name == "nt":
        dll_dir = Path(ssl._ssl.__file__).resolve().parent
        for name in ("libcrypto-3-x64.dll", "libcrypto-3.dll", "libcrypto-1_1.dll"):
            candidate = dll_dir / name
            if candidate.exists():
                lib = ctypes.CDLL(str(candidate))
                break
        else:
            found = ctypes.util.find_library("libcrypto")
            if not found:
                raise RuntimeError("OpenSSL libcrypto DLL not found.")
            lib = ctypes.CDLL(found)
    else:
        for name in ("libcrypto.so.3", "libcrypto.so.1.1"):
            try:
                lib = ctypes.CDLL(name)
                break
            except OSError:
                continue
        else:
            found = ctypes.util.find_library("crypto")
            if not found:
                raise RuntimeError("OpenSSL libcrypto shared library not found.")
            lib = ctypes.CDLL(found)

    c_vp = ctypes.c_void_p
    c_int = ctypes.c_int
    c_char_p = ctypes.c_char_p
    lib.EVP_CIPHER_CTX_new.restype = c_vp
    lib.EVP_CIPHER_CTX_free.argtypes = [c_vp]
    lib.EVP_aes_256_gcm.restype = c_vp
    lib.EVP_CIPHER_CTX_ctrl.argtypes = [c_vp, c_int, c_int, c_vp]
    lib.EVP_CIPHER_CTX_ctrl.restype = c_int
    lib.EVP_EncryptInit_ex.argtypes = [c_vp, c_vp, c_vp, c_char_p, c_char_p]
    lib.EVP_EncryptInit_ex.restype = c_int
    lib.EVP_EncryptUpdate.argtypes = [c_vp, ctypes.POINTER(ctypes.c_ubyte), ctypes.POINTER(c_int), c_char_p, c_int]
    lib.EVP_EncryptUpdate.restype = c_int
    lib.EVP_EncryptFinal_ex.argtypes = [c_vp, ctypes.POINTER(ctypes.c_ubyte), ctypes.POINTER(c_int)]
    lib.EVP_EncryptFinal_ex.restype = c_int
    lib.EVP_DecryptInit_ex.argtypes = [c_vp, c_vp, c_vp, c_char_p, c_char_p]
    lib.EVP_DecryptInit_ex.restype = c_int
    lib.EVP_DecryptUpdate.argtypes = [c_vp, ctypes.POINTER(ctypes.c_ubyte), ctypes.POINTER(c_int), c_char_p, c_int]
    lib.EVP_DecryptUpdate.restype = c_int
    lib.EVP_DecryptFinal_ex.argtypes = [c_vp, ctypes.POINTER(ctypes.c_ubyte), ctypes.POINTER(c_int)]
    lib.EVP_DecryptFinal_ex.restype = c_int
    return lib


def _derive_key(passphrase: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac(
        "sha256",
        passphrase.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
        dklen=32,
    )


def encrypt_file(src_path: Path, dst_path: Path, passphrase: str) -> None:
    plaintext = src_path.read_bytes()
    salt = secrets.token_bytes(SALT_LEN)
    nonce = secrets.token_bytes(NONCE_LEN)
    key = _derive_key(passphrase, salt)

    lib = _load_libcrypto()
    ctx = lib.EVP_CIPHER_CTX_new()
    if not ctx:
        raise RuntimeError("Failed to allocate OpenSSL EVP_CIPHER_CTX.")
    try:
        cipher = lib.EVP_aes_256_gcm()
        if lib.EVP_EncryptInit_ex(ctx, cipher, None, None, None) != 1:
            raise RuntimeError("EVP_EncryptInit_ex failed.")
        if lib.EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_IVLEN, NONCE_LEN, None) != 1:
            raise RuntimeError("EVP_CIPHER_CTX_ctrl SET_IVLEN failed.")
        if lib.EVP_EncryptInit_ex(ctx, None, None, key, nonce) != 1:
            raise RuntimeError("EVP_EncryptInit_ex key/iv failed.")

        out_buf = (ctypes.c_ubyte * (len(plaintext) + 16))()
        out_len = ctypes.c_int(0)
        if plaintext:
            if lib.EVP_EncryptUpdate(ctx, out_buf, ctypes.byref(out_len), plaintext, len(plaintext)) != 1:
                raise RuntimeError("EVP_EncryptUpdate failed.")
        ciphertext = bytes(out_buf[: out_len.value])

        fin_buf = (ctypes.c_ubyte * 16)()
        fin_len = ctypes.c_int(0)
        if lib.EVP_EncryptFinal_ex(ctx, fin_buf, ctypes.byref(fin_len)) != 1:
            raise RuntimeError("EVP_EncryptFinal_ex failed.")
        ciphertext += bytes(fin_buf[: fin_len.value])

        tag_buf = (ctypes.c_ubyte * TAG_LEN)()
        if lib.EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_GET_TAG, TAG_LEN, ctypes.cast(tag_buf, ctypes.c_void_p)) != 1:
            raise RuntimeError("EVP_CIPHER_CTX_ctrl GET_TAG failed.")
        tag = bytes(tag_buf)
    finally:
        lib.EVP_CIPHER_CTX_free(ctx)

    dst_path.write_bytes(MAGIC_HEADER + salt + nonce + tag + ciphertext)


def decrypt_file(src_path: Path, dst_path: Path, passphrase: str) -> None:
    blob = src_path.read_bytes()
    header_len = len(MAGIC_HEADER) + SALT_LEN + NONCE_LEN + TAG_LEN
    if len(blob) < header_len or not blob.startswith(MAGIC_HEADER):
        raise ValueError("Invalid encrypted backup bundle header.")

    offset = len(MAGIC_HEADER)
    salt = blob[offset : offset + SALT_LEN]
    offset += SALT_LEN
    nonce = blob[offset : offset + NONCE_LEN]
    offset += NONCE_LEN
    tag = blob[offset : offset + TAG_LEN]
    offset += TAG_LEN
    ciphertext = blob[offset:]

    key = _derive_key(passphrase, salt)

    lib = _load_libcrypto()
    ctx = lib.EVP_CIPHER_CTX_new()
    if not ctx:
        raise RuntimeError("Failed to allocate OpenSSL EVP_CIPHER_CTX.")
    try:
        cipher = lib.EVP_aes_256_gcm()
        if lib.EVP_DecryptInit_ex(ctx, cipher, None, None, None) != 1:
            raise RuntimeError("EVP_DecryptInit_ex failed.")
        if lib.EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_IVLEN, NONCE_LEN, None) != 1:
            raise RuntimeError("EVP_CIPHER_CTX_ctrl SET_IVLEN failed.")
        if lib.EVP_DecryptInit_ex(ctx, None, None, key, nonce) != 1:
            raise RuntimeError("EVP_DecryptInit_ex key/iv failed.")

        out_buf = (ctypes.c_ubyte * (len(ciphertext) + 16))()
        out_len = ctypes.c_int(0)
        if ciphertext:
            if lib.EVP_DecryptUpdate(ctx, out_buf, ctypes.byref(out_len), ciphertext, len(ciphertext)) != 1:
                raise RuntimeError("EVP_DecryptUpdate failed.")
        plaintext = bytes(out_buf[: out_len.value])

        tag_buf = (ctypes.c_ubyte * TAG_LEN).from_buffer_copy(tag)
        if lib.EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_TAG, TAG_LEN, ctypes.cast(tag_buf, ctypes.c_void_p)) != 1:
            raise RuntimeError("EVP_CIPHER_CTX_ctrl SET_TAG failed.")

        fin_buf = (ctypes.c_ubyte * 16)()
        fin_len = ctypes.c_int(0)
        if lib.EVP_DecryptFinal_ex(ctx, fin_buf, ctypes.byref(fin_len)) != 1:
            raise RuntimeError("Backup authentication/decryption failed (wrong key or tampered bundle).")
        plaintext += bytes(fin_buf[: fin_len.value])
    finally:
        lib.EVP_CIPHER_CTX_free(ctx)

    dst_path.write_bytes(plaintext)
