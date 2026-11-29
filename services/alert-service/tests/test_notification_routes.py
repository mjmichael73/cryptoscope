"""HTTP-level tests for HP-7 notification routes.

Routes are called directly so each test can swap the store's persistence with
an in-memory fake while exercising the real validation and serialization.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException

from app.api import routes
from app.api.schemas import (
    NotificationChannelIn,
    NotificationChannelUpdate,
    NotificationSettingsIn,
    RuleChannelsIn,
)
from app.infra.secrets import new_key

TENANT = SimpleNamespace(id="11111111-1111-1111-1111-111111111111")
NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
KEY = new_key()


def request() -> SimpleNamespace:
    return SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                settings=SimpleNamespace(notification_secret_key=KEY)
            )
        )
    )


def channel(**overrides: Any) -> SimpleNamespace:
    defaults = {
        "id": "channel-1",
        "tenant_id": TENANT.id,
        "name": "ops",
        "kind": "email",
        "config": {"to": ["ops@example.com"]},
        "secret": None,
        "enabled": True,
        "created_at": NOW,
        "updated_at": NOW,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


@pytest.mark.asyncio
async def test_create_channel_returns_masked_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    async def create(factory: Any, **kwargs: Any) -> SimpleNamespace:
        captured.update(kwargs)
        return channel(secret="v1:abc")

    monkeypatch.setattr(routes.notification_store, "create_channel", create)

    out = await routes.create_notification_channel(
        NotificationChannelIn(
            name="ops",
            kind="email",
            config={"to": ["ops@example.com"]},
            secret="smtp-password",
        ),
        request(),
        TENANT,
        object(),
    )

    assert captured["secret"] == "smtp-password"
    assert out.secret_configured is True
    assert out.config == {"to": ["ops@example.com"]}


@pytest.mark.asyncio
async def test_create_channel_maps_config_errors_to_422(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def create(factory: Any, **kwargs: Any) -> SimpleNamespace:
        raise routes.NotificationConfigError("telegram channels need 'chat_id'")

    monkeypatch.setattr(routes.notification_store, "create_channel", create)

    with pytest.raises(HTTPException) as exc:
        await routes.create_notification_channel(
            NotificationChannelIn(name="tg", kind="telegram"),
            request(),
            TENANT,
            object(),
        )

    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_update_unknown_channel_is_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def update(factory: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(routes.notification_store, "update_channel", update)

    with pytest.raises(HTTPException) as exc:
        await routes.update_notification_channel(
            "missing",
            NotificationChannelUpdate(name="renamed"),
            request(),
            TENANT,
            object(),
        )

    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_delete_unknown_channel_is_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def delete(factory: Any, tenant_id: str, channel_id: str) -> bool:
        return False

    monkeypatch.setattr(routes.notification_store, "delete_channel", delete)

    with pytest.raises(HTTPException) as exc:
        await routes.delete_notification_channel("missing", TENANT, object())

    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_settings_round_trip(monkeypatch: pytest.MonkeyPatch) -> None:
    async def save(factory: Any, **kwargs: Any) -> SimpleNamespace:
        data = dict(kwargs)
        data.setdefault("tenant_id", TENANT.id)
        return SimpleNamespace(**data)

    monkeypatch.setattr(routes.notification_store, "save_settings", save)

    out = await routes.put_notification_settings(
        NotificationSettingsIn(
            quiet_hours_enabled=True,
            quiet_start_minute=22 * 60,
            quiet_end_minute=7 * 60,
            digest_enabled=True,
            digest_hour=8,
        ),
        TENANT,
        object(),
    )

    assert out.tenant_id == TENANT.id
    assert out.quiet_hours_enabled is True
    assert out.digest_hour == 8


@pytest.mark.asyncio
async def test_settings_reject_an_invalid_timezone() -> None:
    with pytest.raises(HTTPException) as exc:
        await routes.put_notification_settings(
            NotificationSettingsIn(timezone="Nowhere/Special"), TENANT, object()
        )

    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_rule_routing_returns_the_saved_channels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def set_channels(factory: Any, **kwargs: Any) -> list[str]:
        assert kwargs["rule_id"] == "rule-1"
        return list(kwargs["channel_ids"])

    monkeypatch.setattr(routes.notification_store, "set_rule_channels", set_channels)

    out = await routes.put_rule_channels(
        "rule-1", RuleChannelsIn(channel_ids=["a", "b"]), TENANT, object()
    )

    assert out.rule_id == "rule-1"
    assert out.channel_ids == ["a", "b"]


@pytest.mark.asyncio
async def test_rule_routing_for_unknown_rule_is_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def set_channels(factory: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(routes.notification_store, "set_rule_channels", set_channels)

    with pytest.raises(HTTPException) as exc:
        await routes.put_rule_channels(
            "missing", RuleChannelsIn(channel_ids=[]), TENANT, object()
        )

    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_deliveries_are_serialized(monkeypatch: pytest.MonkeyPatch) -> None:
    async def deliveries(factory: Any, *, tenant_id: str, limit: int) -> list[Any]:
        return [
            SimpleNamespace(
                id="outbox-1",
                rule_id="rule-1",
                trigger_id="trigger-1",
                channel_id="channel-1",
                status="sent",
                attempts=1,
                last_error=None,
                created_at=NOW,
                sent_at=NOW,
            )
        ]

    monkeypatch.setattr(
        routes.notification_store, "list_deliveries", deliveries
    )

    rows = await routes.list_notification_deliveries(TENANT, object(), limit=10)

    assert rows[0].status == "sent"
    assert rows[0].channel_id == "channel-1"
