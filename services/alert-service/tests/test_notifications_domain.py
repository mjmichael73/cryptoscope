"""Tests for quiet hours, digest timing, channel config and secret storage."""

from __future__ import annotations

import pytest

from app.domain.notifications import (
    DigestSchedule,
    NotificationConfigError,
    QuietHours,
    validate_channel_config,
)
from app.infra.secrets import SecretBox, SecretBoxError, new_key


def utc(hour: int, minute: int = 0) -> object:
    from datetime import UTC, datetime

    return datetime(2026, 11, 28, hour, minute, tzinfo=UTC)


def test_quiet_hours_do_not_apply_when_disabled() -> None:
    window = QuietHours(enabled=False, start_minute=22 * 60, end_minute=7 * 60)

    assert window.contains(utc(23)) is False


def test_overnight_window_contains_both_sides_of_midnight() -> None:
    window = QuietHours(enabled=True, start_minute=22 * 60, end_minute=7 * 60)

    assert window.contains(utc(23)) is True
    assert window.contains(utc(2)) is True
    assert window.contains(utc(7)) is False
    assert window.contains(utc(12)) is False


def test_daytime_window_and_next_end() -> None:
    window = QuietHours(enabled=True, start_minute=9 * 60, end_minute=17 * 60)

    assert window.contains(utc(12)) is True
    assert window.next_end(utc(12)) == utc(17)


def test_overnight_next_end_is_tomorrow() -> None:
    window = QuietHours(enabled=True, start_minute=22 * 60, end_minute=7 * 60)

    assert window.next_end(utc(23)) == utc(7).replace(day=29)  # type: ignore[attr-defined]


def test_quiet_hours_use_the_tenant_timezone() -> None:
    # 23:00 UTC is 08:00 in Tokyo, outside a 22:00-07:00 UTC window.
    window = QuietHours(
        enabled=True, start_minute=22 * 60, end_minute=7 * 60, timezone="Asia/Tokyo"
    )

    assert window.contains(utc(23)) is False


def test_invalid_timezone_is_rejected() -> None:
    with pytest.raises(NotificationConfigError, match="timezone"):
        QuietHours(timezone="Mars/Olympus")


def test_digest_next_run_rolls_to_tomorrow_after_the_hour() -> None:
    schedule = DigestSchedule(enabled=True, hour=8)

    assert schedule.next_run(utc(7)) == utc(8)
    assert schedule.next_run(utc(9)) == utc(8).replace(day=29)  # type: ignore[attr-defined]


def test_digest_hour_is_bounded() -> None:
    with pytest.raises(NotificationConfigError, match="digest_hour"):
        DigestSchedule(hour=24)


def test_email_channel_requires_recipients() -> None:
    with pytest.raises(NotificationConfigError, match="'to' list"):
        validate_channel_config("email", {})


def test_email_channel_keeps_only_recipients() -> None:
    clean = validate_channel_config(
        "email", {"to": ["ops@example.com"], "smtp_password": "leak"}
    )

    assert clean == {"to": ["ops@example.com"]}


def test_telegram_channel_requires_chat_id() -> None:
    with pytest.raises(NotificationConfigError, match="chat_id"):
        validate_channel_config("telegram", {})


def test_unknown_channel_kind_is_rejected() -> None:
    with pytest.raises(NotificationConfigError, match="kind"):
        validate_channel_config("carrier-pigeon", {})


def test_secret_box_round_trips_without_exposing_plaintext() -> None:
    box = SecretBox(new_key())

    token = box.encrypt("https://hooks.slack.example/T000/secret")

    assert "secret" not in token
    assert box.decrypt(token) == "https://hooks.slack.example/T000/secret"


def test_secret_box_rejects_tampering() -> None:
    box = SecretBox(new_key())
    token = box.encrypt("x" * 20)
    tampered = token[:-4] + ("A" if token[-4] != "A" else "B") + token[-3:]

    with pytest.raises(SecretBoxError):
        box.decrypt(tampered)


def test_secret_box_requires_a_key_to_encrypt() -> None:
    box = SecretBox("")

    assert box.enabled is False
    with pytest.raises(SecretBoxError, match="NOTIFICATION_SECRET_KEY"):
        box.encrypt("secret")


def test_secret_box_rejects_a_wrong_key() -> None:
    token = SecretBox(new_key()).encrypt("secret")

    with pytest.raises(SecretBoxError, match="cannot be decrypted"):
        SecretBox(new_key()).decrypt(token)


def test_secret_box_rejects_a_malformed_key() -> None:
    with pytest.raises(SecretBoxError, match="32 urlsafe-base64"):
        SecretBox("too-short")


def test_discord_channel_has_no_public_config() -> None:
    from app.domain.notifications import channel_needs_secret

    assert validate_channel_config("discord", {"webhook": "https://discord.example/x"}) == {}
    assert channel_needs_secret("discord") is True
