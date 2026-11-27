from __future__ import annotations

import time
import uuid
from typing import Annotated

from cryptoscope_shared.tenant import TenantIdentity
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import require_tenant
from app.api.schemas import (
    AlertRuleOut,
    AlertTriggerOut,
    BackfillJobOut,
    BackfillRequest,
    BacktestMetricsOut,
    BacktestRequest,
    BacktestRunOut,
    HealthResponse,
)
from app.domain.backtest import MAX_BARS, bar_count
from app.infra.backfill import compute_window
from app.infra.backfill_store import (
    cancel_job,
    create_job,
    get_job,
    list_jobs,
    retry_job,
)
from app.infra.backtest_store import cancel_run, create_run, get_run, list_runs, retry_run
from app.infra.db import (
    AlertRuleModel,
    AlertTriggerModel,
    BackfillJobModel,
    BacktestRunModel,
)
from app.infra.history import DEFAULT_MAXLEN

router = APIRouter()


def get_session_factory(request: Request) -> async_sessionmaker[AsyncSession]:
    return request.app.state.session_factory


SessionFactory = Annotated[
    async_sessionmaker[AsyncSession], Depends(get_session_factory)
]
Tenant = Annotated[TenantIdentity, Depends(require_tenant)]


def _rule_out(rule: AlertRuleModel) -> AlertRuleOut:
    return AlertRuleOut(
        id=rule.id,
        tenant_id=rule.tenant_id,
        symbol=rule.symbol,
        symbol_b=rule.symbol_b,
        comparator=rule.comparator,
        threshold=rule.threshold,
        status=rule.status,
        created_at=rule.created_at,
        updated_at=rule.updated_at,
        interval=rule.interval,
        window_seconds=rule.window_seconds,
        cooldown_seconds=rule.cooldown_seconds,
    )


BACKFILL_INTERVALS = {"1m", "5m", "1h", "1d"}


def _trigger_out(trigger: AlertTriggerModel) -> AlertTriggerOut:
    return AlertTriggerOut(
        id=trigger.id,
        tenant_id=trigger.tenant_id,
        rule_id=trigger.rule_id,
        symbol=trigger.symbol,
        symbol_b=trigger.symbol_b,
        comparator=trigger.comparator,
        threshold=trigger.threshold,
        current_value=trigger.current_value,
        triggered_at=trigger.triggered_at,
        acknowledged=trigger.acknowledged,
        interval=trigger.interval,
        window_seconds=trigger.window_seconds,
    )


@router.get("/healthz", response_model=HealthResponse)
async def healthz() -> HealthResponse:
    return HealthResponse(status="ok")


@router.post(
    "/v1/admin/price-history/backfill",
    status_code=202,
    response_model=BackfillJobOut,
)
async def create_backfill_price_history_job(
    payload: BackfillRequest,
    request: Request,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> BackfillJobOut:
    """Queue a background job that rebuilds one series' persisted closes.

    Only the gateway reaches this route, and the gateway requires the admin
    realm role; the tenant identity is the gateway-forwarded one, never a
    caller-supplied value. The alert-service worker fetches the candles and
    records progress on the job.
    """
    symbol = payload.symbol.strip().upper()
    if len(symbol) < 3 or len(symbol) > 24 or not symbol.isalnum():
        raise HTTPException(
            status_code=422, detail="symbol must be 3-24 alphanumeric characters"
        )
    if payload.interval not in BACKFILL_INTERVALS:
        raise HTTPException(
            status_code=422, detail="interval must be one of 1m, 5m, 1h, 1d"
        )

    now_ms = int(time.time() * 1000)
    to_ms = payload.to_ms or now_ms
    if to_ms > now_ms + 60_000:
        raise HTTPException(status_code=422, detail="to_ms must not be in the future")

    settings = getattr(request.app.state, "settings", None)
    maxlen = getattr(settings, "price_history_maxlen", DEFAULT_MAXLEN)
    from_ms, to_ms = compute_window(
        to_ms=to_ms,
        days=payload.days,
        interval=payload.interval,
        maxlen=maxlen,
    )

    job = await create_job(
        session_factory,
        tenant_id=tenant.id,
        symbol=symbol,
        interval=payload.interval,
        from_ms=from_ms,
        to_ms=to_ms,
    )
    return _job_out(job)


@router.get(
    "/v1/admin/price-history/backfill",
    response_model=list[BackfillJobOut],
)
async def list_backfill_price_history_jobs(
    session_factory: SessionFactory,
    tenant: Tenant,
    limit: int = Query(default=20, ge=1, le=100),
) -> list[BackfillJobOut]:
    jobs = await list_jobs(session_factory, tenant_id=tenant.id, limit=limit)
    return [_job_out(job) for job in jobs]


@router.get(
    "/v1/admin/price-history/backfill/{job_id}",
    response_model=BackfillJobOut,
)
async def get_backfill_price_history_job(
    job_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> BackfillJobOut:
    try:
        uuid.UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="backfill job not found") from None
    job = await get_job(session_factory, tenant_id=tenant.id, job_id=job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="backfill job not found")
    return _job_out(job)


@router.post(
    "/v1/admin/price-history/backfill/{job_id}/cancel",
    response_model=BackfillJobOut,
)
async def cancel_backfill_price_history_job(
    job_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> BackfillJobOut:
    """Cancel a queued or running job owned by the caller's tenant.

    A queued job never runs; a running job stops at the worker's next
    checkpoint. Completed, failed, or already-cancelled jobs are not rewritten
    and return 409.
    """
    try:
        uuid.UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="backfill job not found") from None

    job = await cancel_job(session_factory, tenant_id=tenant.id, job_id=job_id)
    if job is not None:
        return _job_out(job)

    existing = await get_job(session_factory, tenant_id=tenant.id, job_id=job_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="backfill job not found")
    raise HTTPException(
        status_code=409, detail=f"backfill job is already {existing.status}"
    )


@router.post(
    "/v1/admin/price-history/backfill/{job_id}/retry",
    response_model=BackfillJobOut,
    status_code=202,
)
async def retry_backfill_price_history_job(
    job_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> BackfillJobOut:
    """Re-queue a failed job owned by the caller's tenant.

    The job keeps its id and requested window, is reset to pending with its
    previous counts and error cleared, and is claimed by the next worker pass.
    """
    try:
        uuid.UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="backfill job not found") from None

    job = await retry_job(session_factory, tenant_id=tenant.id, job_id=job_id)
    if job is not None:
        return _job_out(job)

    existing = await get_job(session_factory, tenant_id=tenant.id, job_id=job_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="backfill job not found")
    raise HTTPException(
        status_code=409,
        detail=f"only failed backfill jobs can be retried (status: {existing.status})",
    )


def _job_out(job: BackfillJobModel) -> BackfillJobOut:
    return BackfillJobOut(
        id=job.id,
        tenant_id=job.tenant_id,
        symbol=job.symbol,
        interval=job.interval,
        from_ms=job.from_ms,
        to_ms=job.to_ms,
        status=job.status,
        imported=job.imported,
        stored=job.stored,
        error=job.error,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


@router.post(
    "/v1/alert-rules/{rule_id}/backtests",
    status_code=202,
    response_model=BacktestRunOut,
)
async def create_backtest_run(
    rule_id: str,
    payload: BacktestRequest,
    request: Request,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> BacktestRunOut:
    """Queue a replay of one tenant-owned rule over stored candles.

    The run snapshots the rule's parameters and returns immediately; the
    alert-service worker fetches the range and records the metrics. Scope comes
    from the gateway-forwarded tenant, so another tenant's rule is a 404.
    """
    async with session_factory() as session:
        result = await session.execute(
            select(AlertRuleModel).where(
                AlertRuleModel.id == rule_id,
                AlertRuleModel.tenant_id == tenant.id,
            )
        )
        rule = result.scalar_one_or_none()
    if rule is None:
        raise HTTPException(status_code=404, detail="alert rule not found")
    if rule.symbol_b:
        raise HTTPException(
            status_code=422,
            detail="cross-venue spread rules cannot be backtested yet",
        )

    now_ms = int(time.time() * 1000)
    to_ms = payload.to_ms or now_ms
    if to_ms > now_ms + 60_000:
        raise HTTPException(status_code=422, detail="to_ms must not be in the future")

    bars = bar_count(payload.days, rule.interval)
    if bars > MAX_BARS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"backtest range covers {bars} bars at {rule.interval}, more than "
                f"the {MAX_BARS}-bar limit; reduce days or use a larger interval"
            ),
        )

    run = await create_run(
        session_factory,
        tenant_id=tenant.id,
        rule_id=rule.id,
        symbol=rule.symbol,
        interval=rule.interval,
        comparator=rule.comparator,
        threshold=rule.threshold,
        window_seconds=rule.window_seconds,
        cooldown_seconds=rule.cooldown_seconds,
        from_ms=to_ms - payload.days * 86_400_000,
        to_ms=to_ms,
    )
    return _run_out(run)


@router.get("/v1/backtests", response_model=list[BacktestRunOut])
async def list_backtest_runs(
    session_factory: SessionFactory,
    tenant: Tenant,
    rule_id: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
) -> list[BacktestRunOut]:
    runs = await list_runs(
        session_factory, tenant_id=tenant.id, rule_id=rule_id, limit=limit
    )
    return [_run_out(run) for run in runs]


@router.get("/v1/backtests/{run_id}", response_model=BacktestRunOut)
async def get_backtest_run(
    run_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> BacktestRunOut:
    try:
        uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="backtest run not found") from None
    run = await get_run(session_factory, tenant_id=tenant.id, run_id=run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="backtest run not found")
    return _run_out(run)


@router.post("/v1/backtests/{run_id}/cancel", response_model=BacktestRunOut)
async def cancel_backtest_run(
    run_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> BacktestRunOut:
    """Cancel a queued or running run owned by the caller's tenant.

    A queued run is never claimed; a running run is marked immediately and its
    late completion cannot overwrite the cancellation. Completed, failed, or
    already-cancelled runs return 409.
    """
    try:
        uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="backtest run not found") from None

    run = await cancel_run(session_factory, tenant_id=tenant.id, run_id=run_id)
    if run is not None:
        return _run_out(run)

    existing = await get_run(session_factory, tenant_id=tenant.id, run_id=run_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="backtest run not found")
    raise HTTPException(
        status_code=409, detail=f"backtest run is already {existing.status}"
    )


@router.post(
    "/v1/backtests/{run_id}/retry",
    response_model=BacktestRunOut,
    status_code=202,
)
async def retry_backtest_run(
    run_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> BacktestRunOut:
    """Re-queue a failed run owned by the caller's tenant.

    The run keeps its id, snapshotted rule parameters, and window, is reset to
    pending with its previous metrics and error cleared, and is claimed by the
    next worker pass.
    """
    try:
        uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="backtest run not found") from None

    run = await retry_run(session_factory, tenant_id=tenant.id, run_id=run_id)
    if run is not None:
        return _run_out(run)

    existing = await get_run(session_factory, tenant_id=tenant.id, run_id=run_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="backtest run not found")
    raise HTTPException(
        status_code=409,
        detail=f"only failed backtest runs can be retried (status: {existing.status})",
    )


def _run_out(run: BacktestRunModel) -> BacktestRunOut:
    return BacktestRunOut(
        id=run.id,
        tenant_id=run.tenant_id,
        rule_id=run.rule_id,
        symbol=run.symbol,
        interval=run.interval,
        comparator=run.comparator,
        threshold=run.threshold,
        window_seconds=run.window_seconds,
        cooldown_seconds=run.cooldown_seconds,
        from_ms=run.from_ms,
        to_ms=run.to_ms,
        status=run.status,
        bars=run.bars,
        trigger_count=run.trigger_count,
        result=(
            BacktestMetricsOut.model_validate(run.result) if run.result else None
        ),
        error=run.error,
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


@router.get("/v1/alert-rules", response_model=list[AlertRuleOut])
async def list_alert_rules(
    session_factory: SessionFactory,
    tenant: Tenant,
) -> list[AlertRuleOut]:
    async with session_factory() as session:
        query = (
            select(AlertRuleModel)
            .where(AlertRuleModel.tenant_id == tenant.id)
            .order_by(AlertRuleModel.created_at.desc())
        )
        result = await session.execute(query)
        return [_rule_out(rule) for rule in result.scalars().all()]


@router.get("/v1/alert-rules/{rule_id}", response_model=AlertRuleOut)
async def get_alert_rule(
    rule_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> AlertRuleOut:
    """Fetch one tenant-owned rule. Another tenant's rule is reported as 404."""
    async with session_factory() as session:
        result = await session.execute(
            select(AlertRuleModel).where(
                AlertRuleModel.id == rule_id,
                AlertRuleModel.tenant_id == tenant.id,
            )
        )
        rule = result.scalar_one_or_none()
        if not rule:
            raise HTTPException(status_code=404, detail="alert rule not found")
        return _rule_out(rule)


@router.get("/v1/triggers", response_model=list[AlertTriggerOut])
async def list_triggers(
    session_factory: SessionFactory,
    tenant: Tenant,
    limit: int = 50,
) -> list[AlertTriggerOut]:
    async with session_factory() as session:
        query = (
            select(AlertTriggerModel)
            .where(AlertTriggerModel.tenant_id == tenant.id)
            .order_by(AlertTriggerModel.triggered_at.desc())
            .limit(limit)
        )
        result = await session.execute(query)
        return [_trigger_out(trigger) for trigger in result.scalars().all()]


@router.post("/v1/triggers/{trigger_id}/ack", response_model=AlertTriggerOut)
async def acknowledge_trigger(
    trigger_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> AlertTriggerOut:
    """Mark a tenant-owned trigger as acknowledged. Acknowledging twice is a no-op.

    Triggers owned by another tenant are reported as 404, not 403.
    """
    async with session_factory() as session:
        result = await session.execute(
            select(AlertTriggerModel).where(
                AlertTriggerModel.id == trigger_id,
                AlertTriggerModel.tenant_id == tenant.id,
            )
        )
        trigger = result.scalar_one_or_none()
        if not trigger:
            raise HTTPException(status_code=404, detail="trigger not found")
        trigger.acknowledged = True
        await session.commit()
        return _trigger_out(trigger)


@router.delete("/v1/triggers")
async def clear_triggers(
    session_factory: SessionFactory,
    tenant: Tenant,
    acknowledged_only: bool = False,
) -> dict[str, int]:
    """Delete the caller's trigger history. With ``acknowledged_only`` only
    acknowledged rows are removed; otherwise the whole tenant history is
    cleared. Rows owned by other tenants are never touched."""
    async with session_factory() as session:
        query = delete(AlertTriggerModel).where(
            AlertTriggerModel.tenant_id == tenant.id
        )
        if acknowledged_only:
            query = query.where(AlertTriggerModel.acknowledged.is_(True))
        result = await session.execute(query)
        await session.commit()
        return {"deleted": int(getattr(result, "rowcount", 0) or 0)}
