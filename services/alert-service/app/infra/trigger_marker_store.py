"""Tenant-scoped trigger reads backing chart markers."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.trigger_markers import TriggerMarkerInput
from app.infra.db import AlertTriggerModel


def _to_datetime(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


async def load_trigger_markers(
    session: AsyncSession,
    tenant_id: str,
    symbol: str,
    from_ms: int,
    to_ms: int,
    limit: int,
) -> list[TriggerMarkerInput]:
    """Read the tenant's most recent triggers for one symbol in a bounded window."""
    query = (
        select(AlertTriggerModel)
        .where(
            AlertTriggerModel.tenant_id == tenant_id,
            AlertTriggerModel.symbol == symbol.strip().upper(),
            AlertTriggerModel.triggered_at >= _to_datetime(from_ms),
            AlertTriggerModel.triggered_at <= _to_datetime(to_ms),
        )
        .order_by(AlertTriggerModel.triggered_at.desc())
        .limit(limit)
    )
    rows = (await session.execute(query)).scalars().all()
    return [
        TriggerMarkerInput(
            rule_id=str(trigger.rule_id),
            symbol=str(trigger.symbol),
            comparator=str(trigger.comparator),
            threshold=float(trigger.threshold),
            current_value=float(trigger.current_value),
            triggered_at_ms=int(trigger.triggered_at.timestamp() * 1000),
            interval=str(trigger.interval),
        )
        for trigger in rows
    ]
