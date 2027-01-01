"""Authenticated application-level encryption with key-rotation support."""
from __future__ import annotations

import base64
import json
import os
from functools import lru_cache

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from backend.core.config import Settings, get_settings


def decode_key(value: str) -> bytes:
    raw = base64.urlsafe_b64decode(value)
    if len(raw) != 32:
        raise ValueError("encryption key must be 32 bytes")
    return raw


class CryptoManager:
    def __init__(self, settings: Settings):
        self._keys = [decode_key(settings.data_encryption_key)]
        self._keys += [decode_key(k) for k in settings.previous_data_encryption_keys]

    def encrypt(self, value: str | bytes, *, context: str | None = None) -> bytes:
        data = value.encode("utf-8") if isinstance(value, str) else value
        nonce = os.urandom(12)
        aad = context.encode("utf-8") if context else None
        return nonce + AESGCM(self._keys[0]).encrypt(nonce, data, aad)

    def decrypt_bytes(self, token: bytes | None, *, context: str | None = None) -> bytes:
        if token is None:
            return b""
        if len(token) < 13:
            raise ValueError("invalid ciphertext")
        nonce, body = token[:12], token[12:]
        aad = context.encode("utf-8") if context else None
        last_error: Exception | None = None
        for key in self._keys:
            try:
                return AESGCM(key).decrypt(nonce, body, aad)
            except Exception as exc:  # try previous keys during rotation
                last_error = exc
        raise ValueError("unable to decrypt data with configured keys") from last_error

    def decrypt(self, token: bytes | None, *, context: str | None = None) -> str:
        return self.decrypt_bytes(token, context=context).decode("utf-8")


@lru_cache(maxsize=1)
def get_crypto() -> CryptoManager:
    return CryptoManager(get_settings())


def encrypt_with_passphrase(plaintext: bytes, passphrase: str) -> dict:
    salt = os.urandom(16)
    nonce = os.urandom(12)
    kdf = Scrypt(salt=salt, length=32, n=2**14, r=8, p=1)
    key = kdf.derive(passphrase.encode("utf-8"))
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, b"self-evolving-ai-export-v1")
    return {
        "version": 1,
        "cipher": "AES-256-GCM",
        "kdf": "scrypt",
        "salt": base64.b64encode(salt).decode(),
        "nonce": base64.b64encode(nonce).decode(),
        "ciphertext": base64.b64encode(ciphertext).decode(),
    }


def decrypt_with_passphrase(package: dict, passphrase: str) -> bytes:
    salt = base64.b64decode(package["salt"])
    nonce = base64.b64decode(package["nonce"])
    body = base64.b64decode(package["ciphertext"])
    key = Scrypt(salt=salt, length=32, n=2**14, r=8, p=1).derive(passphrase.encode("utf-8"))
    return AESGCM(key).decrypt(nonce, body, b"self-evolving-ai-export-v1")


def encrypt_export(plaintext: bytes, passphrase: str | None) -> tuple[bytes, str]:
    if passphrase:
        package = encrypt_with_passphrase(plaintext, passphrase)
        mode = "passphrase"
    else:
        package = {
            "version": 1,
            "cipher": "AES-256-GCM",
            "kdf": "app-key",
            "ciphertext": base64.b64encode(get_crypto().encrypt(plaintext, context="export")).decode(),
        }
        mode = "app_key"
    return json.dumps(package, indent=2).encode("utf-8"), mode
