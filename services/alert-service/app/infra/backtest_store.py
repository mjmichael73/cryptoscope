"""Persistence for alert-rule backtest runs.

A run snapshots the rule's parameters when it is created: editing or deleting
the rule later must not change what a stored result means. Runs are claimed with
``FOR UPDATE SKIP LOCKED`` so several alert-service replicas can run workers
without processing the same run twice.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infra.db import BacktestRunModel

STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_SUCCEEDED = "succeeded"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"

ACTIVE_STATUSES = (STATUS_PENDING, STATUS_RUNNING)

SessionFactory = async_sessionmaker[AsyncSession]


async def create_run(
    session_factory: SessionFactory,
    *,
    tenant_id: str,
    rule_id: str,
    symbol: str,
    interval: str,
    comparator: str,
    threshold: float,
    window_seconds: int | None,
    cooldown_seconds: int,
    from_ms: int,
    to_ms: int,
    expression: dict[str, Any] | None = None,
    symbol_b: str | None = None,
) -> BacktestRunModel:
    run = BacktestRunModel(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        rule_id=rule_id,
        symbol=symbol,
        symbol_b=symbol_b,
        interval=interval,
        comparator=comparator,
        threshold=threshold,
        window_seconds=window_seconds,
        cooldown_seconds=cooldown_seconds,
        expression=expression,
        from_ms=from_ms,
        to_ms=to_ms,
        status=STATUS_PENDING,
        bars=0,
        trigger_count=0,
    )
    async with session_factory() as session:
        session.add(run)
        await session.commit()
        await session.refresh(run)
    return run


async def get_run(
    session_factory: SessionFactory, *, tenant_id: str, run_id: str
) -> BacktestRunModel | None:
    async with session_factory() as session:
        result = await session.execute(
            select(BacktestRunModel).where(
                BacktestRunModel.id == run_id,
                BacktestRunModel.tenant_id == tenant_id,
            )
        )
        return result.scalar_one_or_none()


async def list_runs(
    session_factory: SessionFactory,
    *,
    tenant_id: str,
    rule_id: str | None,
    limit: int,
) -> list[BacktestRunModel]:
    query = select(BacktestRunModel).where(BacktestRunModel.tenant_id == tenant_id)
    if rule_id:
        query = query.where(BacktestRunModel.rule_id == rule_id)
    async with session_factory() as session:
        result = await session.execute(
            query.order_by(BacktestRunModel.created_at.desc()).limit(limit)
        )
        return list(result.scalars().all())


async def delete_run(
    session_factory: SessionFactory, *, tenant_id: str, run_id: str
) -> bool:
    async with session_factory() as session:
        result = await session.execute(
            select(BacktestRunModel).where(
                BacktestRunModel.id == run_id,
                BacktestRunModel.tenant_id == tenant_id,
            )
        )
        run = result.scalar_one_or_none()
        if run is None:
            return False
        await session.delete(run)
        await session.commit()
        return True


async def claim_next_run(
    session_factory: SessionFactory,
) -> BacktestRunModel | None:
    """Claim the oldest pending run and mark it running, atomically."""
    oldest_pending = (
        select(BacktestRunModel.id)
        .where(BacktestRunModel.status == STATUS_PENDING)
        .order_by(BacktestRunModel.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    statement = (
        update(BacktestRunModel)
        .where(
            BacktestRunModel.id == oldest_pending,
            BacktestRunModel.status == STATUS_PENDING,
        )
        .values(status=STATUS_RUNNING, started_at=func.now())
        .returning(BacktestRunModel)
    )
    async with session_factory() as session:
        result = await session.execute(statement)
        run = result.scalars().first()
        await session.commit()
        return run


async def mark_succeeded(
    session_factory: SessionFactory,
    *,
    run_id: str,
    bars: int,
    trigger_count: int,
    result: dict[str, Any],
) -> None:
    # Guard on running so a stale-lease failure is not overwritten by a late
    # completion from a worker that lost its lease.
    async with session_factory() as session:
        await session.execute(
            update(BacktestRunModel)
            .where(
                BacktestRunModel.id == run_id,
                BacktestRunModel.status == STATUS_RUNNING,
            )
            .values(
                status=STATUS_SUCCEEDED,
                bars=bars,
                trigger_count=trigger_count,
                result=result,
                error=None,
                finished_at=func.now(),
            )
        )
        await session.commit()


async def mark_failed(
    session_factory: SessionFactory, *, run_id: str, error: str
) -> None:
    async with session_factory() as session:
        await session.execute(
            update(BacktestRunModel)
            .where(
                BacktestRunModel.id == run_id,
                BacktestRunModel.status == STATUS_RUNNING,
            )
            .values(
                status=STATUS_FAILED,
                error=error[:500],
                finished_at=func.now(),
            )
        )
        await session.commit()


async def cancel_run(
    session_factory: SessionFactory, *, tenant_id: str, run_id: str
) -> BacktestRunModel | None:
    """Cancel a queued or running run owned by tenant.

    A pending run is never claimed. A running run is marked immediately: the
    worker records its result only while the row is still ``running``, so a
    replay that finishes after the cancellation cannot turn it into a success.
    A run that already reached a terminal state is left untouched, so the
    caller can report a conflict instead of rewriting history.
    """
    async with session_factory() as session:
        result = await session.execute(
            update(BacktestRunModel)
            .where(
                BacktestRunModel.id == run_id,
                BacktestRunModel.tenant_id == tenant_id,
                BacktestRunModel.status.in_(ACTIVE_STATUSES),
            )
            .values(
                status=STATUS_CANCELLED,
                error="cancelled by tenant",
                finished_at=func.now(),
            )
            .returning(BacktestRunModel)
        )
        run = result.scalars().first()
        await session.commit()
        return run


async def retry_run(
    session_factory: SessionFactory, *, tenant_id: str, run_id: str
) -> BacktestRunModel | None:
    """Re-queue a failed run in place, clearing its previous result.

    The run keeps its id, snapshotted rule parameters, window, and creation
    time, so a retry replays exactly what the original run was asked to replay.
    The conditional update makes retries idempotent under concurrency: the
    first caller moves the row to ``pending`` and any second caller sees no
    row, so a failure cannot be queued twice.
    """
    async with session_factory() as session:
        result = await session.execute(
            update(BacktestRunModel)
            .where(
                BacktestRunModel.id == run_id,
                BacktestRunModel.tenant_id == tenant_id,
                BacktestRunModel.status == STATUS_FAILED,
            )
            .values(
                status=STATUS_PENDING,
                bars=0,
                trigger_count=0,
                result=None,
                error=None,
                started_at=None,
                finished_at=None,
            )
            .returning(BacktestRunModel)
        )
        run = result.scalars().first()
        await session.commit()
        return run


async def fail_stale_runs(
    session_factory: SessionFactory, *, stale_after_seconds: int
) -> int:
    """Fail runs whose worker disappeared while they were running.

    ``started_at`` is the lease. A fetch is bounded by the candle range and the
    HTTP timeout, so a run older than the lease cannot still be executing.
    """
    cutoff = datetime.now(UTC) - timedelta(seconds=stale_after_seconds)
    async with session_factory() as session:
        result = await session.execute(
            update(BacktestRunModel)
            .where(
                BacktestRunModel.status == STATUS_RUNNING,
                BacktestRunModel.started_at < cutoff,
            )
            .values(
                status=STATUS_FAILED,
                error="backtest worker stopped before the run finished",
                finished_at=datetime.now(UTC),
            )
        )
        await session.commit()
        return int(getattr(result, "rowcount", 0) or 0)
