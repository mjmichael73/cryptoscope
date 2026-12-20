"""Integration tests for optimization run persistence against a real PostgreSQL.

These cover the SQL that SQLite cannot emulate: the ``FOR UPDATE SKIP LOCKED``
claim and the conditional transitions behind cancellation and retry. They are
skipped unless a PostgreSQL DSN is available through ``TEST_POSTGRES_DSN`` or
``POSTGRES_DSN``; ``make test-alert`` starts a throwaway Postgres and supplies
one.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.infra.db import OptimizationRunModel
from app.infra.optimization_store import (
    STATUS_CANCELLED,
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_RUNNING,
    STATUS_SUCCEEDED,
    cancel_run,
    claim_next_run,
    create_run,
    get_run,
    list_runs,
    mark_failed,
    mark_succeeded,
    retry_run,
)

DSN = os.getenv("TEST_POSTGRES_DSN") or os.getenv("POSTGRES_DSN")

TENANT_A = "11111111-1111-1111-1111-111111111111"
TENANT_B = "22222222-2222-2222-2222-222222222222"
RULE_ID = "55555555-5555-5555-5555-555555555555"


@pytest.fixture
async def session_factory():
    if not DSN:
        pytest.skip("no PostgreSQL DSN (set TEST_POSTGRES_DSN or POSTGRES_DSN)")
    engine = create_async_engine(DSN, pool_pre_ping=True)
    async with engine.begin() as conn:
        await conn.run_sync(OptimizationRunModel.__table__.create, checkfirst=True)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await _clear(factory)
    try:
        yield factory
    finally:
        await _clear(factory)
        await engine.dispose()


async def _clear(factory: async_sessionmaker[AsyncSession]) -> None:
    async with factory() as session:
        await session.execute(delete(OptimizationRunModel))
        await session.commit()


async def _enqueue(factory, tenant_id: str = TENANT_A, symbol: str = "BTCUSDT") -> str:
    run = await create_run(
        factory,
        tenant_id=tenant_id,
        rule_id=RULE_ID,
        symbol=symbol,
        interval="5m",
        comparator="above",
        threshold=100.0,
        window_seconds=None,
        cooldown_seconds=300,
        grid={"thresholds": [100.0, 110.0], "windows": []},
        train_fraction=0.7,
        from_ms=1_000,
        to_ms=2_000,
    )
    return run.id


async def _load(factory, run_id: str, tenant_id: str = TENANT_A):
    return await get_run(factory, tenant_id=tenant_id, run_id=run_id)


async def test_claim_takes_the_oldest_pending_run(session_factory) -> None:
    first = await _enqueue(session_factory, symbol="AAAUSDT")
    second = await _enqueue(session_factory, symbol="BBBUSDT")

    claimed = await claim_next_run(session_factory)
    assert claimed is not None
    assert claimed.id == first
    assert claimed.status == STATUS_RUNNING
    assert claimed.started_at is not None

    claimed = await claim_next_run(session_factory)
    assert claimed is not None
    assert claimed.id == second
    assert await claim_next_run(session_factory) is None


async def test_cancel_a_running_run_keeps_the_cancellation(session_factory) -> None:
    run_id = await _enqueue(session_factory)
    await claim_next_run(session_factory)

    cancelled = await cancel_run(session_factory, tenant_id=TENANT_A, run_id=run_id)
    assert cancelled is not None
    assert cancelled.status == STATUS_CANCELLED

    await mark_succeeded(
        session_factory,
        run_id=run_id,
        combinations=2,
        completed=2,
        best={"threshold": 110.0},
        result={"rows": []},
    )
    await mark_failed(session_factory, run_id=run_id, error="late failure")

    run = await _load(session_factory, run_id)
    assert run is not None
    assert run.status == STATUS_CANCELLED
    assert run.best is None
    assert run.result is None
    assert run.error == "cancelled by tenant"


async def test_cancel_is_tenant_scoped(session_factory) -> None:
    run_id = await _enqueue(session_factory, tenant_id=TENANT_B)

    assert await cancel_run(session_factory, tenant_id=TENANT_A, run_id=run_id) is None

    run = await _load(session_factory, run_id, tenant_id=TENANT_B)
    assert run is not None
    assert run.status == STATUS_PENDING


async def test_retry_requeues_a_failed_run_in_place(session_factory) -> None:
    run_id = await _enqueue(session_factory)
    created = await _load(session_factory, run_id)
    assert created is not None
    await claim_next_run(session_factory)
    await mark_failed(session_factory, run_id=run_id, error="query-service unavailable")

    retried = await retry_run(session_factory, tenant_id=TENANT_A, run_id=run_id)

    assert retried is not None
    assert retried.id == run_id
    assert retried.status == STATUS_PENDING
    assert retried.completed == 0
    assert retried.best is None
    assert retried.result is None
    assert retried.error is None
    assert retried.started_at is None
    assert retried.finished_at is None
    assert retried.created_at == created.created_at
    # The snapshotted parameters, grid, and split survive the retry.
    assert retried.grid == {"thresholds": [100.0, 110.0], "windows": []}
    assert retried.train_fraction == pytest.approx(0.7)
    assert retried.from_ms == 1_000
    assert (await claim_next_run(session_factory)) is not None


async def test_retry_rejects_a_succeeded_run(session_factory) -> None:
    run_id = await _enqueue(session_factory)
    await claim_next_run(session_factory)
    await mark_succeeded(
        session_factory, run_id=run_id, combinations=1, completed=1, best=None, result={}
    )

    assert await retry_run(session_factory, tenant_id=TENANT_A, run_id=run_id) is None

    run = await _load(session_factory, run_id)
    assert run is not None
    assert run.status == STATUS_SUCCEEDED


async def test_retry_is_tenant_scoped(session_factory) -> None:
    run_id = await _enqueue(session_factory, tenant_id=TENANT_B)
    await claim_next_run(session_factory)
    await mark_failed(session_factory, run_id=run_id, error="boom")

    assert await retry_run(session_factory, tenant_id=TENANT_A, run_id=run_id) is None


async def test_get_and_list_are_tenant_scoped(session_factory) -> None:
    first = await _enqueue(session_factory)
    await _enqueue(session_factory, symbol="ETHUSDT")
    await _enqueue(session_factory, tenant_id=TENANT_B)

    assert await _load(session_factory, first) is not None
    assert await _load(session_factory, first, tenant_id=TENANT_B) is None

    mine = await list_runs(session_factory, tenant_id=TENANT_A, rule_id=None, limit=10)
    assert len(mine) == 2
    limited = await list_runs(session_factory, tenant_id=TENANT_A, rule_id=RULE_ID, limit=1)
    assert len(limited) == 1
