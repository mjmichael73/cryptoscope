"""Integration tests for backfill job persistence against a real PostgreSQL.

These cover the SQL that SQLite cannot emulate, notably the
``FOR UPDATE SKIP LOCKED`` claim in ``claim_next_job`` and the lease-based
stale-job recovery in ``fail_stale_jobs``. They are skipped unless a
PostgreSQL DSN is available through ``TEST_POSTGRES_DSN`` or ``POSTGRES_DSN``;
``make test-alert`` starts a throwaway Postgres and supplies one.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.infra.backfill_store import (
    STATUS_CANCELLED,
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_RUNNING,
    STATUS_SUCCEEDED,
    cancel_job,
    claim_next_job,
    create_job,
    fail_stale_jobs,
    get_job,
    list_jobs,
    mark_failed,
    mark_succeeded,
    retry_job,
)
from app.infra.db import BackfillJobModel

DSN = os.getenv("TEST_POSTGRES_DSN") or os.getenv("POSTGRES_DSN")

TENANT_A = "11111111-1111-1111-1111-111111111111"
TENANT_B = "22222222-2222-2222-2222-222222222222"


@pytest.fixture
async def session_factory():
    if not DSN:
        pytest.skip("no PostgreSQL DSN (set TEST_POSTGRES_DSN or POSTGRES_DSN)")
    engine = create_async_engine(DSN, pool_pre_ping=True)
    async with engine.begin() as conn:
        await conn.run_sync(BackfillJobModel.__table__.create, checkfirst=True)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await _clear(factory)
    try:
        yield factory
    finally:
        await _clear(factory)
        await engine.dispose()


async def _clear(factory: async_sessionmaker[AsyncSession]) -> None:
    async with factory() as session:
        await session.execute(delete(BackfillJobModel))
        await session.commit()


async def _enqueue(factory, tenant_id: str = TENANT_A, symbol: str = "BTCUSDT") -> str:
    job = await create_job(
        factory,
        tenant_id=tenant_id,
        symbol=symbol,
        interval="5m",
        from_ms=1_000,
        to_ms=2_000,
    )
    return job.id


async def _load(factory, job_id: str, tenant_id: str = TENANT_A):
    return await get_job(factory, tenant_id=tenant_id, job_id=job_id)


def _new_uuid() -> str:
    return str(uuid.uuid4())


# ---------------------------------------------------------------------------
# Create / read
# ---------------------------------------------------------------------------


async def test_create_job_starts_pending(session_factory) -> None:
    job = await create_job(
        session_factory,
        tenant_id=TENANT_A,
        symbol="BTCUSDT",
        interval="5m",
        from_ms=1_000,
        to_ms=2_000,
    )
    assert job.status == STATUS_PENDING
    assert job.imported == 0
    assert job.stored == 0
    assert job.error is None
    assert job.started_at is None
    assert job.finished_at is None
    assert job.created_at is not None

    fetched = await _load(session_factory, job.id)
    assert fetched is not None
    assert fetched.symbol == "BTCUSDT"
    assert fetched.interval == "5m"
    assert fetched.from_ms == 1_000
    assert fetched.to_ms == 2_000


async def test_get_job_is_tenant_scoped(session_factory) -> None:
    job_id = await _enqueue(session_factory)
    assert await _load(session_factory, job_id, tenant_id=TENANT_B) is None


async def test_list_jobs_is_tenant_scoped(session_factory) -> None:
    mine = await _enqueue(session_factory, tenant_id=TENANT_A)
    await _enqueue(session_factory, tenant_id=TENANT_B, symbol="ETHUSDT")

    jobs = await list_jobs(session_factory, tenant_id=TENANT_A, limit=10)
    assert [job.id for job in jobs] == [mine]


async def test_list_jobs_honours_the_limit(session_factory) -> None:
    for _ in range(3):
        await _enqueue(session_factory)
    assert len(await list_jobs(session_factory, tenant_id=TENANT_A, limit=2)) == 2


# ---------------------------------------------------------------------------
# Claiming
# ---------------------------------------------------------------------------


async def test_claim_takes_the_oldest_pending_job(session_factory) -> None:
    first = await _enqueue(session_factory, symbol="AAAUSDT")
    second = await _enqueue(session_factory, symbol="BBBUSDT")

    claimed = await claim_next_job(session_factory)
    assert claimed is not None
    assert claimed.id == first
    assert claimed.status == STATUS_RUNNING
    assert claimed.started_at is not None

    claimed = await claim_next_job(session_factory)
    assert claimed is not None
    assert claimed.id == second

    assert await claim_next_job(session_factory) is None


async def test_claim_returns_none_when_nothing_is_pending(session_factory) -> None:
    assert await claim_next_job(session_factory) is None


async def test_claim_skips_a_row_locked_by_another_worker(session_factory) -> None:
    """The SKIP LOCKED behaviour that makes multi-replica workers safe.

    The oldest job is locked by another connection mid-transaction. A second
    worker must take the next job instead of blocking on the locked row.
    """
    blocked = await _enqueue(session_factory, symbol="AAAUSDT")
    available = await _enqueue(session_factory, symbol="BBBUSDT")

    async with session_factory() as holder:
        await holder.execute(
            select(BackfillJobModel).where(BackfillJobModel.id == blocked).with_for_update()
        )
        claimed = await asyncio.wait_for(claim_next_job(session_factory), timeout=5)
        assert claimed is not None
        assert claimed.id == available
        await holder.rollback()

    # Once the lock is released the held job is claimable.
    claimed = await claim_next_job(session_factory)
    assert claimed is not None
    assert claimed.id == blocked


async def test_concurrent_claims_never_return_the_same_job(session_factory) -> None:
    ids = {await _enqueue(session_factory, symbol=f"S{i}USDT") for i in range(5)}

    claimed = await asyncio.gather(*(claim_next_job(session_factory) for _ in range(5)))
    claimed_ids = [job.id for job in claimed if job is not None]

    assert len(claimed_ids) == 5
    assert set(claimed_ids) == ids
    assert await claim_next_job(session_factory) is None


# ---------------------------------------------------------------------------
# Terminal transitions
# ---------------------------------------------------------------------------


async def test_mark_succeeded_records_counts(session_factory) -> None:
    job_id = await _enqueue(session_factory)
    await claim_next_job(session_factory)

    await mark_succeeded(session_factory, job_id=job_id, imported=10, stored=8)

    job = await _load(session_factory, job_id)
    assert job is not None
    assert job.status == STATUS_SUCCEEDED
    assert job.imported == 10
    assert job.stored == 8
    assert job.error is None
    assert job.finished_at is not None


async def test_mark_succeeded_does_not_overwrite_a_finished_job(session_factory) -> None:
    job_id = await _enqueue(session_factory)
    await claim_next_job(session_factory)
    await mark_succeeded(session_factory, job_id=job_id, imported=10, stored=10)

    # A duplicate worker reporting later must not rewrite the result.
    await mark_succeeded(session_factory, job_id=job_id, imported=99, stored=99)

    job = await _load(session_factory, job_id)
    assert job is not None
    assert job.imported == 10
    assert job.stored == 10


async def test_mark_failed_records_the_error(session_factory) -> None:
    job_id = await _enqueue(session_factory)
    await claim_next_job(session_factory)

    await mark_failed(session_factory, job_id=job_id, error="query-service unavailable")

    job = await _load(session_factory, job_id)
    assert job is not None
    assert job.status == STATUS_FAILED
    assert job.error == "query-service unavailable"
    assert job.finished_at is not None


async def test_mark_failed_truncates_a_long_error(session_factory) -> None:
    job_id = await _enqueue(session_factory)
    await claim_next_job(session_factory)

    await mark_failed(session_factory, job_id=job_id, error="x" * 900)

    job = await _load(session_factory, job_id)
    assert job is not None
    assert job.error is not None
    assert len(job.error) == 500


async def test_mark_failed_does_not_overwrite_a_finished_job(session_factory) -> None:
    job_id = await _enqueue(session_factory)
    await claim_next_job(session_factory)
    await mark_succeeded(session_factory, job_id=job_id, imported=1, stored=1)

    await mark_failed(session_factory, job_id=job_id, error="late failure")

    job = await _load(session_factory, job_id)
    assert job is not None
    assert job.status == STATUS_SUCCEEDED
    assert job.error is None


# ---------------------------------------------------------------------------
# Cancellation
# ---------------------------------------------------------------------------


async def test_cancel_queued_job(session_factory) -> None:
    job_id = await _enqueue(session_factory)

    cancelled = await cancel_job(session_factory, tenant_id=TENANT_A, job_id=job_id)

    assert cancelled is not None
    assert cancelled.status == STATUS_CANCELLED
    assert cancelled.error == "cancelled by administrator"
    assert cancelled.finished_at is not None


async def test_cancel_running_job(session_factory) -> None:
    job_id = await _enqueue(session_factory)
    await claim_next_job(session_factory)

    cancelled = await cancel_job(session_factory, tenant_id=TENANT_A, job_id=job_id)

    assert cancelled is not None
    assert cancelled.status == STATUS_CANCELLED


async def test_cancelled_job_is_not_claimed_again(session_factory) -> None:
    job_id = await _enqueue(session_factory)
    await cancel_job(session_factory, tenant_id=TENANT_A, job_id=job_id)

    assert await claim_next_job(session_factory) is None


async def test_cancel_leaves_a_finished_job_alone(session_factory) -> None:
    job_id = await _enqueue(session_factory)
    await claim_next_job(session_factory)
    await mark_succeeded(session_factory, job_id=job_id, imported=1, stored=1)

    assert await cancel_job(session_factory, tenant_id=TENANT_A, job_id=job_id) is None

    job = await _load(session_factory, job_id)
    assert job is not None
    assert job.status == STATUS_SUCCEEDED


async def test_cancel_is_tenant_scoped(session_factory) -> None:
    job_id = await _enqueue(session_factory, tenant_id=TENANT_B)

    assert await cancel_job(session_factory, tenant_id=TENANT_A, job_id=job_id) is None

    job = await _load(session_factory, job_id, tenant_id=TENANT_B)
    assert job is not None
    assert job.status == STATUS_PENDING


async def test_cancel_wins_over_a_late_success(session_factory) -> None:
    """A worker that finishes after an admin cancelled must not flip the status."""
    job_id = await _enqueue(session_factory)
    claimed = await claim_next_job(session_factory)
    assert claimed is not None
    await cancel_job(session_factory, tenant_id=TENANT_A, job_id=job_id)

    await mark_succeeded(session_factory, job_id=job_id, imported=5, stored=5)

    job = await _load(session_factory, job_id)
    assert job is not None
    assert job.status == STATUS_CANCELLED
    assert job.imported == 0


async def test_cancel_wins_over_a_late_failure(session_factory) -> None:
    job_id = await _enqueue(session_factory)
    await claim_next_job(session_factory)
    await cancel_job(session_factory, tenant_id=TENANT_A, job_id=job_id)

    await mark_failed(session_factory, job_id=job_id, error="late failure")

    job = await _load(session_factory, job_id)
    assert job is not None
    assert job.status == STATUS_CANCELLED
    assert job.error == "cancelled by administrator"


# ---------------------------------------------------------------------------
# Retry
# ---------------------------------------------------------------------------


async def test_retry_requeues_a_failed_job_in_place(session_factory) -> None:
    job_id = await _enqueue(session_factory)
    created = await _load(session_factory, job_id)
    assert created is not None
    await claim_next_job(session_factory)
    await mark_failed(session_factory, job_id=job_id, error="boom")

    retried = await retry_job(session_factory, tenant_id=TENANT_A, job_id=job_id)

    assert retried is not None
    assert retried.id == job_id
    assert retried.status == STATUS_PENDING
    assert retried.imported == 0
    assert retried.stored == 0
    assert retried.error is None
    assert retried.started_at is None
    assert retried.finished_at is None
    assert retried.created_at == created.created_at

    # The retried job is claimable again.
    assert await claim_next_job(session_factory) is not None


async def test_retry_rejects_a_job_that_never_failed(session_factory) -> None:
    job_id = await _enqueue(session_factory)
    assert await retry_job(session_factory, tenant_id=TENANT_A, job_id=job_id) is None


async def test_retry_rejects_a_cancelled_job(session_factory) -> None:
    job_id = await _enqueue(session_factory)
    await cancel_job(session_factory, tenant_id=TENANT_A, job_id=job_id)
    assert await retry_job(session_factory, tenant_id=TENANT_A, job_id=job_id) is None


async def test_retry_is_tenant_scoped(session_factory) -> None:
    job_id = await _enqueue(session_factory, tenant_id=TENANT_B)
    await claim_next_job(session_factory)
    await mark_failed(session_factory, job_id=job_id, error="boom")

    assert await retry_job(session_factory, tenant_id=TENANT_A, job_id=job_id) is None

    job = await _load(session_factory, job_id, tenant_id=TENANT_B)
    assert job is not None
    assert job.status == STATUS_FAILED


async def test_concurrent_retries_queue_the_job_once(session_factory) -> None:
    job_id = await _enqueue(session_factory)
    await claim_next_job(session_factory)
    await mark_failed(session_factory, job_id=job_id, error="boom")

    results = await asyncio.gather(
        *(retry_job(session_factory, tenant_id=TENANT_A, job_id=job_id) for _ in range(3))
    )

    assert sum(1 for result in results if result is not None) == 1


async def test_retry_unknown_job_returns_none(session_factory) -> None:
    assert await retry_job(session_factory, tenant_id=TENANT_A, job_id=_new_uuid()) is None


# ---------------------------------------------------------------------------
# Stale lease recovery
# ---------------------------------------------------------------------------


async def _backdate_start(session_factory, job_id: str, *, seconds: int) -> None:
    async with session_factory() as session:
        await session.execute(
            update(BackfillJobModel)
            .where(BackfillJobModel.id == job_id)
            .values(started_at=datetime.now(UTC) - timedelta(seconds=seconds))
        )
        await session.commit()


async def test_fail_stale_jobs_fails_an_abandoned_running_job(session_factory) -> None:
    job_id = await _enqueue(session_factory)
    await claim_next_job(session_factory)
    await _backdate_start(session_factory, job_id, seconds=3_600)

    failed = await fail_stale_jobs(session_factory, stale_after_seconds=900)

    assert failed == 1
    job = await _load(session_factory, job_id)
    assert job is not None
    assert job.status == STATUS_FAILED
    assert job.error == "backfill worker stopped before the job finished"
    assert job.finished_at is not None


async def test_fail_stale_jobs_leaves_a_live_lease_alone(session_factory) -> None:
    job_id = await _enqueue(session_factory)
    await claim_next_job(session_factory)

    assert await fail_stale_jobs(session_factory, stale_after_seconds=900) == 0

    job = await _load(session_factory, job_id)
    assert job is not None
    assert job.status == STATUS_RUNNING


async def test_fail_stale_jobs_leaves_pending_and_finished_jobs_alone(
    session_factory,
) -> None:
    running = await _enqueue(session_factory, symbol="AAAUSDT")
    finished = await _enqueue(session_factory, symbol="BBBUSDT")
    await claim_next_job(session_factory)  # claims AAAUSDT
    await claim_next_job(session_factory)  # claims BBBUSDT
    await mark_succeeded(session_factory, job_id=finished, imported=1, stored=1)
    await _backdate_start(session_factory, running, seconds=3_600)
    await _backdate_start(session_factory, finished, seconds=3_600)

    assert await fail_stale_jobs(session_factory, stale_after_seconds=900) == 1

    stale = await _load(session_factory, running)
    assert stale is not None
    assert stale.status == STATUS_FAILED
    succeeded = await _load(session_factory, finished)
    assert succeeded is not None
    assert succeeded.status == STATUS_SUCCEEDED


async def test_a_stale_job_can_be_retried_after_recovery(session_factory) -> None:
    job_id = await _enqueue(session_factory)
    await claim_next_job(session_factory)
    await _backdate_start(session_factory, job_id, seconds=3_600)
    await fail_stale_jobs(session_factory, stale_after_seconds=900)

    retried = await retry_job(session_factory, tenant_id=TENANT_A, job_id=job_id)
    assert retried is not None
    assert retried.status == STATUS_PENDING

    reclaimed = await claim_next_job(session_factory)
    assert reclaimed is not None
    assert reclaimed.id == job_id
    assert reclaimed.status == STATUS_RUNNING


async def test_fail_stale_jobs_returns_zero_when_nothing_is_running(
    session_factory,
) -> None:
    await _enqueue(session_factory)
    assert await fail_stale_jobs(session_factory, stale_after_seconds=0) == 0
