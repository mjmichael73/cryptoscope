"""Persistence for notification channels, routing, outbox and digests.

Trigger evaluation only appends outbox rows: the same transaction that writes
the trigger also writes the delivery it implies, so a slow provider can never
delay or drop the trigger. A separate worker owns every network call.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.notifications import (
    NotificationConfigError,
    channel_needs_secret,
    public_config,
    validate_channel_config,
)
from app.infra.db import (
    AlertRuleChannelModel,
    AlertRuleModel,
    NotificationChannelModel,
    NotificationDigestModel,
    NotificationOutboxModel,
    NotificationSettingsModel,
)
from app.infra.secrets import SecretBox

SessionFactory = async_sessionmaker[AsyncSession]

STATUS_PENDING = "pending"
STATUS_SENDING = "sending"
STATUS_SENT = "sent"
STATUS_FAILED = "failed"
STATUS_DIGEST_PENDING = "digest_pending"
STATUS_CANCELLED = "cancelled"

MAX_DELIVERY_ATTEMPTS = 3


async def list_channels(factory: SessionFactory, tenant_id: str) -> list[NotificationChannelModel]:
    async with factory() as session:
        result = await session.execute(
            select(NotificationChannelModel)
            .where(NotificationChannelModel.tenant_id == tenant_id)
            .order_by(NotificationChannelModel.name)
        )
        return list(result.scalars().all())


async def get_channel(
    factory: SessionFactory, tenant_id: str, channel_id: str
) -> NotificationChannelModel | None:
    async with factory() as session:
        result = await session.execute(
            select(NotificationChannelModel).where(
                NotificationChannelModel.tenant_id == tenant_id,
                NotificationChannelModel.id == channel_id,
            )
        )
        return result.scalar_one_or_none()


async def create_channel(
    factory: SessionFactory,
    *,
    tenant_id: str,
    name: str,
    kind: str,
    config: dict[str, Any] | None,
    secret: str | None,
    box: SecretBox,
) -> NotificationChannelModel:
    if not name.strip():
        raise NotificationConfigError("channel name must not be empty")
    clean = validate_channel_config(kind, config)
    if channel_needs_secret(kind):
        if not secret:
            raise NotificationConfigError(f"{kind} channels need a secret")
        stored_secret = box.encrypt(secret)
    else:
        stored_secret = None

    channel = NotificationChannelModel(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        name=name.strip(),
        kind=kind,
        config=clean,
        secret=stored_secret,
        enabled=True,
    )
    async with factory() as session:
        session.add(channel)
        try:
            await session.commit()
        except IntegrityError as exc:
            raise NotificationConfigError("a channel with that name already exists") from exc
        await session.refresh(channel)
    return channel


async def update_channel(
    factory: SessionFactory,
    *,
    tenant_id: str,
    channel_id: str,
    box: SecretBox,
    name: str | None = None,
    enabled: bool | None = None,
    config: dict[str, Any] | None = None,
    secret: str | None = None,
    clear_secret: bool = False,
) -> NotificationChannelModel | None:
    async with factory() as session:
        result = await session.execute(
            select(NotificationChannelModel)
            .where(
                NotificationChannelModel.tenant_id == tenant_id,
                NotificationChannelModel.id == channel_id,
            )
            .with_for_update()
        )
        channel = result.scalar_one_or_none()
        if channel is None:
            return None
        if name is not None:
            if not name.strip():
                raise NotificationConfigError("channel name must not be empty")
            channel.name = name.strip()
        if enabled is not None:
            channel.enabled = enabled
        if config is not None:
            channel.config = validate_channel_config(channel.kind, config)
        if secret is not None:
            channel.secret = box.encrypt(secret)
        if clear_secret:
            channel.secret = None
        await session.commit()
        await session.refresh(channel)
    return channel


async def delete_channel(factory: SessionFactory, tenant_id: str, channel_id: str) -> bool:
    async with factory() as session:
        result = await session.execute(
            delete(NotificationChannelModel).where(
                NotificationChannelModel.tenant_id == tenant_id,
                NotificationChannelModel.id == channel_id,
            )
        )
        await session.commit()
        return bool(cast(Any, result).rowcount)


async def channels_for_rule(factory: SessionFactory, tenant_id: str, rule_id: str) -> list[str]:
    async with factory() as session:
        result = await session.execute(
            select(AlertRuleChannelModel.channel_id)
            .join(
                NotificationChannelModel,
                NotificationChannelModel.id == AlertRuleChannelModel.channel_id,
            )
            .where(
                AlertRuleChannelModel.tenant_id == tenant_id,
                AlertRuleChannelModel.rule_id == rule_id,
                NotificationChannelModel.enabled.is_(True),
            )
        )
        return [row[0] for row in result.all()]


async def set_rule_channels(
    factory: SessionFactory, *, tenant_id: str, rule_id: str, channel_ids: list[str]
) -> list[str] | None:
    """Replace a rule's routes. Returns None when the rule is not the tenant's."""
    unique_ids = list(dict.fromkeys(channel_ids))
    async with factory() as session:
        rule = await session.execute(
            select(AlertRuleModel.id).where(
                AlertRuleModel.tenant_id == tenant_id, AlertRuleModel.id == rule_id
            )
        )
        if rule.scalar_one_or_none() is None:
            return None
        if unique_ids:
            owned = await session.execute(
                select(NotificationChannelModel.id).where(
                    NotificationChannelModel.tenant_id == tenant_id,
                    NotificationChannelModel.id.in_(unique_ids),
                )
            )
            owned_ids = {row[0] for row in owned.all()}
            missing = [cid for cid in unique_ids if cid not in owned_ids]
            if missing:
                raise NotificationConfigError(
                    "unknown notification channel: " + ", ".join(missing)
                )
        await session.execute(
            delete(AlertRuleChannelModel).where(
                AlertRuleChannelModel.tenant_id == tenant_id,
                AlertRuleChannelModel.rule_id == rule_id,
            )
        )
        for channel_id in unique_ids:
            session.add(
                AlertRuleChannelModel(
                    rule_id=rule_id, channel_id=channel_id, tenant_id=tenant_id
                )
            )
        await session.commit()
    return unique_ids


def default_settings(tenant_id: str) -> NotificationSettingsModel:
    return NotificationSettingsModel(
        tenant_id=tenant_id,
        quiet_hours_enabled=False,
        quiet_start_minute=22 * 60,
        quiet_end_minute=7 * 60,
        timezone="UTC",
        digest_enabled=False,
        digest_hour=8,
    )


async def get_settings(factory: SessionFactory, tenant_id: str) -> NotificationSettingsModel:
    async with factory() as session:
        result = await session.execute(
            select(NotificationSettingsModel).where(
                NotificationSettingsModel.tenant_id == tenant_id
            )
        )
        stored = result.scalar_one_or_none()
        return stored or default_settings(tenant_id)


async def save_settings(
    factory: SessionFactory,
    *,
    tenant_id: str,
    quiet_hours_enabled: bool,
    quiet_start_minute: int,
    quiet_end_minute: int,
    timezone: str,
    digest_enabled: bool,
    digest_hour: int,
) -> NotificationSettingsModel:
    async with factory() as session:
        result = await session.execute(
            select(NotificationSettingsModel)
            .where(NotificationSettingsModel.tenant_id == tenant_id)
            .with_for_update()
        )
        settings = result.scalar_one_or_none()
        if settings is None:
            settings = default_settings(tenant_id)
            session.add(settings)
        settings.quiet_hours_enabled = quiet_hours_enabled
        settings.quiet_start_minute = quiet_start_minute
        settings.quiet_end_minute = quiet_end_minute
        settings.timezone = timezone
        settings.digest_enabled = digest_enabled
        settings.digest_hour = digest_hour
        await session.commit()
        await session.refresh(settings)
        return settings


def channel_response(channel: NotificationChannelModel) -> dict[str, Any]:
    """Serialize a channel without ever exposing its encrypted secret."""
    return {
        "id": channel.id,
        "tenant_id": channel.tenant_id,
        "name": channel.name,
        "kind": channel.kind,
        "config": public_config(channel.kind, channel.config),
        "enabled": channel.enabled,
        "secret_configured": channel.secret is not None,
        "created_at": channel.created_at,
        "updated_at": channel.updated_at,
    }


async def enqueue_for_trigger(
    session: AsyncSession,
    *,
    tenant_id: str,
    rule_id: str,
    trigger_id: str,
    payload: dict[str, Any],
    now: datetime | None = None,
) -> int:
    """Append one outbox row per routed channel, inside the trigger transaction.

    A rule with no explicit routes keeps the legacy process-wide behavior: one
    row with a NULL channel id, which the worker hands to the environment
    dispatcher.
    """
    now = now or datetime.now(UTC)
    routed = await session.execute(
        select(NotificationChannelModel.id)
        .join(
            AlertRuleChannelModel,
            AlertRuleChannelModel.channel_id == NotificationChannelModel.id,
        )
        .where(
            AlertRuleChannelModel.tenant_id == tenant_id,
            AlertRuleChannelModel.rule_id == rule_id,
            NotificationChannelModel.enabled.is_(True),
        )
    )
    channel_ids: list[str | None] = [row[0] for row in routed.all()] or [None]
    for channel_id in channel_ids:
        session.add(
            NotificationOutboxModel(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                rule_id=rule_id,
                trigger_id=trigger_id,
                channel_id=channel_id,
                status=STATUS_PENDING,
                attempts=0,
                next_attempt_at=now,
                payload=payload,
            )
        )
    return len(channel_ids)


async def claim_next_delivery(
    factory: SessionFactory, *, now: datetime | None = None
) -> NotificationOutboxModel | None:
    now = now or datetime.now(UTC)
    oldest_due = (
        select(NotificationOutboxModel.id)
        .where(
            NotificationOutboxModel.status.in_([STATUS_PENDING, STATUS_SENDING]),
            NotificationOutboxModel.next_attempt_at <= now,
        )
        .order_by(NotificationOutboxModel.next_attempt_at)
        .limit(1)
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    statement = (
        update(NotificationOutboxModel)
        .where(
            NotificationOutboxModel.id == oldest_due,
            NotificationOutboxModel.status.in_([STATUS_PENDING, STATUS_SENDING]),
        )
        .values(status=STATUS_SENDING, next_attempt_at=now + timedelta(minutes=5))
        .returning(NotificationOutboxModel)
    )
    async with factory() as session:
        result = await session.execute(statement)
        row = result.scalar_one_or_none()
        await session.commit()
    return row


async def finish_delivery(
    factory: SessionFactory,
    *,
    outbox_id: str,
    status: str,
    error: str | None = None,
    attempts: int | None = None,
    next_attempt_at: datetime | None = None,
) -> None:
    values: dict[str, Any] = {"status": status, "last_error": error}
    if attempts is not None:
        values["attempts"] = attempts
    if next_attempt_at is not None:
        values["next_attempt_at"] = next_attempt_at
    if status == STATUS_SENT:
        values["sent_at"] = datetime.now(UTC)
    async with factory() as session:
        await session.execute(
            update(NotificationOutboxModel)
            .where(NotificationOutboxModel.id == outbox_id)
            .values(**values)
        )
        await session.commit()


async def record_attempt(
    factory: SessionFactory,
    *,
    outbox_id: str,
    tenant_id: str,
    attempt: int,
    status: str,
    error: str | None = None,
) -> None:
    from app.infra.db import DeliveryAttemptModel

    async with factory() as session:
        session.add(
            DeliveryAttemptModel(
                id=str(uuid.uuid4()),
                outbox_id=outbox_id,
                tenant_id=tenant_id,
                attempt=attempt,
                status=status,
                error=error,
            )
        )
        await session.commit()


async def list_deliveries(
    factory: SessionFactory, *, tenant_id: str, limit: int = 50
) -> list[NotificationOutboxModel]:
    async with factory() as session:
        result = await session.execute(
            select(NotificationOutboxModel)
            .where(NotificationOutboxModel.tenant_id == tenant_id)
            .order_by(NotificationOutboxModel.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def list_attempts(
    factory: SessionFactory, *, tenant_id: str, limit: int = 50
) -> list[Any]:
    from app.infra.db import DeliveryAttemptModel

    async with factory() as session:
        result = await session.execute(
            select(DeliveryAttemptModel)
            .where(DeliveryAttemptModel.tenant_id == tenant_id)
            .order_by(DeliveryAttemptModel.attempted_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def digest_triggers(
    factory: SessionFactory, *, tenant_id: str, trigger_ids: list[str]
) -> list[Any]:
    from app.infra.db import AlertTriggerModel

    if not trigger_ids:
        return []
    async with factory() as session:
        result = await session.execute(
            select(AlertTriggerModel).where(
                AlertTriggerModel.tenant_id == tenant_id,
                AlertTriggerModel.id.in_(trigger_ids),
            )
        )
        return list(result.scalars().all())


async def digest_targets(factory: SessionFactory) -> list[tuple[str, str]]:
    """Tenant/channel pairs that currently hold triggers for a digest."""
    async with factory() as session:
        result = await session.execute(
            select(
                NotificationOutboxModel.tenant_id, NotificationOutboxModel.channel_id
            )
            .where(
                NotificationOutboxModel.status == STATUS_DIGEST_PENDING,
                NotificationOutboxModel.channel_id.is_not(None),
            )
            .distinct()
        )
        return [
            (row[0], row[1]) for row in result.all() if row[1] is not None
        ]


async def hold_for_digest(
    factory: SessionFactory, *, channel_id: str, tenant_id: str
) -> list[NotificationOutboxModel]:
    async with factory() as session:
        result = await session.execute(
            select(NotificationOutboxModel).where(
                NotificationOutboxModel.tenant_id == tenant_id,
                NotificationOutboxModel.channel_id == channel_id,
                NotificationOutboxModel.status == STATUS_DIGEST_PENDING,
            )
        )
        return list(result.scalars().all())


async def record_digest(
    factory: SessionFactory,
    *,
    tenant_id: str,
    channel_id: str,
    digest_date: str,
    trigger_ids: list[str],
    status: str,
    error: str | None = None,
) -> bool:
    """Persist one digest per tenant/channel/date. False when already recorded."""
    async with factory() as session:
        session.add(
            NotificationDigestModel(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                channel_id=channel_id,
                digest_date=digest_date,
                trigger_ids=trigger_ids,
                trigger_count=len(trigger_ids),
                status=status,
                error=error,
                sent_at=datetime.now(UTC) if status == STATUS_SENT else None,
            )
        )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            return False
    return True


async def list_digests(
    factory: SessionFactory, *, tenant_id: str, limit: int = 30
) -> list[NotificationDigestModel]:
    async with factory() as session:
        result = await session.execute(
            select(NotificationDigestModel)
            .where(NotificationDigestModel.tenant_id == tenant_id)
            .order_by(NotificationDigestModel.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())
