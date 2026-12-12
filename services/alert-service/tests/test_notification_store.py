"""Integration tests for notification persistence against a real PostgreSQL.

The store is plain async functions over a session factory, so these tests run
the real SQL: routing joins, the skip-locked outbox claim, and the digest
uniqueness. They are skipped unless a PostgreSQL DSN is available through
``TEST_POSTGRES_DSN`` or ``POSTGRES_DSN``; ``make test-alert`` supplies one.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.domain.notifications import NotificationConfigError
from app.infra import notification_store as store
from app.infra.db import (
    AlertRuleModel,
    AlertTriggerModel,
    Base,
    NotificationOutboxModel,
)
from app.infra.secrets import SecretBox, new_key

DSN = os.getenv("TEST_POSTGRES_DSN") or os.getenv("POSTGRES_DSN")

TENANT = "11111111-1111-1111-1111-111111111111"
OTHER = "22222222-2222-2222-2222-222222222222"
RULE = "55555555-5555-5555-5555-555555555555"
OTHER_RULE = "66666666-6666-6666-6666-666666666666"
TRIGGER = "77777777-7777-7777-7777-777777777777"
TRIGGER_B = "88888888-8888-8888-8888-888888888888"


@pytest.fixture
async def session_factory():
    if not DSN:
        pytest.skip("no PostgreSQL DSN (set TEST_POSTGRES_DSN or POSTGRES_DSN)")
    engine = create_async_engine(DSN, pool_pre_ping=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all, checkfirst=True)
        # The migrations declare these two constraints; the models omit them.
        for name, statement in (
            (
                "uq_notification_channels_tenant_name",
                (
                    "ALTER TABLE notification_channels ADD CONSTRAINT "
                    "uq_notification_channels_tenant_name UNIQUE (tenant_id, name)"
                ),
            ),
            (
                "uq_notification_digests_scope",
                (
                    "ALTER TABLE notification_digests ADD CONSTRAINT "
                    "uq_notification_digests_scope "
                    "UNIQUE (tenant_id, channel_id, digest_date)"
                ),
            ),
        ):
            exists = await conn.scalar(
                text("SELECT 1 FROM pg_constraint WHERE conname = :name"),
                {"name": name},
            )
            if not exists:
                await conn.execute(text(statement))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await _clear(factory)
    try:
        yield factory
    finally:
        await _clear(factory)
        await engine.dispose()


async def _clear(factory) -> None:
    async with factory() as session:
        for table in reversed(Base.metadata.sorted_tables):
            await session.execute(delete(table))
        await session.commit()


def _box() -> SecretBox:
    return SecretBox(new_key())


async def _channel(
    factory,
    box: SecretBox,
    name: str,
    *,
    kind: str = "slack",
    tenant: str = TENANT,
    config: dict | None = None,
    secret: str = "secret",
):
    return await store.create_channel(
        factory,
        tenant_id=tenant,
        name=name,
        kind=kind,
        config=config,
        secret=secret,
        box=box,
    )


async def _seed_rule(factory, rule_id: str = RULE, tenant_id: str = TENANT) -> None:
    async with factory() as session:
        session.add(
            AlertRuleModel(
                id=rule_id,
                tenant_id=tenant_id,
                symbol="BTCUSDT",
                comparator="above",
                threshold=1.0,
                interval="1m",
                cooldown_seconds=300,
                status="active",
            )
        )
        await session.commit()


async def _enqueue(factory, *, now: datetime | None = None, trigger: str = TRIGGER) -> int:
    async with factory() as session:
        count = await store.enqueue_for_trigger(
            session,
            tenant_id=TENANT,
            rule_id=RULE,
            trigger_id=trigger,
            payload={"symbol": "BTCUSDT"},
            now=now,
        )
        await session.commit()
    return count


# --- channels -----------------------------------------------------------------


async def test_create_channel_stores_an_encrypted_secret(session_factory) -> None:
    box = _box()

    channel = await _channel(session_factory, box, "  Slack ops  ", secret="https://hooks/x")

    assert channel.name == "Slack ops"
    assert channel.secret != "https://hooks/x"
    assert box.decrypt(channel.secret) == "https://hooks/x"


async def test_create_channel_rejects_blank_names(session_factory) -> None:
    with pytest.raises(NotificationConfigError, match="name"):
        await _channel(session_factory, _box(), "  ")


async def test_create_channel_requires_a_secret_when_the_kind_needs_one(
    session_factory,
) -> None:
    with pytest.raises(NotificationConfigError, match="need a secret"):
        await store.create_channel(
            session_factory,
            tenant_id=TENANT,
            name="tg",
            kind="telegram",
            config={"chat_id": "1"},
            secret=None,
            box=_box(),
        )


async def test_create_channel_rejects_a_duplicate_name(session_factory) -> None:
    box = _box()
    await _channel(session_factory, box, "dup")

    with pytest.raises(NotificationConfigError, match="already exists"):
        await _channel(session_factory, box, "dup")


async def test_list_and_get_channels_are_tenant_scoped(session_factory) -> None:
    box = _box()
    mine = await _channel(session_factory, box, "b")
    await _channel(session_factory, box, "a", kind="webhook")
    theirs = await _channel(session_factory, box, "c", tenant=OTHER)

    listed = await store.list_channels(session_factory, TENANT)

    assert [channel.name for channel in listed] == ["a", "b"]
    assert (await store.get_channel(session_factory, TENANT, mine.id)).name == "b"
    assert await store.get_channel(session_factory, TENANT, theirs.id) is None


async def test_update_channel_changes_fields_and_secret(session_factory) -> None:
    box = _box()
    channel = await _channel(session_factory, box, "old", kind="webhook", secret="s1")

    updated = await store.update_channel(
        session_factory,
        tenant_id=TENANT,
        channel_id=channel.id,
        box=box,
        name=" new ",
        enabled=False,
        secret="s2",
    )

    assert updated.name == "new"
    assert updated.enabled is False
    assert box.decrypt(updated.secret) == "s2"

    cleared = await store.update_channel(
        session_factory, tenant_id=TENANT, channel_id=channel.id, box=box, clear_secret=True
    )
    assert cleared.secret is None


async def test_update_channel_rejects_blank_names_and_other_tenants(
    session_factory,
) -> None:
    box = _box()
    channel = await _channel(session_factory, box, "x")

    with pytest.raises(NotificationConfigError, match="name"):
        await store.update_channel(
            session_factory, tenant_id=TENANT, channel_id=channel.id, box=box, name=" "
        )

    assert (
        await store.update_channel(
            session_factory, tenant_id=OTHER, channel_id=channel.id, box=box
        )
        is None
    )


async def test_delete_channel_reports_whether_a_row_was_removed(
    session_factory,
) -> None:
    channel = await _channel(session_factory, _box(), "gone")

    assert await store.delete_channel(session_factory, TENANT, channel.id) is True
    assert await store.delete_channel(session_factory, TENANT, channel.id) is False


# --- routing and settings -----------------------------------------------------


async def test_set_rule_channels_replaces_routes_and_dedupes(session_factory) -> None:
    await _seed_rule(session_factory)
    box = _box()
    a = await _channel(session_factory, box, "a")
    b = await _channel(session_factory, box, "b")

    assert await store.set_rule_channels(
        session_factory, tenant_id=TENANT, rule_id=RULE, channel_ids=[a.id, b.id, a.id]
    ) == [a.id, b.id]
    assert await store.set_rule_channels(
        session_factory, tenant_id=TENANT, rule_id=RULE, channel_ids=[b.id]
    ) == [b.id]
    assert await store.channels_for_rule(session_factory, TENANT, RULE) == [b.id]


async def test_channels_for_rule_skips_disabled_channels(session_factory) -> None:
    await _seed_rule(session_factory)
    box = _box()
    channel = await _channel(session_factory, box, "a")
    await store.set_rule_channels(
        session_factory, tenant_id=TENANT, rule_id=RULE, channel_ids=[channel.id]
    )
    await store.update_channel(
        session_factory, tenant_id=TENANT, channel_id=channel.id, box=box, enabled=False
    )

    assert await store.channels_for_rule(session_factory, TENANT, RULE) == []


async def test_set_rule_channels_returns_none_for_another_tenants_rule(
    session_factory,
) -> None:
    await _seed_rule(session_factory, rule_id=OTHER_RULE, tenant_id=OTHER)

    assert (
        await store.set_rule_channels(
            session_factory, tenant_id=TENANT, rule_id=OTHER_RULE, channel_ids=[]
        )
        is None
    )


async def test_set_rule_channels_rejects_unknown_channels(session_factory) -> None:
    await _seed_rule(session_factory)
    missing = str(uuid.uuid4())

    with pytest.raises(NotificationConfigError, match=missing):
        await store.set_rule_channels(
            session_factory, tenant_id=TENANT, rule_id=RULE, channel_ids=[missing]
        )


async def test_get_settings_returns_defaults_until_saved(session_factory) -> None:
    settings = await store.get_settings(session_factory, TENANT)

    assert settings.tenant_id == TENANT
    assert settings.quiet_hours_enabled is False
    assert settings.digest_hour == 8


async def test_save_settings_creates_then_updates(session_factory) -> None:
    saved = await store.save_settings(
        session_factory,
        tenant_id=TENANT,
        quiet_hours_enabled=True,
        quiet_start_minute=60,
        quiet_end_minute=120,
        timezone="Europe/Berlin",
        digest_enabled=True,
        digest_hour=9,
    )

    assert saved.quiet_start_minute == 60

    again = await store.save_settings(
        session_factory,
        tenant_id=TENANT,
        quiet_hours_enabled=False,
        quiet_start_minute=90,
        quiet_end_minute=180,
        timezone="UTC",
        digest_enabled=False,
        digest_hour=10,
    )

    assert again.tenant_id == TENANT
    assert (await store.get_settings(session_factory, TENANT)).digest_hour == 10


# --- outbox, claims and digests ------------------------------------------------


async def test_enqueue_for_trigger_writes_one_row_per_routed_channel(
    session_factory,
) -> None:
    await _seed_rule(session_factory)
    box = _box()
    a = await _channel(session_factory, box, "a")
    b = await _channel(session_factory, box, "b")
    await store.set_rule_channels(
        session_factory, tenant_id=TENANT, rule_id=RULE, channel_ids=[a.id, b.id]
    )

    assert await _enqueue(session_factory) == 2

    rows = await store.list_deliveries(session_factory, tenant_id=TENANT)
    assert len(rows) == 2
    assert {row.channel_id for row in rows} == {a.id, b.id}
    assert all(row.status == store.STATUS_PENDING for row in rows)


async def test_enqueue_for_trigger_falls_back_to_one_legacy_row(
    session_factory,
) -> None:
    assert await _enqueue(session_factory) == 1

    rows = await store.list_deliveries(session_factory, tenant_id=TENANT)

    assert [row.channel_id for row in rows] == [None]


async def test_claim_next_delivery_claims_the_oldest_due_row(session_factory) -> None:
    now = datetime.now(UTC)
    await _enqueue(session_factory, now=now - timedelta(minutes=10), trigger=TRIGGER)
    await _enqueue(session_factory, now=now, trigger=TRIGGER_B)

    first = await store.claim_next_delivery(session_factory, now=now)
    second = await store.claim_next_delivery(session_factory, now=now)

    assert first is not None and second is not None
    assert first.id != second.id
    assert first.trigger_id == TRIGGER
    assert first.status == store.STATUS_SENDING
    assert first.next_attempt_at > now


async def test_claim_next_delivery_skips_a_row_locked_by_another_worker(
    session_factory,
) -> None:
    now = datetime.now(UTC)
    await _enqueue(session_factory, now=now - timedelta(minutes=10))

    async with session_factory() as holder:
        await holder.execute(
            select(NotificationOutboxModel).with_for_update()
        )
        # The only due row is locked, so a concurrent worker must take nothing.
        assert await store.claim_next_delivery(session_factory, now=now) is None
        await holder.rollback()

    claimed = await store.claim_next_delivery(session_factory, now=now)
    assert claimed is not None


async def test_a_claimed_delivery_is_reclaimable_after_its_lease(
    session_factory,
) -> None:
    now = datetime.now(UTC)
    await _enqueue(session_factory, now=now)

    first = await store.claim_next_delivery(session_factory, now=now)
    early = await store.claim_next_delivery(
        session_factory, now=now + timedelta(minutes=1)
    )
    again = await store.claim_next_delivery(
        session_factory, now=now + timedelta(minutes=6)
    )

    assert first is not None
    assert early is None  # the 5-minute lease still holds it
    assert again is not None
    assert again.id == first.id


async def test_claim_next_delivery_ignores_future_rows(session_factory) -> None:
    await _enqueue(session_factory, now=datetime.now(UTC) + timedelta(hours=1))

    assert await store.claim_next_delivery(session_factory) is None


async def test_finish_delivery_records_sent_at_and_attempts(session_factory) -> None:
    await _enqueue(session_factory)
    claimed = await store.claim_next_delivery(session_factory)

    await store.finish_delivery(
        session_factory, outbox_id=claimed.id, status=store.STATUS_SENT, attempts=1
    )

    [row] = await store.list_deliveries(session_factory, tenant_id=TENANT)
    assert row.status == store.STATUS_SENT
    assert row.attempts == 1
    assert row.sent_at is not None


async def test_record_attempt_and_list_attempts_are_tenant_scoped(
    session_factory,
) -> None:
    await _enqueue(session_factory)
    [delivery] = await store.list_deliveries(session_factory, tenant_id=TENANT)

    await store.record_attempt(
        session_factory,
        outbox_id=delivery.id,
        tenant_id=TENANT,
        attempt=1,
        status="failed",
        error="boom",
    )
    await store.record_attempt(
        session_factory,
        outbox_id=delivery.id,
        tenant_id=OTHER,
        attempt=1,
        status="failed",
        error="other",
    )

    attempts = await store.list_attempts(session_factory, tenant_id=TENANT)
    assert [attempt.error for attempt in attempts] == ["boom"]


async def test_digest_flow(session_factory) -> None:
    await _seed_rule(session_factory)
    channel = await _channel(
        session_factory, _box(), "tg", kind="telegram", config={"chat_id": "1"}
    )
    await _enqueue(session_factory)
    [delivery] = await store.list_deliveries(session_factory, tenant_id=TENANT)
    async with session_factory() as session:
        await session.execute(
            update(NotificationOutboxModel)
            .where(NotificationOutboxModel.id == delivery.id)
            .values(status=store.STATUS_DIGEST_PENDING, channel_id=channel.id)
        )
        await session.commit()

    assert await store.digest_targets(session_factory) == [(TENANT, channel.id)]
    held = await store.hold_for_digest(
        session_factory, channel_id=channel.id, tenant_id=TENANT
    )
    assert [row.id for row in held] == [delivery.id]

    async with session_factory() as session:
        session.add(
            AlertTriggerModel(
                id=TRIGGER,
                tenant_id=TENANT,
                rule_id=RULE,
                symbol="BTCUSDT",
                comparator="above",
                threshold=1.0,
                current_value=2.0,
                interval="1m",
            )
        )
        await session.commit()

    triggers = await store.digest_triggers(
        session_factory, tenant_id=TENANT, trigger_ids=[TRIGGER]
    )
    assert [trigger.id for trigger in triggers] == [TRIGGER]
    assert await store.digest_triggers(session_factory, tenant_id=TENANT, trigger_ids=[]) == []

    saved = await store.record_digest(
        session_factory,
        tenant_id=TENANT,
        channel_id=channel.id,
        digest_date="2026-06-01",
        trigger_ids=[TRIGGER],
        status=store.STATUS_SENT,
    )
    duplicate = await store.record_digest(
        session_factory,
        tenant_id=TENANT,
        channel_id=channel.id,
        digest_date="2026-06-01",
        trigger_ids=[TRIGGER],
        status=store.STATUS_SENT,
    )
    assert saved is True
    assert duplicate is False
    [digest] = await store.list_digests(session_factory, tenant_id=TENANT)
    assert digest.trigger_count == 1
    assert digest.sent_at is not None
