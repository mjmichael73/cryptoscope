"""Encryption for tenant notification secrets.

Channel credentials (Slack webhook URLs, Telegram bot tokens, generic webhook
URLs) are tenant data, so they live encrypted in PostgreSQL instead of process
environment variables. The key is supplied through ``NOTIFICATION_SECRET_KEY``
as 32 urlsafe-base64 bytes. Without a key, storing a channel secret is rejected
rather than falling back to plaintext.

The token format uses only the standard library and standard primitives:

    v1 || nonce(16) || ciphertext || HMAC-SHA256(mac_key, v1 || nonce || ciphertext)

The keystream is HMAC-SHA256(enc_key, nonce || counter), and the two keys are
derived from the configured key with distinct HMAC labels. A fresh random nonce
is used for every encryption, and decryption is constant-time on the tag.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
import secrets

NONCE_BYTES = 16
TAG_BYTES = 32
VERSION = b"v1"


class SecretBoxError(ValueError):
    """The notification secret key is missing or cannot decrypt a value."""


class SecretBox:
    def __init__(self, key: str) -> None:
        self._enc_key: bytes | None = None
        self._mac_key: bytes | None = None
        if not key:
            return
        try:
            raw = base64.urlsafe_b64decode(key.encode())
        except (binascii.Error, ValueError) as exc:
            raise SecretBoxError(
                "NOTIFICATION_SECRET_KEY must be 32 urlsafe-base64 bytes"
            ) from exc
        if len(raw) != 32:
            raise SecretBoxError(
                "NOTIFICATION_SECRET_KEY must be 32 urlsafe-base64 bytes"
            )
        self._enc_key = hmac.new(raw, b"cryptoscope:notification:enc", hashlib.sha256).digest()
        self._mac_key = hmac.new(raw, b"cryptoscope:notification:mac", hashlib.sha256).digest()

    @property
    def enabled(self) -> bool:
        return self._enc_key is not None

    def encrypt(self, value: str) -> str:
        if self._enc_key is None or self._mac_key is None:
            raise SecretBoxError(
                "NOTIFICATION_SECRET_KEY is not configured; tenant channel "
                "secrets cannot be stored"
            )
        nonce = os.urandom(NONCE_BYTES)
        plaintext = value.encode()
        ciphertext = self._crypt(plaintext, nonce)
        tag = hmac.new(self._mac_key, VERSION + nonce + ciphertext, hashlib.sha256).digest()
        return base64.urlsafe_b64encode(VERSION + nonce + ciphertext + tag).decode()

    def decrypt(self, token: str) -> str:
        if self._enc_key is None or self._mac_key is None:
            raise SecretBoxError("NOTIFICATION_SECRET_KEY is not configured")
        try:
            raw = base64.urlsafe_b64decode(token.encode())
        except (binascii.Error, ValueError) as exc:
            raise SecretBoxError("stored channel secret is malformed") from exc
        if len(raw) < len(VERSION) + NONCE_BYTES + TAG_BYTES or not raw.startswith(VERSION):
            raise SecretBoxError("stored channel secret is malformed")
        nonce = raw[len(VERSION) : len(VERSION) + NONCE_BYTES]
        ciphertext = raw[len(VERSION) + NONCE_BYTES : -TAG_BYTES]
        tag = raw[-TAG_BYTES:]
        expected = hmac.new(self._mac_key, VERSION + nonce + ciphertext, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, expected):
            raise SecretBoxError(
                "stored channel secret cannot be decrypted with the configured key"
            )
        return self._crypt(ciphertext, nonce).decode()

    def _crypt(self, data: bytes, nonce: bytes) -> bytes:
        assert self._enc_key is not None
        output = bytearray(len(data))
        for block in range((len(data) + 31) // 32):
            stream = hmac.new(
                self._enc_key, nonce + block.to_bytes(8, "big"), hashlib.sha256
            ).digest()
            start = block * 32
            for offset, byte in enumerate(data[start : start + 32]):
                output[start + offset] = byte ^ stream[offset]
        return bytes(output)


def new_key() -> str:
    """Generate a key for tests and operators (``make notification-key``)."""
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
