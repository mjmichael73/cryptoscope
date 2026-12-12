"""SecretBox: key validation and malformed stored tokens."""

from __future__ import annotations

import base64

import pytest

from app.infra.secrets import SecretBox, SecretBoxError, new_key


def test_a_short_key_is_rejected() -> None:
    key = base64.urlsafe_b64encode(b"short").decode()

    with pytest.raises(SecretBoxError, match="32 urlsafe-base64"):
        SecretBox(key)


def test_a_disabled_box_rejects_decrypt() -> None:
    box = SecretBox("")

    assert box.enabled is False
    with pytest.raises(SecretBoxError, match="not configured"):
        box.decrypt("token")


def test_a_malformed_token_is_rejected() -> None:
    with pytest.raises(SecretBoxError, match="malformed"):
        SecretBox(new_key()).decrypt("not-base64!!")


def test_a_truncated_token_is_rejected() -> None:
    token = base64.urlsafe_b64encode(b"v1short").decode()

    with pytest.raises(SecretBoxError, match="malformed"):
        SecretBox(new_key()).decrypt(token)


def test_a_token_with_the_wrong_version_is_rejected() -> None:
    token = base64.urlsafe_b64encode(b"v2" + b"x" * 64).decode()

    with pytest.raises(SecretBoxError, match="malformed"):
        SecretBox(new_key()).decrypt(token)
