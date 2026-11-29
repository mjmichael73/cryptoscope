"""Tests for the notification outbox worker.

The worker owns every provider call; these tests pin its deferral, digest,
retry and legacy-fallback behavior without touching a database or network.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from app.infra.notification_worker import NotificationWorker
from app.infra.notify import (
    DigestPayload,
    NotificationChannel,
    NotificationDispatcher,
    TriggerPayload,
)

UTC_TIME = datetime(2026, 11, 28, 23, 0, tzinfo=UTC)
TENANT = "11111111-1111-1111-1111-111111111111"
CHANNEL = "33333333-3333-3333-3333-333333333333"


def payload_dict(**overrides: Any) -> dict[str, Any]:
    data = {
        "trigger_id": "trigger-1",
        "tenant_id": TENANT,
        "rule_id": "rule-1",
        "symbol": "BTCUSDT",
        "comparator": "above",
        "threshold": 50000.0,
        "current_value": 51000.0,
        "triggered_at": "2026-11-28T23:00:00+00:00",
        "interval": "1m",
        "window_seconds": None,
    }
    data.update(overrides)
    return data


def outbox_row(**overrides: Any) -> SimpleNamespace:
    defaults = {
        "id": "outbox-1",
        "tenant_id": TENANT,
        "rule_id": "rule-1",
        "trigger_id": "trigger-1",
        "channel_id": CHANNEL,
        "attempts": 0,
        "payload": payload_dict(),
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def channel_model(**overrides: Any) -> SimpleNamespace:
    defaults = {
        "id": CHANNEL,
        "tenant_id": TENANT,
        "name": "ops",
        "kind": "slack",
        "config": {},
        "secret": "encrypted",
        "enabled": True,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def notification_settings(**overrides: Any) -> SimpleNamespace:
    defaults = {
        "tenant_id": TENANT,
        "quiet_hours_enabled": True,
        "quiet_start_minute": 22 * 60,
        "quiet_end_minute": 7 * 60,
        "timezone": "UTC",
        "digest_enabled": False,
        "digest_hour": 8,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


class RecordingChannel(NotificationChannel):
    def __init__(self, ok: bool = True) -> None:
        self.ok = ok
        self.sent: list[TriggerPayload] = []
        self.digests: list[DigestPayload] = []

    def send(self, trigger: TriggerPayload) -> bool:
        self.sent.append(trigger)
        return self.ok

    def send_digest(self, digest: DigestPayload) -> bool:
        self.digests.append(digest)
        return self.ok


def make_worker() -> NotificationWorker:
    return NotificationWorker(
        session_factory=None,  # type: ignore[arg-type]
        settings=SimpleNamespace(notification_poll_interval_seconds=1.0),  # type: ignore[arg-type]
        logger=SimpleNamespace(
            info=lambda *a, **k: None,
            warning=lambda *a, **k: None,
            exception=lambda *a, **k: None,
        ),
        dispatcher=NotificationDispatcher(),
        box=SimpleNamespace(decrypt=lambda value: value),  # type: ignore[arg-type]
    )


@pytest.fixture
def worker(monkeypatch: pytest.MonkeyPatch) -> NotificationWorker:
    module = "app.infra.notification_worker"
    monkeypatch.setattr(module + ".claim_next_delivery", _async(outbox_row()))
    monkeypatch.setattr(module + ".get_channel", _async(channel_model()))
    monkeypatch.setattr(module + ".get_settings", _async(notification_settings()))
    monkeypatch.setattr(module + ".finish_delivery", _async(None))
    monkeypatch.setattr(module + ".record_attempt", _async(None))
    return make_worker()


def _async(value: Any) -> Any:
    async def call(*args: Any, **kwargs: Any) -> Any:
        return value

    return call


async def test_quiet_hours_defer_to_the_window_end(
    worker: NotificationWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []

    async def finish(*args: Any, **kwargs: Any) -> None:
        calls.append(kwargs)

    monkeypatch.setattr("app.infra.notification_worker.finish_delivery", finish)
    monkeypatch.setattr("app.infra.notification_worker.record_attempt", finish)

    assert await worker.deliver_one(now=UTC_TIME) is True

    assert calls[0]["status"] == "pending"
    assert calls[0]["next_attempt_at"] == datetime(2026, 11, 29, 7, 0, tzinfo=UTC)
    assert calls[1]["status"] == "deferred"


async def test_quiet_hours_hold_for_the_digest_when_enabled(
    worker: NotificationWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []

    async def finish(*args: Any, **kwargs: Any) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(
        "app.infra.notification_worker.get_settings",
        _async(notification_settings(digest_enabled=True)),
    )
    monkeypatch.setattr("app.infra.notification_worker.finish_delivery", finish)
    monkeypatch.setattr("app.infra.notification_worker.record_attempt", finish)

    await worker.deliver_one(now=UTC_TIME)

    assert calls[0]["status"] == "digest_pending"
    assert calls[0]["next_attempt_at"] == datetime(2026, 11, 29, 8, 0, tzinfo=UTC)
    assert calls[1]["status"] == "held_for_digest"


async def test_outside_quiet_hours_a_success_is_sent(
    worker: NotificationWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel = RecordingChannel()
    finishes: list[dict[str, Any]] = []
    attempts: list[dict[str, Any]] = []

    monkeypatch.setattr(
        "app.infra.notification_worker.get_settings",
        _async(notification_settings(quiet_hours_enabled=False)),
    )
    monkeypatch.setattr(
        "app.infra.notification_worker.finish_delivery", _async(None)
    )
    monkeypatch.setattr("app.infra.notification_worker.record_attempt", _async(None))
    async def finish(*args: Any, **kwargs: Any) -> None:
        finishes.append(kwargs)

    async def attempt(*args: Any, **kwargs: Any) -> None:
        attempts.append(kwargs)

    monkeypatch.setattr("app.infra.notification_worker.finish_delivery", finish)
    monkeypatch.setattr("app.infra.notification_worker.record_attempt", attempt)
    monkeypatch.setattr(worker, "build_channel", lambda model: channel)

    await worker.deliver_one(now=datetime(2026, 11, 28, 12, 0, tzinfo=UTC))

    assert len(channel.sent) == 1
    assert channel.sent[0].symbol == "BTCUSDT"
    assert finishes[0]["status"] == "sent"
    assert attempts[0]["status"] == "sent"


async def test_failure_retries_then_becomes_terminal(
    worker: NotificationWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    finishes: list[dict[str, Any]] = []

    async def finish(*args: Any, **kwargs: Any) -> None:
        finishes.append(kwargs)

    monkeypatch.setattr(
        "app.infra.notification_worker.claim_next_delivery",
        _async(outbox_row(attempts=2)),
    )
    monkeypatch.setattr(
        "app.infra.notification_worker.get_settings",
        _async(notification_settings(quiet_hours_enabled=False)),
    )
    monkeypatch.setattr("app.infra.notification_worker.finish_delivery", finish)
    monkeypatch.setattr("app.infra.notification_worker.record_attempt", _async(None))
    monkeypatch.setattr(worker, "build_channel", lambda model: RecordingChannel(ok=False))

    await worker.deliver_one(now=datetime(2026, 11, 28, 12, 0, tzinfo=UTC))

    assert finishes[0]["status"] == "failed"
    assert finishes[0]["attempts"] == 3
    assert finishes[0]["next_attempt_at"] is None


async def test_legacy_route_uses_the_environment_dispatcher(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    channel = RecordingChannel()
    dispatcher = NotificationDispatcher([channel])
    worker = NotificationWorker(
        session_factory=None,  # type: ignore[arg-type]
        settings=SimpleNamespace(notification_poll_interval_seconds=1.0),  # type: ignore[arg-type]
        logger=SimpleNamespace(
            info=lambda *a, **k: None,
            warning=lambda *a, **k: None,
            exception=lambda *a, **k: None,
        ),
        dispatcher=dispatcher,
        box=SimpleNamespace(decrypt=lambda value: value),  # type: ignore[arg-type]
    )
    finishes: list[dict[str, Any]] = []

    async def finish(*args: Any, **kwargs: Any) -> None:
        finishes.append(kwargs)

    monkeypatch.setattr(
        "app.infra.notification_worker.claim_next_delivery",
        _async(outbox_row(channel_id=None)),
    )
    monkeypatch.setattr("app.infra.notification_worker.finish_delivery", finish)
    monkeypatch.setattr("app.infra.notification_worker.record_attempt", _async(None))

    await worker.deliver_one(now=UTC_TIME)

    assert len(channel.sent) == 1
    assert finishes[0]["status"] == "sent"


async def test_legacy_route_without_channels_is_cancelled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker = make_worker()
    finishes: list[dict[str, Any]] = []

    async def finish(*args: Any, **kwargs: Any) -> None:
        finishes.append(kwargs)

    monkeypatch.setattr(
        "app.infra.notification_worker.claim_next_delivery",
        _async(outbox_row(channel_id=None)),
    )
    monkeypatch.setattr("app.infra.notification_worker.finish_delivery", finish)
    monkeypatch.setattr("app.infra.notification_worker.record_attempt", _async(None))

    await worker.deliver_one(now=UTC_TIME)

    assert finishes[0]["status"] == "cancelled"
    assert "no environment notification channels" in finishes[0]["error"]


async def test_digest_sends_the_persisted_triggers(
    worker: NotificationWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel = RecordingChannel()
    held = [outbox_row(), outbox_row(id="outbox-2", trigger_id="trigger-2")]
    persisted = [
        SimpleNamespace(
            id="trigger-1",
            tenant_id=TENANT,
            rule_id="rule-1",
            symbol="BTCUSDT",
            comparator="above",
            threshold=50000.0,
            current_value=51000.0,
            triggered_at=UTC_TIME,
            interval="1m",
            window_seconds=None,
        ),
        SimpleNamespace(
            id="trigger-2",
            tenant_id=TENANT,
            rule_id="rule-2",
            symbol="ETHUSDT",
            comparator="below",
            threshold=3000.0,
            current_value=2900.0,
            triggered_at=UTC_TIME,
            interval="1m",
            window_seconds=None,
        ),
    ]
    recorded: dict[str, Any] = {}

    monkeypatch.setattr(
        "app.infra.notification_worker.digest_targets", _async([(TENANT, CHANNEL)])
    )
    monkeypatch.setattr(
        "app.infra.notification_worker.get_settings",
        _async(notification_settings(digest_enabled=True)),
    )
    monkeypatch.setattr(
        "app.infra.notification_worker.hold_for_digest", _async(held)
    )
    monkeypatch.setattr(
        "app.infra.notification_worker.digest_triggers", _async(persisted)
    )
    monkeypatch.setattr(
        "app.infra.notification_worker.get_channel", _async(channel_model())
    )

    async def record(*args: Any, **kwargs: Any) -> bool:
        recorded.update(kwargs)
        return True

    monkeypatch.setattr("app.infra.notification_worker.record_digest", record)
    monkeypatch.setattr("app.infra.notification_worker.finish_delivery", _async(None))
    monkeypatch.setattr("app.infra.notification_worker.record_attempt", _async(None))
    monkeypatch.setattr(worker, "build_channel", lambda model: channel)

    sent = await worker.send_due_digests(
        now=datetime(2026, 11, 29, 8, 0, tzinfo=UTC)
    )

    assert sent == 1
    assert len(channel.digests) == 1
    digest = channel.digests[0]
    assert [trigger.trigger_id for trigger in digest.triggers] == [
        "trigger-1",
        "trigger-2",
    ]
    assert digest.digest_date == "2026-11-29"
    assert recorded["trigger_ids"] == ["trigger-1", "trigger-2"]
    assert recorded["status"] == "sent"


async def test_digest_is_not_sent_outside_the_configured_hour(
    worker: NotificationWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel = RecordingChannel()
    monkeypatch.setattr(
        "app.infra.notification_worker.digest_targets", _async([(TENANT, CHANNEL)])
    )
    monkeypatch.setattr(
        "app.infra.notification_worker.get_settings",
        _async(notification_settings(digest_enabled=True)),
    )
    monkeypatch.setattr(worker, "build_channel", lambda model: channel)

    sent = await worker.send_due_digests(
        now=datetime(2026, 11, 29, 9, 0, tzinfo=UTC)
    )

    assert sent == 0
    assert channel.digests == []
