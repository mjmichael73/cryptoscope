"""Persistence for asynchronous price-history backfill jobs.

Jobs are claimed with ``FOR UPDATE SKIP LOCKED`` so several alert-service
replicas can run workers without processing the same job twice.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infra.db import BackfillJobModel

STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_SUCCEEDED = "succeeded"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"

ACTIVE_STATUSES = (STATUS_PENDING, STATUS_RUNNING)

SessionFactory = async_sessionmaker[AsyncSession]


async def create_job(
    session_factory: SessionFactory,
    *,
    tenant_id: str,
    symbol: str,
    interval: str,
    from_ms: int,
    to_ms: int,
) -> BackfillJobModel:
    job = BackfillJobModel(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        symbol=symbol,
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        status=STATUS_PENDING,
        imported=0,
        stored=0,
    )
    async with session_factory() as session:
        session.add(job)
        await session.commit()
        await session.refresh(job)
    return job


async def get_job(
    session_factory: SessionFactory, *, tenant_id: str, job_id: str
) -> BackfillJobModel | None:
    async with session_factory() as session:
        result = await session.execute(
            select(BackfillJobModel).where(
                BackfillJobModel.id == job_id,
                BackfillJobModel.tenant_id == tenant_id,
            )
        )
        return result.scalar_one_or_none()


async def list_jobs(
    session_factory: SessionFactory, *, tenant_id: str, limit: int
) -> list[BackfillJobModel]:
    async with session_factory() as session:
        result = await session.execute(
            select(BackfillJobModel)
            .where(BackfillJobModel.tenant_id == tenant_id)
            .order_by(BackfillJobModel.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def claim_next_job(session_factory: SessionFactory) -> BackfillJobModel | None:
    """Claim the oldest pending job and mark it running, atomically."""
    oldest_pending = (
        select(BackfillJobModel.id)
        .where(BackfillJobModel.status == STATUS_PENDING)
        .order_by(BackfillJobModel.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    statement = (
        update(BackfillJobModel)
        .where(
            BackfillJobModel.id == oldest_pending,
            BackfillJobModel.status == STATUS_PENDING,
        )
        .values(status=STATUS_RUNNING, started_at=func.now())
        .returning(BackfillJobModel)
    )
    async with session_factory() as session:
        result = await session.execute(statement)
        job = result.scalars().first()
        await session.commit()
        return job


async def mark_succeeded(
    session_factory: SessionFactory,
    *,
    job_id: str,
    imported: int,
    stored: int,
) -> None:
    # Guard on running: an admin may have cancelled the job while it finished
    # its write, and a cancellation must not be overwritten by success.
    async with session_factory() as session:
        await session.execute(
            update(BackfillJobModel)
            .where(
                BackfillJobModel.id == job_id,
                BackfillJobModel.status == STATUS_RUNNING,
            )
            .values(
                status=STATUS_SUCCEEDED,
                imported=imported,
                stored=stored,
                error=None,
                finished_at=func.now(),
            )
        )
        await session.commit()


async def mark_failed(
    session_factory: SessionFactory, *, job_id: str, error: str
) -> None:
    # Cancelled jobs stay cancelled rather than turning into failures.
    async with session_factory() as session:
        await session.execute(
            update(BackfillJobModel)
            .where(
                BackfillJobModel.id == job_id,
                BackfillJobModel.status == STATUS_RUNNING,
            )
            .values(
                status=STATUS_FAILED,
                error=error[:500],
                finished_at=func.now(),
            )
        )
        await session.commit()


async def cancel_job(
    session_factory: SessionFactory, *, tenant_id: str, job_id: str
) -> BackfillJobModel | None:
    """Cancel a queued or running job owned by tenant.

    Running jobs are stopped cooperatively: the row is marked immediately and
    the worker checks the status at its next checkpoint. A job that already
    reached a terminal state is left untouched, so the caller can report a
    conflict instead of rewriting history.
    """
    async with session_factory() as session:
        result = await session.execute(
            update(BackfillJobModel)
            .where(
                BackfillJobModel.id == job_id,
                BackfillJobModel.tenant_id == tenant_id,
                BackfillJobModel.status.in_(ACTIVE_STATUSES),
            )
            .values(
                status=STATUS_CANCELLED,
                error="cancelled by administrator",
                finished_at=func.now(),
            )
            .returning(BackfillJobModel)
        )
        job = result.scalars().first()
        await session.commit()
        return job


async def retry_job(
    session_factory: SessionFactory, *, tenant_id: str, job_id: str
) -> BackfillJobModel | None:
    """Re-queue a failed job in place, clearing its previous result.

    The conditional update makes retries idempotent under concurrency: the
    first caller moves the row to ``pending`` and any second caller sees no
    row, so a failure cannot be queued twice. ``created_at`` is preserved.
    """
    async with session_factory() as session:
        result = await session.execute(
            update(BackfillJobModel)
            .where(
                BackfillJobModel.id == job_id,
                BackfillJobModel.tenant_id == tenant_id,
                BackfillJobModel.status == STATUS_FAILED,
            )
            .values(
                status=STATUS_PENDING,
                imported=0,
                stored=0,
                error=None,
                started_at=None,
                finished_at=None,
            )
            .returning(BackfillJobModel)
        )
        job = result.scalars().first()
        await session.commit()
        return job


async def fail_stale_jobs(
    session_factory: SessionFactory, *, stale_after_seconds: int
) -> int:
    """Fail jobs whose worker disappeared while they were running.

    ``started_at`` acts as a lease. A job that has been running for longer
    than the lease cannot still be executing (a fetch is bounded by the
    history size and the HTTP timeout), so it is marked failed and stays
    visible to the admin instead of sitting in ``running`` forever. The lease
    is long enough that a rolling restart of another replica does not
    interrupt an in-flight job. Retrying is safe: close writes are idempotent.
    """
    cutoff = datetime.now(UTC) - timedelta(seconds=stale_after_seconds)
    async with session_factory() as session:
        result = await session.execute(
            update(BackfillJobModel)
            .where(
                BackfillJobModel.status == STATUS_RUNNING,
                BackfillJobModel.started_at < cutoff,
            )
            .values(
                status=STATUS_FAILED,
                error="backfill worker stopped before the job finished",
                finished_at=datetime.now(UTC),
            )
        )
        await session.commit()
        return int(getattr(result, "rowcount", 0) or 0)
