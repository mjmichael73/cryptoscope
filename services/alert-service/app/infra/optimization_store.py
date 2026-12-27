"""Persist walk-forward optimization runs.

Mirrors ``backtest_store``: the API queues a run, a SKIP-LOCKED worker claims
it with a lease, and every transition is conditional on the state it expects so
a cancellation is never overwritten by a late completion. Tenant scoping is
part of every read and write.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infra.db import OptimizationRunModel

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
    grid: dict[str, Any],
    train_fraction: float,
    from_ms: int,
    to_ms: int,
    expression: dict[str, Any] | None = None,
    symbol_b: str | None = None,
) -> OptimizationRunModel:
    run = OptimizationRunModel(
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
        grid=grid,
        train_fraction=train_fraction,
        from_ms=from_ms,
        to_ms=to_ms,
        status=STATUS_PENDING,
        combinations=0,
        completed=0,
    )
    async with session_factory() as session:
        session.add(run)
        await session.commit()
        await session.refresh(run)
    return run


async def create_strategy_run(
    session_factory: SessionFactory,
    *,
    tenant_id: str,
    strategy_id: str,
    symbol: str,
    interval: str,
    snapshot: dict[str, Any],
    grid: dict[str, Any],
    train_fraction: float,
    from_ms: int,
    to_ms: int,
) -> OptimizationRunModel:
    """Queue a walk-forward sweep of one saved strategy.

    The strategy's trees and sizing are snapshotted at queue time, so a later
    strategy edit cannot change what a stored ranking means. The rule-specific
    columns stay at neutral values; strategy runs are read through their own
    endpoints and the worker branches on ``kind``.
    """
    run = OptimizationRunModel(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        rule_id=None,
        kind="strategy",
        strategy_id=strategy_id,
        strategy_snapshot=snapshot,
        symbol=symbol,
        symbol_b=None,
        interval=interval,
        comparator="strategy",
        threshold=0.0,
        window_seconds=None,
        cooldown_seconds=0,
        expression=None,
        grid=grid,
        train_fraction=train_fraction,
        from_ms=from_ms,
        to_ms=to_ms,
        status=STATUS_PENDING,
        combinations=0,
        completed=0,
    )
    async with session_factory() as session:
        session.add(run)
        await session.commit()
        await session.refresh(run)
    return run


async def get_run(
    session_factory: SessionFactory, *, tenant_id: str, run_id: str
) -> OptimizationRunModel | None:
    async with session_factory() as session:
        result = await session.execute(
            select(OptimizationRunModel).where(
                OptimizationRunModel.id == run_id,
                OptimizationRunModel.tenant_id == tenant_id,
            )
        )
        return result.scalar_one_or_none()


async def list_runs(
    session_factory: SessionFactory,
    *,
    tenant_id: str,
    rule_id: str | None,
    limit: int,
) -> list[OptimizationRunModel]:
    query = select(OptimizationRunModel).where(
        OptimizationRunModel.tenant_id == tenant_id,
        OptimizationRunModel.kind == "rule",
    )
    if rule_id:
        query = query.where(OptimizationRunModel.rule_id == rule_id)
    async with session_factory() as session:
        result = await session.execute(
            query.order_by(OptimizationRunModel.created_at.desc()).limit(limit)
        )
        return list(result.scalars().all())


async def delete_run(
    session_factory: SessionFactory, *, tenant_id: str, run_id: str, kind: str | None = None
) -> bool:
    async with session_factory() as session:
        query = select(OptimizationRunModel).where(
            OptimizationRunModel.id == run_id,
            OptimizationRunModel.tenant_id == tenant_id,
        )
        if kind is not None:
            query = query.where(OptimizationRunModel.kind == kind)
        result = await session.execute(query)
        run = result.scalar_one_or_none()
        if run is None:
            return False
        await session.delete(run)
        await session.commit()
        return True


async def list_strategy_runs(
    session_factory: SessionFactory,
    *,
    tenant_id: str,
    strategy_id: str | None,
    limit: int,
) -> list[OptimizationRunModel]:
    query = select(OptimizationRunModel).where(
        OptimizationRunModel.tenant_id == tenant_id,
        OptimizationRunModel.kind == "strategy",
    )
    if strategy_id:
        query = query.where(OptimizationRunModel.strategy_id == strategy_id)
    async with session_factory() as session:
        result = await session.execute(
            query.order_by(OptimizationRunModel.created_at.desc()).limit(limit)
        )
        return list(result.scalars().all())


async def get_strategy_run(
    session_factory: SessionFactory, *, tenant_id: str, run_id: str
) -> OptimizationRunModel | None:
    async with session_factory() as session:
        result = await session.execute(
            select(OptimizationRunModel).where(
                OptimizationRunModel.id == run_id,
                OptimizationRunModel.tenant_id == tenant_id,
                OptimizationRunModel.kind == "strategy",
            )
        )
        return result.scalar_one_or_none()


async def claim_next_run(
    session_factory: SessionFactory,
) -> OptimizationRunModel | None:
    """Claim the oldest pending run and mark it running, atomically."""
    oldest_pending = (
        select(OptimizationRunModel.id)
        .where(OptimizationRunModel.status == STATUS_PENDING)
        .order_by(OptimizationRunModel.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    statement = (
        update(OptimizationRunModel)
        .where(
            OptimizationRunModel.id == oldest_pending,
            OptimizationRunModel.status == STATUS_PENDING,
        )
        .values(status=STATUS_RUNNING, started_at=func.now())
        .returning(OptimizationRunModel)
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
    combinations: int,
    completed: int,
    best: dict[str, Any] | None,
    result: dict[str, Any],
) -> None:
    # Guard on running so a stale-lease failure is not overwritten by a late
    # completion from a worker that lost its lease.
    async with session_factory() as session:
        await session.execute(
            update(OptimizationRunModel)
            .where(
                OptimizationRunModel.id == run_id,
                OptimizationRunModel.status == STATUS_RUNNING,
            )
            .values(
                status=STATUS_SUCCEEDED,
                combinations=combinations,
                completed=completed,
                best=best,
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
            update(OptimizationRunModel)
            .where(
                OptimizationRunModel.id == run_id,
                OptimizationRunModel.status == STATUS_RUNNING,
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
) -> OptimizationRunModel | None:
    """Cancel a queued or running run owned by tenant.

    The worker records its result only while the row is still ``running``, so
    a sweep that finishes after the cancellation cannot turn it into a success.
    A terminal run is left untouched so the caller can report a conflict.
    """
    async with session_factory() as session:
        result = await session.execute(
            update(OptimizationRunModel)
            .where(
                OptimizationRunModel.id == run_id,
                OptimizationRunModel.tenant_id == tenant_id,
                OptimizationRunModel.status.in_(ACTIVE_STATUSES),
            )
            .values(
                status=STATUS_CANCELLED,
                error="cancelled by tenant",
                finished_at=func.now(),
            )
            .returning(OptimizationRunModel)
        )
        run = result.scalars().first()
        await session.commit()
        return run


async def retry_run(
    session_factory: SessionFactory, *, tenant_id: str, run_id: str
) -> OptimizationRunModel | None:
    """Re-queue a failed run in place, clearing its previous result.

    The run keeps its id, snapshotted parameters, grid, and split, so a retry
    reproduces exactly what the original run was asked to do. The conditional
    update makes concurrent retries idempotent.
    """
    async with session_factory() as session:
        result = await session.execute(
            update(OptimizationRunModel)
            .where(
                OptimizationRunModel.id == run_id,
                OptimizationRunModel.tenant_id == tenant_id,
                OptimizationRunModel.status == STATUS_FAILED,
            )
            .values(
                status=STATUS_PENDING,
                completed=0,
                best=None,
                result=None,
                error=None,
                started_at=None,
                finished_at=None,
            )
            .returning(OptimizationRunModel)
        )
        run = result.scalars().first()
        await session.commit()
        return run


async def fail_stale_runs(
    session_factory: SessionFactory, *, stale_after_seconds: int
) -> int:
    """Fail runs whose worker disappeared while they were running.

    ``started_at`` is the lease. A sweep is bounded by the grid cap and the
    candle range, so a run older than the lease cannot still be executing.
    """
    cutoff = datetime.now(UTC) - timedelta(seconds=stale_after_seconds)
    async with session_factory() as session:
        result = await session.execute(
            update(OptimizationRunModel)
            .where(
                OptimizationRunModel.status == STATUS_RUNNING,
                OptimizationRunModel.started_at < cutoff,
            )
            .values(
                status=STATUS_FAILED,
                error="optimization worker stopped before the run finished",
                finished_at=datetime.now(UTC),
            )
        )
        await session.commit()
        return int(getattr(result, "rowcount", 0) or 0)
