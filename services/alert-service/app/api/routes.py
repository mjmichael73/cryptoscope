from __future__ import annotations

import csv
import io
import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, TypedDict

import httpx
from cryptoscope_shared.comparators import spread_pair_required, validate_rule_params
from cryptoscope_shared.expressions import (
    ExpressionError,
    canonical_expression,
    expression_symbols,
    primary_condition,
)
from cryptoscope_shared.tenant import TenantIdentity
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import require_tenant
from app.api.schemas import (
    AlertCoverageOut,
    AlertCoverageRowOut,
    AlertInsightsOut,
    AlertPreviewOut,
    AlertPreviewRequest,
    AlertRuleOut,
    AlertTriggerMarkerOut,
    AlertTriggerOut,
    BackfillJobOut,
    BackfillRequest,
    BacktestMetricsOut,
    BacktestRequest,
    BacktestRunOut,
    BacktestTriggerOut,
    DeliveryAttemptOut,
    DeliveryOut,
    DerivativeSampleOut,
    DigestOut,
    ExecutionQualityOut,
    FundingCarryOut,
    HealthResponse,
    MarketDigestDetailOut,
    MarketDigestOut,
    MarketDigestSettingsIn,
    MarketDigestSettingsOut,
    NotificationChannelIn,
    NotificationChannelOut,
    NotificationChannelUpdate,
    NotificationSettingsIn,
    NotificationSettingsOut,
    OptimizationRequest,
    OptimizationResultOut,
    OptimizationRowOut,
    OptimizationRunOut,
    PaperAnalyticsOut,
    PaperEquityPointOut,
    PaperFillMarkerOut,
    PaperFillOut,
    PaperPortfolioOut,
    PaperPositionOut,
    PruneTriggersOut,
    PruneTriggersRequest,
    ReplayTriggersOut,
    ReplayTriggersRequest,
    RuleChannelsIn,
    RuleChannelsOut,
    RuleInsightOut,
    StrategyBacktestOut,
    StrategyBacktestRequest,
    StrategyComparisonOut,
    StrategyComparisonRequest,
    StrategyComparisonRowOut,
    StrategyEquityPointOut,
    StrategyFillOut,
    StrategyOptimizationRequest,
    StrategyOptimizationRunOut,
    StrategyTradeOut,
    SymbolInsightOut,
    TriggerMarkerReportOut,
    TriggerRuleStatOut,
    TriggerStatsOut,
    TriggerSummaryDayOut,
    TriggerSummaryOut,
    TriggerSummarySymbolOut,
)
from app.domain import insights, optimizer, strategy_optimizer
from app.domain.backtest import MAX_BARS, bar_count
from app.domain.execution_quality import FillQualityInput, build_execution_quality
from app.domain.notifications import (
    DigestSchedule,
    NotificationConfigError,
    QuietHours,
)
from app.domain.paper_analytics import compute_benchmark
from app.domain.strategy import simulate
from app.domain.strategy_compare import rank_comparisons
from app.domain.trigger_markers import MAX_MARKERS, build_trigger_markers
from app.infra import (
    market_digest_store,
    notification_store,
    optimization_store,
    trigger_marker_store,
)
from app.infra.backfill import INTERVAL_MS, compute_window, fetch_closes
from app.infra.backfill_store import (
    cancel_job,
    create_job,
    get_job,
    list_jobs,
    retry_job,
)
from app.infra.backtest_store import (
    cancel_run,
    create_run,
    delete_run,
    get_run,
    list_runs,
    retry_run,
)
from app.infra.backtest_worker import (
    evaluate_rule,
    load_imbalance_series,
    load_large_print_series,
    load_liquidation_series,
)
from app.infra.db import (
    AlertRuleModel,
    AlertTriggerModel,
    BackfillJobModel,
    BacktestRunModel,
    NotificationChannelModel,
    PaperFillModel,
    PaperPortfolioModel,
    StrategyModel,
)
from app.infra.history import DEFAULT_MAXLEN
from app.infra.paper_store import list_symbol_fills
from app.infra.secrets import SecretBox, SecretBoxError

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
        expression=rule.expression,
        schema_version=rule.schema_version,
        paper_action=rule.paper_action,
        paper_portfolio_id=rule.paper_portfolio_id,
        snoozed_until=rule.snoozed_until,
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
        expression=trigger.expression,
        matched_symbol=trigger.matched_symbol,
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
    max_window_ms = (maxlen + 1) * INTERVAL_MS[payload.interval]
    max_days = (max_window_ms + 86_400_000 - 1) // 86_400_000
    if payload.days > max_days:
        raise HTTPException(
            status_code=422,
            detail=f"days must be between 1 and {max_days} for {payload.interval}",
        )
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
        expression=rule.expression,
        symbol_b=rule.symbol_b,
    )
    return _run_out(run)


@router.post(
    "/v1/alert-rules/{rule_id}/replay-triggers",
    response_model=ReplayTriggersOut,
)
async def replay_rule_triggers(
    rule_id: str,
    payload: ReplayTriggersRequest,
    request: Request,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> ReplayTriggersOut:
    """Evaluate one tenant-owned rule over a window and return its triggers.

    Synchronous so the replay page can fetch markers before opening the paced
    stream. It reuses the backtest machinery: the same tenant-scoped candle
    fetch from query-service, the same replay engine, and the same cooldown
    semantics. Scope comes from the gateway-forwarded tenant, so another
    tenant's rule is a 404.
    """
    if payload.to_ms <= payload.from_ms:
        raise HTTPException(status_code=422, detail="to_ms must be after from_ms")
    now_ms = int(time.time() * 1000)
    if payload.to_ms > now_ms + 60_000:
        raise HTTPException(status_code=422, detail="to_ms must not be in the future")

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

    interval_ms = INTERVAL_MS.get(rule.interval)
    if interval_ms is None:
        raise HTTPException(status_code=422, detail="rule has an unsupported interval")
    bars = (payload.to_ms - payload.from_ms) // interval_ms
    if bars > MAX_BARS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"replay range covers {bars} bars at {rule.interval}, more than "
                f"the {MAX_BARS}-bar limit; narrow the window or use a larger interval"
            ),
        )

    async with httpx.AsyncClient(timeout=60.0) as client:
        liquidations = await load_liquidation_series(
            session_factory,
            settings=request.app.state.settings,
            tenant_id=tenant.id,
            symbol=rule.symbol,
            from_ms=payload.from_ms,
            to_ms=payload.to_ms,
            comparator=rule.comparator,
        )
        imbalances = await load_imbalance_series(
            session_factory,
            settings=request.app.state.settings,
            tenant_id=tenant.id,
            symbol=rule.symbol,
            from_ms=payload.from_ms,
            to_ms=payload.to_ms,
            comparator=rule.comparator,
        )
        large_prints = await load_large_print_series(
            session_factory,
            settings=request.app.state.settings,
            tenant_id=tenant.id,
            symbol=rule.symbol,
            from_ms=payload.from_ms,
            to_ms=payload.to_ms,
            comparator=rule.comparator,
        )
        evaluation = await evaluate_rule(
            client=client,
            settings=request.app.state.settings,
            tenant_id=tenant.id,
            symbol=rule.symbol,
            interval=rule.interval,
            from_ms=payload.from_ms,
            to_ms=payload.to_ms,
            comparator=rule.comparator,
            threshold=rule.threshold,
            window_seconds=rule.window_seconds,
            cooldown_seconds=rule.cooldown_seconds,
            expression=rule.expression,
            symbol_b=rule.symbol_b,
            liquidations=liquidations,
            imbalances=imbalances,
            large_prints=large_prints,
        )
    return ReplayTriggersOut(
        rule_id=rule.id,
        symbol=rule.symbol,
        interval=rule.interval,
        from_ms=payload.from_ms,
        to_ms=payload.to_ms,
        bars=evaluation["bars"],
        trigger_count=evaluation["trigger_count"],
        triggers=[BacktestTriggerOut(**trigger) for trigger in evaluation["triggers"]],
    )


@router.post("/v1/alert-rules/preview", response_model=AlertPreviewOut)
async def preview_alert_rule(
    payload: AlertPreviewRequest,
    request: Request,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> AlertPreviewOut:
    """Dry-run an unsaved rule over recent stored candles.

    The builder can try a rule before saving it: the payload is validated with
    the same shared vocabulary a create command uses, then replayed through the
    backtest machinery over a bounded window ending now. Nothing is persisted
    and no trigger is written; scope comes from the gateway-forwarded tenant so
    every candle read is tenant-scoped.
    """
    interval_ms = INTERVAL_MS.get(payload.interval)
    if interval_ms is None:
        raise HTTPException(status_code=422, detail="unsupported interval")

    expression = None
    if payload.expression is not None:
        if (
            payload.symbol is not None
            or payload.comparator is not None
            or payload.threshold is not None
            or payload.symbol_b is not None
            or payload.window_seconds is not None
        ):
            raise HTTPException(
                status_code=422,
                detail=(
                    "a preview expression derives symbol, comparator, threshold "
                    "and window from its conditions"
                ),
            )
        try:
            expression = canonical_expression(payload.expression)
            primary = primary_condition(expression)
        except ExpressionError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        symbol = primary["symbol"]
        comparator = primary["comparator"]
        threshold = float(primary["threshold"])
        window_seconds = primary["window_seconds"]
        symbol_b = primary["symbol_b"]
    else:
        if not payload.symbol or not payload.comparator or payload.threshold is None:
            raise HTTPException(
                status_code=422,
                detail="symbol, comparator and threshold are required",
            )
        symbol = payload.symbol.strip().upper()
        comparator = payload.comparator
        threshold = payload.threshold
        window_seconds = payload.window_seconds
        symbol_b = payload.symbol_b
        try:
            validate_rule_params(comparator, window_seconds, threshold)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if spread_pair_required(comparator) and not symbol_b:
            raise HTTPException(
                status_code=422, detail=f"{comparator} requires symbol_b"
            )
        if symbol_b and not spread_pair_required(comparator):
            raise HTTPException(
                status_code=422,
                detail="symbol_b is only valid for spread comparators",
            )

    to_ms = int(time.time() * 1000)
    from_ms = to_ms - payload.bars * interval_ms
    async with httpx.AsyncClient(timeout=60.0) as client:
        liquidations = await load_liquidation_series(
            session_factory,
            settings=request.app.state.settings,
            tenant_id=tenant.id,
            symbol=symbol,
            from_ms=from_ms,
            to_ms=to_ms,
            comparator=comparator,
        )
        imbalances = await load_imbalance_series(
            session_factory,
            settings=request.app.state.settings,
            tenant_id=tenant.id,
            symbol=symbol,
            from_ms=from_ms,
            to_ms=to_ms,
            comparator=comparator,
        )
        large_prints = await load_large_print_series(
            session_factory,
            settings=request.app.state.settings,
            tenant_id=tenant.id,
            symbol=symbol,
            from_ms=from_ms,
            to_ms=to_ms,
            comparator=comparator,
        )
        evaluation = await evaluate_rule(
            client=client,
            settings=request.app.state.settings,
            tenant_id=tenant.id,
            symbol=symbol,
            interval=payload.interval,
            from_ms=from_ms,
            to_ms=to_ms,
            comparator=comparator,
            threshold=threshold,
            window_seconds=window_seconds,
            cooldown_seconds=payload.cooldown_seconds,
            expression=expression,
            symbol_b=symbol_b,
            liquidations=liquidations,
            imbalances=imbalances,
            large_prints=large_prints,
        )
    return AlertPreviewOut(
        symbol=symbol,
        comparator=comparator,
        interval=payload.interval,
        bars=evaluation["bars"],
        trigger_count=evaluation["trigger_count"],
        triggers=[
            BacktestTriggerOut(**trigger) for trigger in evaluation["triggers"]
        ],
        warmup_bars=evaluation["warmup_bars"],
        window_fits_history=evaluation["window_fits_history"],
        evaluation=evaluation["evaluation"],
        note=evaluation["note"],
    )


@router.post("/v1/strategy-backtests", response_model=StrategyBacktestOut)
async def run_strategy_backtest(
    payload: StrategyBacktestRequest,
    request: Request,
    tenant: Tenant,
) -> StrategyBacktestOut:
    """Replay a strategy's entry/exit trees over stored candles, synchronously.

    Unlike rule backtests there is no queued run: the simulation is pure and
    bounded by ``MAX_BARS``, so the response carries the whole equity curve.
    Scope comes from the gateway-forwarded tenant, and the candle read goes to
    query-service with that tenant.
    """
    if payload.interval not in INTERVAL_MS:
        raise HTTPException(status_code=422, detail="unsupported interval")
    bars = bar_count(payload.days, payload.interval)
    if bars > MAX_BARS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"backtest range covers {bars} bars at {payload.interval}, more than "
                f"the {MAX_BARS}-bar limit; reduce days or use a larger interval"
            ),
        )
    now_ms = int(time.time() * 1000)
    to_ms = payload.to_ms or now_ms
    if to_ms > now_ms + 60_000:
        raise HTTPException(status_code=422, detail="to_ms must not be in the future")
    from_ms = to_ms - payload.days * 86_400_000

    symbol = payload.symbol.strip().upper()
    try:
        entry = canonical_expression(payload.entry_expression)
        exit_ = canonical_expression(payload.exit_expression)
    except ExpressionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    for label, tree in (("entry", entry), ("exit", exit_)):
        if symbol not in expression_symbols(tree):
            raise HTTPException(
                status_code=422, detail=f"{label} expression must reference {symbol}"
            )

    async with httpx.AsyncClient(timeout=60.0) as client:
        closes = await fetch_closes(
            client,
            request.app.state.settings,
            tenant_id=tenant.id,
            symbol=symbol,
            interval=payload.interval,
            from_ms=from_ms,
            to_ms=to_ms,
        )
    if len(closes) < 2:
        raise HTTPException(status_code=422, detail="no candles in the requested range")

    result = simulate(
        closes,
        entry,
        exit_,
        symbol=symbol,
        position_size=payload.position_size,
    )
    return StrategyBacktestOut(
        symbol=symbol,
        interval=payload.interval,
        bars=len(closes),
        final_equity=result.final_equity,
        total_return_pct=result.total_return_pct,
        win_rate_pct=result.win_rate_pct,
        max_drawdown_pct=result.max_drawdown_pct,
        exposure_pct=result.exposure_pct,
        fills=[
            StrategyFillOut(
                side=fill.side,
                open_time_ms=fill.open_time_ms,
                price=fill.price,
                reason=fill.reason,
            )
            for fill in result.fills
        ],
        trades=[
            StrategyTradeOut(
                entry_time_ms=trade.entry_time_ms,
                entry_price=trade.entry_price,
                exit_time_ms=trade.exit_time_ms,
                exit_price=trade.exit_price,
                pnl_pct=trade.pnl_pct,
            )
            for trade in result.trades
        ],
        equity_curve=[
            StrategyEquityPointOut(open_time_ms=open_time_ms, equity=equity)
            for open_time_ms, equity in result.equity_curve
        ],
    )


@router.post("/v1/strategy-comparisons", response_model=StrategyComparisonOut)
async def compare_strategies(
    payload: StrategyComparisonRequest,
    request: Request,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> StrategyComparisonOut:
    """Rank several saved strategies over the same rolling window.

    Each strategy is simulated on its own symbol and interval, with one
    candle read per distinct series, so the ranking compares every strategy
    in the market it was written for. Strategies are tenant-scoped: an id that
    is unknown or belongs to another tenant is a `404`.
    """
    ids = list(dict.fromkeys(payload.strategy_ids))
    if len(ids) < 2:
        raise HTTPException(
            status_code=422, detail="at least two distinct strategies are needed"
        )

    async with session_factory() as session:
        result = await session.execute(
            select(StrategyModel).where(
                StrategyModel.tenant_id == tenant.id,
                StrategyModel.id.in_(ids),
            )
        )
        strategies = {strategy.id: strategy for strategy in result.scalars().all()}
    if len(strategies) != len(ids):
        raise HTTPException(status_code=404, detail="strategy not found")

    now_ms = int(time.time() * 1000)
    from_ms = now_ms - payload.days * 86_400_000
    series: dict[tuple[str, str], list[tuple[int, float]]] = {}
    async with httpx.AsyncClient(timeout=60.0) as client:
        for symbol, interval in {
            (strategy.symbol, strategy.interval) for strategy in strategies.values()
        }:
            if interval not in INTERVAL_MS:
                raise HTTPException(status_code=422, detail="unsupported interval")
            if bar_count(payload.days, interval) > MAX_BARS:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"{symbol} {interval} comparison covers more than the "
                        f"{MAX_BARS}-bar limit; reduce days"
                    ),
                )
            series[(symbol, interval)] = await fetch_closes(
                client,
                request.app.state.settings,
                tenant_id=tenant.id,
                symbol=symbol,
                interval=interval,
                from_ms=from_ms,
                to_ms=now_ms,
            )

    entries = []
    for strategy_id in ids:
        strategy = strategies[strategy_id]
        closes = series[(strategy.symbol, strategy.interval)]
        if len(closes) < 2:
            raise HTTPException(
                status_code=422,
                detail=f"no candles for {strategy.symbol} {strategy.interval}",
            )
        entries.append(
            (
                strategy.id,
                strategy.name,
                strategy.symbol,
                strategy.interval,
                simulate(
                    closes,
                    strategy.entry_expression,
                    strategy.exit_expression,
                    symbol=strategy.symbol,
                    position_size=strategy.position_size,
                ),
            )
        )

    rows = rank_comparisons(entries)
    return StrategyComparisonOut(
        days=payload.days,
        from_ms=from_ms,
        to_ms=now_ms,
        rows=[
            StrategyComparisonRowOut(
                strategy_id=row.strategy_id,
                name=row.name,
                symbol=row.symbol,
                interval=row.interval,
                total_return_pct=row.total_return_pct,
                max_drawdown_pct=row.max_drawdown_pct,
                sharpe=row.sharpe,
                trades=row.trades,
                win_rate_pct=row.win_rate_pct,
                final_equity=row.final_equity,
            )
            for row in rows
        ],
    )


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


@router.delete("/v1/backtests/{run_id}")
async def delete_backtest_run(
    run_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> dict[str, bool]:
    """Delete a tenant-owned backtest run. Missing or foreign runs 404."""
    try:
        uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="backtest run not found") from None
    deleted = await delete_run(session_factory, tenant_id=tenant.id, run_id=run_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="backtest run not found")
    return {"deleted": True}


@router.get("/v1/backtests/{run_id}/export")
async def export_backtest_run(
    run_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
    format: str = "csv",
) -> Response:
    if format not in ("csv", "json"):
        raise HTTPException(status_code=400, detail="format must be csv or json")
    try:
        uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="backtest run not found") from None
    run = await get_run(session_factory, tenant_id=tenant.id, run_id=run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="backtest run not found")

    out = _run_out(run)
    triggers = []
    if out.result is not None:
        triggers = [t.model_dump() for t in out.result.triggers]

    if format == "json":
        payload = out.model_dump(mode="json")
        payload["triggers"] = triggers
        return Response(
            content=json.dumps(payload),
            media_type="application/json",
            headers={"Content-Disposition": f"attachment; filename=backtest-{run_id}.json"},
        )

    output = io.StringIO()
    fieldnames = [
        "run_id", "rule_id", "symbol", "symbol_b", "interval", "comparator",
        "threshold", "window_seconds", "cooldown_seconds", "status", "bars",
        "trigger_count", "from_ms", "to_ms", "open_time_ms", "close", "value", "matched_symbol",
    ]
    writer = csv.DictWriter(output, fieldnames=fieldnames)
    writer.writeheader()
    base = {
        "run_id": out.id,
        "rule_id": out.rule_id,
        "symbol": out.symbol,
        "symbol_b": out.symbol_b or "",
        "interval": out.interval,
        "comparator": out.comparator,
        "threshold": out.threshold,
        "window_seconds": out.window_seconds if out.window_seconds is not None else "",
        "cooldown_seconds": out.cooldown_seconds,
        "status": out.status,
        "bars": out.bars,
        "trigger_count": out.trigger_count,
        "from_ms": out.from_ms,
        "to_ms": out.to_ms,
    }
    if triggers:
        for t in triggers:
            writer.writerow({**base, "open_time_ms": t["open_time_ms"], "close": t["close"], "value": t["value"], "matched_symbol": t.get("matched_symbol") or ""})
    else:
        writer.writerow({**base, "open_time_ms": "", "close": "", "value": "", "matched_symbol": ""})
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=backtest-{run_id}.csv"},
    )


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
        symbol_b=run.symbol_b,
        interval=run.interval,
        comparator=run.comparator,
        threshold=run.threshold,
        window_seconds=run.window_seconds,
        cooldown_seconds=run.cooldown_seconds,
        expression=run.expression,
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


@router.post(
    "/v1/alert-rules/{rule_id}/optimizations",
    status_code=202,
    response_model=OptimizationRunOut,
)
async def create_optimization_run(
    rule_id: str,
    payload: OptimizationRequest,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> OptimizationRunOut:
    """Queue a walk-forward sweep of one tenant-owned rule.

    The run snapshots the rule's parameters, the grid, and the train/test split
    at queue time, so a later rule edit cannot change what a stored ranking
    means. The worker replays the grid; this route only validates and returns.
    Scope comes from the gateway-forwarded tenant, so another tenant's rule is
    a 404.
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

    now_ms = int(time.time() * 1000)
    to_ms = payload.to_ms or now_ms
    if to_ms > now_ms + 60_000:
        raise HTTPException(status_code=422, detail="to_ms must not be in the future")

    bars = bar_count(payload.days, rule.interval)
    if bars > MAX_BARS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"optimization range covers {bars} bars at {rule.interval}, more than "
                f"the {MAX_BARS}-bar limit; reduce days or use a larger interval"
            ),
        )

    try:
        optimizer.expand_grid(
            base_threshold=rule.threshold,
            base_window=rule.window_seconds,
            thresholds=payload.grid.thresholds,
            windows=payload.grid.windows,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    run = await optimization_store.create_run(
        session_factory,
        tenant_id=tenant.id,
        rule_id=rule.id,
        symbol=rule.symbol,
        interval=rule.interval,
        comparator=rule.comparator,
        threshold=rule.threshold,
        window_seconds=rule.window_seconds,
        cooldown_seconds=rule.cooldown_seconds,
        grid={
            "thresholds": payload.grid.thresholds,
            "windows": payload.grid.windows,
        },
        train_fraction=payload.train_fraction,
        from_ms=to_ms - payload.days * 86_400_000,
        to_ms=to_ms,
        expression=rule.expression,
        symbol_b=rule.symbol_b,
    )
    return _optimization_out(run)


@router.get("/v1/optimizations", response_model=list[OptimizationRunOut])
async def list_optimization_runs(
    session_factory: SessionFactory,
    tenant: Tenant,
    rule_id: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
) -> list[OptimizationRunOut]:
    runs = await optimization_store.list_runs(
        session_factory, tenant_id=tenant.id, rule_id=rule_id, limit=limit
    )
    return [_optimization_out(run) for run in runs]


@router.get("/v1/optimizations/{run_id}", response_model=OptimizationRunOut)
async def get_optimization_run(
    run_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> OptimizationRunOut:
    try:
        uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="optimization run not found") from None
    run = await optimization_store.get_run(
        session_factory, tenant_id=tenant.id, run_id=run_id
    )
    if run is None:
        raise HTTPException(status_code=404, detail="optimization run not found")
    return _optimization_out(run)


@router.delete("/v1/optimizations/{run_id}")
async def delete_optimization_run(
    run_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> dict[str, bool]:
    """Delete a tenant-owned alert-rule optimization run."""
    try:
        uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="optimization run not found") from None
    deleted = await optimization_store.delete_run(
        session_factory, tenant_id=tenant.id, run_id=run_id, kind="rule"
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="optimization run not found")
    return {"deleted": True}


@router.post("/v1/optimizations/{run_id}/cancel", response_model=OptimizationRunOut)
async def cancel_optimization_run(
    run_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> OptimizationRunOut:
    """Cancel a queued or running sweep owned by the caller's tenant."""
    try:
        uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="optimization run not found") from None

    run = await optimization_store.cancel_run(
        session_factory, tenant_id=tenant.id, run_id=run_id
    )
    if run is not None:
        return _optimization_out(run)

    existing = await optimization_store.get_run(
        session_factory, tenant_id=tenant.id, run_id=run_id
    )
    if existing is None:
        raise HTTPException(status_code=404, detail="optimization run not found")
    raise HTTPException(
        status_code=409, detail=f"optimization run is already {existing.status}"
    )


@router.post(
    "/v1/optimizations/{run_id}/retry",
    response_model=OptimizationRunOut,
    status_code=202,
)
async def retry_optimization_run(
    run_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> OptimizationRunOut:
    """Re-queue a failed sweep in place over the same grid and split."""
    try:
        uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="optimization run not found") from None

    run = await optimization_store.retry_run(
        session_factory, tenant_id=tenant.id, run_id=run_id
    )
    if run is not None:
        return _optimization_out(run)

    existing = await optimization_store.get_run(
        session_factory, tenant_id=tenant.id, run_id=run_id
    )
    if existing is None:
        raise HTTPException(status_code=404, detail="optimization run not found")
    raise HTTPException(
        status_code=409,
        detail=f"only failed optimization runs can be retried (status: {existing.status})",
    )


def _strategy_optimization_out(run: Any) -> StrategyOptimizationRunOut:
    return StrategyOptimizationRunOut(
        id=run.id,
        tenant_id=run.tenant_id,
        strategy_id=run.strategy_id,
        symbol=run.symbol,
        interval=run.interval,
        grid=run.grid,
        train_fraction=run.train_fraction,
        from_ms=run.from_ms,
        to_ms=run.to_ms,
        status=run.status,
        combinations=run.combinations,
        completed=run.completed,
        best=run.best,
        result=run.result,
        error=run.error,
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


@router.post(
    "/v1/strategies/{strategy_id}/optimizations",
    status_code=202,
    response_model=StrategyOptimizationRunOut,
)
async def create_strategy_optimization_run(
    strategy_id: str,
    payload: StrategyOptimizationRequest,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> StrategyOptimizationRunOut:
    """Queue a walk-forward sweep of one tenant-owned strategy.

    The run snapshots the strategy's entry/exit trees and sizing, the grid, and
    the train/test split at queue time, so a later strategy edit cannot change
    what a stored ranking means. The shared optimizer worker simulates the
    grid; this route only validates and returns. Scope comes from the
    gateway-forwarded tenant, so another tenant's strategy is a 404.
    """
    try:
        uuid.UUID(strategy_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="strategy not found") from None
    async with session_factory() as session:
        result = await session.execute(
            select(StrategyModel).where(
                StrategyModel.id == strategy_id,
                StrategyModel.tenant_id == tenant.id,
            )
        )
        strategy = result.scalar_one_or_none()
    if strategy is None:
        raise HTTPException(status_code=404, detail="strategy not found")

    now_ms = int(time.time() * 1000)
    to_ms = payload.to_ms or now_ms
    if to_ms > now_ms + 60_000:
        raise HTTPException(status_code=422, detail="to_ms must not be in the future")

    bars = bar_count(payload.days, strategy.interval)
    if bars > MAX_BARS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"optimization range covers {bars} bars at {strategy.interval}, more "
                f"than the {MAX_BARS}-bar limit; reduce days or use a larger interval"
            ),
        )

    try:
        strategy_optimizer.expand_grid(
            base_entry=strategy_optimizer.first_threshold(strategy.entry_expression),
            base_exit=strategy_optimizer.first_threshold(strategy.exit_expression),
            entry_thresholds=payload.grid.entry_thresholds,
            exit_thresholds=payload.grid.exit_thresholds,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    run = await optimization_store.create_strategy_run(
        session_factory,
        tenant_id=tenant.id,
        strategy_id=strategy.id,
        symbol=strategy.symbol,
        interval=strategy.interval,
        snapshot={
            "entry_expression": strategy.entry_expression,
            "exit_expression": strategy.exit_expression,
            "position_size": strategy.position_size,
        },
        grid={
            "entry_thresholds": payload.grid.entry_thresholds,
            "exit_thresholds": payload.grid.exit_thresholds,
        },
        train_fraction=payload.train_fraction,
        from_ms=to_ms - payload.days * 86_400_000,
        to_ms=to_ms,
    )
    return _strategy_optimization_out(run)


@router.get(
    "/v1/strategy-optimizations",
    response_model=list[StrategyOptimizationRunOut],
)
async def list_strategy_optimization_runs(
    session_factory: SessionFactory,
    tenant: Tenant,
    strategy_id: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
) -> list[StrategyOptimizationRunOut]:
    runs = await optimization_store.list_strategy_runs(
        session_factory, tenant_id=tenant.id, strategy_id=strategy_id, limit=limit
    )
    return [_strategy_optimization_out(run) for run in runs]


@router.get(
    "/v1/strategy-optimizations/{run_id}",
    response_model=StrategyOptimizationRunOut,
)
async def get_strategy_optimization_run(
    run_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> StrategyOptimizationRunOut:
    run = await optimization_store.get_strategy_run(
        session_factory, tenant_id=tenant.id, run_id=run_id
    )
    if run is None:
        raise HTTPException(status_code=404, detail="optimization run not found")
    return _strategy_optimization_out(run)


@router.delete("/v1/strategy-optimizations/{run_id}")
async def delete_strategy_optimization_run(
    run_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> dict[str, bool]:
    """Delete a tenant-owned strategy optimization run."""
    try:
        uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="optimization run not found") from None
    deleted = await optimization_store.delete_run(
        session_factory, tenant_id=tenant.id, run_id=run_id, kind="strategy"
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="optimization run not found")
    return {"deleted": True}


@router.post(
    "/v1/strategy-optimizations/{run_id}/cancel",
    response_model=StrategyOptimizationRunOut,
)
async def cancel_strategy_optimization_run(
    run_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> StrategyOptimizationRunOut:
    """Cancel a queued or running strategy sweep owned by the caller's tenant."""
    existing = await optimization_store.get_strategy_run(
        session_factory, tenant_id=tenant.id, run_id=run_id
    )
    if existing is None:
        raise HTTPException(status_code=404, detail="optimization run not found")
    run = await optimization_store.cancel_run(
        session_factory, tenant_id=tenant.id, run_id=run_id
    )
    if run is None:
        raise HTTPException(
            status_code=409, detail=f"optimization run is already {existing.status}"
        )
    return _strategy_optimization_out(run)


def _optimization_out(run: Any) -> OptimizationRunOut:
    return OptimizationRunOut(
        id=run.id,
        tenant_id=run.tenant_id,
        rule_id=run.rule_id,
        symbol=run.symbol,
        symbol_b=run.symbol_b,
        interval=run.interval,
        comparator=run.comparator,
        threshold=run.threshold,
        window_seconds=run.window_seconds,
        cooldown_seconds=run.cooldown_seconds,
        expression=run.expression,
        grid=run.grid,
        train_fraction=run.train_fraction,
        from_ms=run.from_ms,
        to_ms=run.to_ms,
        status=run.status,
        combinations=run.combinations,
        completed=run.completed,
        best=OptimizationRowOut.model_validate(run.best) if run.best else None,
        result=OptimizationResultOut.model_validate(run.result) if run.result else None,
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


@router.get("/v1/alert-rules/export")
async def export_alert_rules(
    session_factory: SessionFactory,
    tenant: Tenant,
    format: str = "csv",
) -> Response:
    if format not in ("csv", "json"):
        raise HTTPException(status_code=400, detail="format must be csv or json")
    async with session_factory() as session:
        result = await session.execute(
            select(AlertRuleModel)
            .where(AlertRuleModel.tenant_id == tenant.id)
            .order_by(AlertRuleModel.created_at.desc())
        )
        rows = [_rule_out(rule).model_dump(mode="json") for rule in result.scalars().all()]
    if format == "json":
        return Response(content=json.dumps(rows), media_type="application/json")
    output = io.StringIO()
    fieldnames = [
        "id",
        "symbol",
        "symbol_b",
        "comparator",
        "threshold",
        "status",
        "interval",
        "window_seconds",
        "cooldown_seconds",
        "paper_action",
        "paper_portfolio_id",
        "snoozed_until",
        "created_at",
        "updated_at",
    ]
    writer = csv.DictWriter(output, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=alert-rules.csv"},
    )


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


@router.get("/v1/alert-insights", response_model=AlertInsightsOut)
async def alert_insights(
    session_factory: SessionFactory,
    tenant: Tenant,
    days: int = Query(default=insights.DEFAULT_DAYS, ge=1, le=insights.MAX_DAYS),
) -> AlertInsightsOut:
    """Roll the tenant's trigger history up over a day window.

    Reads the tenant's triggers since the window start and aggregates them in
    ``app.domain.insights``: per-rule counts, shares, median gaps and last fire,
    symbol totals, and a 24-hour UTC histogram. Trigger rows are bounded by the
    window, so this stays a single tenant-scoped query.
    """
    now = datetime.now(UTC)
    from_dt = now - timedelta(days=days)
    async with session_factory() as session:
        result = await session.execute(
            select(AlertTriggerModel)
            .where(
                AlertTriggerModel.tenant_id == tenant.id,
                AlertTriggerModel.triggered_at >= from_dt,
            )
            .order_by(AlertTriggerModel.triggered_at)
        )
        rows = [
            (
                trigger.rule_id,
                trigger.symbol,
                int(trigger.triggered_at.timestamp() * 1000),
            )
            for trigger in result.scalars().all()
        ]

    report = insights.aggregate(rows)
    return AlertInsightsOut(
        days=days,
        from_ms=int(from_dt.timestamp() * 1000),
        to_ms=int(now.timestamp() * 1000),
        total=report.total,
        busiest_rule_id=report.busiest_rule_id,
        rules=[
            RuleInsightOut(
                rule_id=rule.rule_id,
                symbol=rule.symbol,
                triggers=rule.triggers,
                share_pct=rule.share_pct,
                last_trigger_ms=rule.last_trigger_ms,
                median_gap_seconds=rule.median_gap_seconds,
            )
            for rule in report.rules
        ],
        symbols=[
            SymbolInsightOut(symbol=symbol.symbol, triggers=symbol.triggers)
            for symbol in report.symbols
        ],
        hours=list(report.hours),
    )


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


@router.get("/v1/triggers/summary", response_model=TriggerSummaryOut)
async def get_trigger_summary(
    session_factory: SessionFactory,
    tenant: Tenant,
    days: int = Query(default=7, ge=1, le=90),
    symbol: str | None = Query(default=None, min_length=1, max_length=32),
) -> TriggerSummaryOut:
    """Tenant-scoped trigger counts rolled up by UTC day and symbol."""
    now = datetime.now(UTC)
    from_dt = now - timedelta(days=days)
    from_ms = int(from_dt.timestamp() * 1000)
    to_ms = int(now.timestamp() * 1000)
    normalized = symbol.strip().upper() if symbol else None
    async with session_factory() as session:
        stmt = select(AlertTriggerModel).where(
            AlertTriggerModel.tenant_id == tenant.id,
            AlertTriggerModel.triggered_at >= from_dt,
        )
        if normalized:
            stmt = stmt.where(AlertTriggerModel.symbol == normalized)
        stmt = stmt.order_by(AlertTriggerModel.triggered_at.desc()).limit(10000)
        result = await session.execute(stmt)
        rows = list(result.scalars().all())

    # Build day buckets for the full window (oldest first).
    by_day_map: dict[str, int] = {}
    start_day = from_dt.date()
    end_day = now.date()
    cur = start_day
    while cur <= end_day:
        by_day_map[cur.isoformat()] = 0
        cur = cur + timedelta(days=1)

    symbol_counts: dict[str, int] = {}
    for row in rows:
        day_key = row.triggered_at.date().isoformat()
        if day_key in by_day_map:
            by_day_map[day_key] += 1
        else:
            # triggered_at exactly on boundary; include
            by_day_map[day_key] = by_day_map.get(day_key, 0) + 1
        sym = row.symbol
        symbol_counts[sym] = symbol_counts.get(sym, 0) + 1

    by_day = [TriggerSummaryDayOut(day=k, triggers=v) for k, v in sorted(by_day_map.items())]
    symbols = [
        TriggerSummarySymbolOut(symbol=k, triggers=v)
        for k, v in sorted(symbol_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ][:20]
    return TriggerSummaryOut(
        days=days,
        from_ms=from_ms,
        to_ms=to_ms,
        total=len(rows),
        by_day=by_day,
        symbols=symbols,
    )


@router.get("/v1/triggers/summary/export")
async def export_trigger_summary(
    session_factory: SessionFactory,
    tenant: Tenant,
    days: int = Query(default=7, ge=1, le=90),
    symbol: str | None = Query(default=None, min_length=1, max_length=32),
    format: str = "csv",
) -> Response:
    if format not in ("csv", "json"):
        raise HTTPException(status_code=400, detail="format must be csv or json")
    summary = await get_trigger_summary(session_factory, tenant, days=days, symbol=symbol)
    rows = [{"day": d.day, "triggers": d.triggers} for d in summary.by_day]
    if format == "json":
        return Response(
            content=json.dumps(
                {
                    "days": summary.days,
                    "from_ms": summary.from_ms,
                    "to_ms": summary.to_ms,
                    "total": summary.total,
                    "by_day": rows,
                    "symbols": [s.model_dump() for s in summary.symbols],
                }
            ),
            media_type="application/json",
            headers={"Content-Disposition": "attachment; filename=trigger-summary.json"},
        )
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=["day", "triggers"])
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=trigger-summary.csv"},
    )

@router.get("/v1/triggers/stats", response_model=TriggerStatsOut)
async def get_trigger_stats(
    session_factory: SessionFactory,
    tenant: Tenant,
    days: int = Query(default=7, ge=1, le=90),
    symbol: str | None = Query(default=None, min_length=1, max_length=32),
) -> TriggerStatsOut:
    """Tenant-scoped per-rule trigger counts over a bounded window."""
    now = datetime.now(UTC)
    from_dt = now - timedelta(days=days)
    from_ms = int(from_dt.timestamp() * 1000)
    to_ms = int(now.timestamp() * 1000)
    normalized = symbol.strip().upper() if symbol else None
    async with session_factory() as session:
        stmt = select(AlertTriggerModel).where(
            AlertTriggerModel.tenant_id == tenant.id,
            AlertTriggerModel.triggered_at >= from_dt,
        )
        if normalized:
            stmt = stmt.where(AlertTriggerModel.symbol == normalized)
        stmt = stmt.order_by(AlertTriggerModel.triggered_at.desc()).limit(10000)
        result = await session.execute(stmt)
        rows = list(result.scalars().all())

    class _RuleStat(TypedDict):
        rule_id: str
        triggers: int
        last_triggered_at: datetime | None
        symbols: set[str]

    by_rule: dict[str, _RuleStat] = {}
    for row in rows:
        entry = by_rule.get(row.rule_id)
        if entry is None:
            entry = {
                "rule_id": row.rule_id,
                "triggers": 0,
                "last_triggered_at": row.triggered_at,
                "symbols": set(),
            }
            by_rule[row.rule_id] = entry
        entry["triggers"] = int(entry["triggers"]) + 1
        syms = entry["symbols"]
        assert isinstance(syms, set)
        syms.add(row.symbol)
        last = entry["last_triggered_at"]
        if last is None or row.triggered_at > last:
            entry["last_triggered_at"] = row.triggered_at

    rules = [
        TriggerRuleStatOut(
            rule_id=str(v["rule_id"]),
            triggers=int(v["triggers"]),
            last_triggered_at=v["last_triggered_at"],
            symbols=sorted(v["symbols"]),
        )
        for v in by_rule.values()
    ]
    rules.sort(key=lambda r: (-r.triggers, r.rule_id))
    return TriggerStatsOut(days=days, from_ms=from_ms, to_ms=to_ms, total=len(rows), rules=rules[:100])



@router.get("/v1/triggers/stats/export")
async def export_trigger_stats(
    session_factory: SessionFactory,
    tenant: Tenant,
    days: int = Query(default=7, ge=1, le=90),
    symbol: str | None = Query(default=None, min_length=1, max_length=32),
    format: str = "csv",
) -> Response:
    if format not in ("csv", "json"):
        raise HTTPException(status_code=400, detail="format must be csv or json")
    stats = await get_trigger_stats(session_factory, tenant, days=days, symbol=symbol)
    rows = [
        {
            "rule_id": r.rule_id,
            "triggers": r.triggers,
            "last_triggered_at": (
                r.last_triggered_at.isoformat() if r.last_triggered_at is not None else ""
            ),
            "symbols": " ".join(r.symbols),
        }
        for r in stats.rules
    ]
    if format == "json":
        return Response(
            content=json.dumps(
                {
                    "days": stats.days,
                    "from_ms": stats.from_ms,
                    "to_ms": stats.to_ms,
                    "total": stats.total,
                    "rules": [r.model_dump(mode="json") for r in stats.rules],
                }
            ),
            media_type="application/json",
            headers={"Content-Disposition": "attachment; filename=trigger-stats.json"},
        )
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=["rule_id", "triggers", "last_triggered_at", "symbols"])
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=trigger-stats.csv"},
    )


@router.get("/v1/trigger-markers", response_model=TriggerMarkerReportOut)
async def list_trigger_markers(
    session_factory: SessionFactory,
    tenant: Tenant,
    symbol: str = Query(min_length=1, max_length=32),
    from_ms: int = Query(default=0, ge=0),
    to_ms: int = Query(default=2**63 - 1, gt=0),
    limit: int = Query(default=MAX_MARKERS, ge=1, le=MAX_MARKERS),
) -> TriggerMarkerReportOut:
    """Recent tenant alert triggers for one symbol, for chart markers.

    Markers are returned oldest first and bounded so the chart never draws an
    unbounded overlay; another tenant's triggers are never loaded.
    """
    normalized = symbol.strip().upper()
    if from_ms > to_ms:
        raise HTTPException(status_code=422, detail="from_ms must not be after to_ms")
    async with session_factory() as session:
        rows = await trigger_marker_store.load_trigger_markers(
            session, tenant.id, normalized, from_ms, to_ms, limit
        )
    markers = build_trigger_markers(
        rows, symbol=normalized, from_ms=from_ms, to_ms=to_ms, limit=limit
    )
    return TriggerMarkerReportOut(
        symbol=normalized,
        count=len(markers),
        markers=[AlertTriggerMarkerOut(**marker.__dict__) for marker in markers],
    )


@router.get("/v1/triggers/export")
async def export_triggers(
    session_factory: SessionFactory,
    tenant: Tenant,
    limit: int = 1000,
    format: str = "csv",
) -> Response:
    limit = max(1, min(limit, 10000))
    if format not in ("csv", "json"):
        raise HTTPException(status_code=400, detail="format must be csv or json")
    async with session_factory() as session:
        result = await session.execute(
            select(AlertTriggerModel)
            .where(AlertTriggerModel.tenant_id == tenant.id)
            .order_by(AlertTriggerModel.triggered_at.desc())
            .limit(limit)
        )
        rows = [_trigger_out(trigger).model_dump(mode="json") for trigger in result.scalars().all()]
    if format == "json":
        return Response(content=json.dumps(rows), media_type="application/json")
    output = io.StringIO()
    fieldnames = ["id","rule_id","symbol","comparator","threshold","current_value","triggered_at","acknowledged","interval"]
    writer = csv.DictWriter(output, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return Response(content=output.getvalue(), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=triggers.csv"})


@router.post("/v1/triggers/prune", response_model=PruneTriggersOut)
async def prune_triggers(
    payload: PruneTriggersRequest,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> PruneTriggersOut:
    """Delete the caller's triggers older than the requested age."""
    cutoff = datetime.now(UTC) - timedelta(days=payload.older_than_days)
    async with session_factory() as session:
        result = await session.execute(
            delete(AlertTriggerModel).where(
                AlertTriggerModel.tenant_id == tenant.id,
                AlertTriggerModel.triggered_at < cutoff,
            )
        )
        await session.commit()
        return PruneTriggersOut(deleted=int(getattr(result, "rowcount", 0) or 0))


@router.post("/v1/triggers/ack-all")
async def acknowledge_all_triggers(
    session_factory: SessionFactory,
    tenant: Tenant,
    rule_id: str | None = None,
    symbol: str | None = None,
) -> dict[str, int]:
    """Acknowledge all unacknowledged triggers for the tenant (optionally filtered)."""
    async with session_factory() as session:
        stmt = update(AlertTriggerModel).where(
            AlertTriggerModel.tenant_id == tenant.id,
            AlertTriggerModel.acknowledged.is_(False),
        )
        if rule_id:
            stmt = stmt.where(AlertTriggerModel.rule_id == rule_id)
        if symbol:
            stmt = stmt.where(AlertTriggerModel.symbol == symbol.strip().upper())
        result = await session.execute(stmt.values(acknowledged=True))
        await session.commit()
        return {"acknowledged": int(getattr(result, "rowcount", 0) or 0)}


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


# ---------------------------------------------------------------------------
# HP-7: notification channels, routing, quiet hours and digests
# ---------------------------------------------------------------------------


def _secret_box(request: Request) -> SecretBox:
    return SecretBox(request.app.state.settings.notification_secret_key)


def _channel_out(channel: NotificationChannelModel) -> NotificationChannelOut:
    return NotificationChannelOut(**notification_store.channel_response(channel))


@router.get("/v1/notification-channels", response_model=list[NotificationChannelOut])
async def list_notification_channels(
    request: Request, tenant: Tenant, session_factory: SessionFactory
) -> list[NotificationChannelOut]:
    channels = await notification_store.list_channels(session_factory, tenant.id)
    return [_channel_out(channel) for channel in channels]


@router.post("/v1/notification-channels", response_model=NotificationChannelOut, status_code=201)
async def create_notification_channel(
    payload: NotificationChannelIn,
    request: Request,
    tenant: Tenant,
    session_factory: SessionFactory,
) -> NotificationChannelOut:
    try:
        channel = await notification_store.create_channel(
            session_factory,
            tenant_id=tenant.id,
            name=payload.name,
            kind=payload.kind,
            config=payload.config,
            secret=payload.secret,
            box=_secret_box(request),
        )
    except (NotificationConfigError, SecretBoxError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if payload.enabled:
        return _channel_out(channel)
    updated = await notification_store.update_channel(
        session_factory,
        tenant_id=tenant.id,
        channel_id=channel.id,
        box=_secret_box(request),
        enabled=False,
    )
    assert updated is not None
    return _channel_out(updated)


@router.patch("/v1/notification-channels/{channel_id}", response_model=NotificationChannelOut)
async def update_notification_channel(
    channel_id: str,
    payload: NotificationChannelUpdate,
    request: Request,
    tenant: Tenant,
    session_factory: SessionFactory,
) -> NotificationChannelOut:
    try:
        channel = await notification_store.update_channel(
            session_factory,
            tenant_id=tenant.id,
            channel_id=channel_id,
            box=_secret_box(request),
            name=payload.name,
            enabled=payload.enabled,
            config=payload.config,
            secret=payload.secret,
            clear_secret=payload.clear_secret,
        )
    except (NotificationConfigError, SecretBoxError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if channel is None:
        raise HTTPException(status_code=404, detail="notification channel not found")
    return _channel_out(channel)


@router.delete("/v1/notification-channels/{channel_id}")
async def delete_notification_channel(
    channel_id: str, tenant: Tenant, session_factory: SessionFactory
) -> dict[str, bool]:
    deleted = await notification_store.delete_channel(
        session_factory, tenant.id, channel_id
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="notification channel not found")
    return {"deleted": True}


def _paper_out(view: Any) -> PaperPortfolioOut:
    return PaperPortfolioOut(
        id=view.id,
        tenant_id=view.tenant_id,
        strategy_id=view.strategy_id,
        name=view.name,
        symbol=view.symbol,
        interval=view.interval,
        initial_equity=view.initial_equity,
        cash=view.cash,
        position_size=view.position_size,
        status=view.status,
        mark_price=view.mark_price,
        equity=view.equity,
        unrealized_pnl=view.unrealized_pnl,
        realized_pnl=view.realized_pnl,
        stop_loss_pct=view.stop_loss_pct,
        take_profit_pct=view.take_profit_pct,
        trailing_stop_pct=view.trailing_stop_pct,
        fee_bps=view.fee_bps,
        slippage_bps=view.slippage_bps,
        open_position=(
            PaperPositionOut(
                id=view.open_position.id,
                size=view.open_position.size,
                entry_price=view.open_position.entry_price,
                entry_time_ms=view.open_position.entry_time_ms,
                exit_price=view.open_position.exit_price,
                exit_time_ms=view.open_position.exit_time_ms,
                pnl=view.open_position.pnl,
                status=view.open_position.status,
            )
            if view.open_position
            else None
        ),
        fills=[
            PaperFillOut(
                side=fill.side,
                price=fill.price,
                size=fill.size,
                notional=fill.notional,
                reason=fill.reason,
                fill_time_ms=fill.fill_time_ms,
                fee=fill.fee,
                raw_price=fill.raw_price,
            )
            for fill in view.fills
        ],
    )


def _analytics_out(
    a: Any, portfolio_id: str, benchmark: Any | None = None
) -> PaperAnalyticsOut:
    """Map computed analytics to the wire shape, with an optional benchmark."""
    return PaperAnalyticsOut(
        portfolio_id=portfolio_id,
        initial_equity=a.initial_equity,
        equity=a.equity,
        realized_pnl=a.realized_pnl,
        unrealized_pnl=a.unrealized_pnl,
        total_return_pct=a.total_return_pct,
        closed_trades=a.closed_trades,
        wins=a.wins,
        losses=a.losses,
        win_rate_pct=a.win_rate_pct,
        avg_win=a.avg_win,
        avg_loss=a.avg_loss,
        profit_factor=a.profit_factor,
        expectancy=a.expectancy,
        average_r=a.average_r,
        max_drawdown_pct=a.max_drawdown_pct,
        sharpe=a.sharpe,
        fees_paid=a.fees_paid,
        slippage_paid=a.slippage_paid,
        benchmark_return_pct=benchmark.return_pct if benchmark else None,
        alpha_pct=benchmark.alpha_pct if benchmark else None,
        benchmark_excess_return=benchmark.excess_return if benchmark else None,
        benchmark_curve=[
            PaperEquityPointOut(time_ms=point.time_ms, equity=point.equity)
            for point in (benchmark.curve if benchmark else [])
        ],
        equity_curve=[
            PaperEquityPointOut(time_ms=point.time_ms, equity=point.equity)
            for point in a.equity_curve
        ],
    )


@router.get("/v1/paper-portfolios", response_model=list[PaperPortfolioOut])
async def list_paper_portfolios(
    request: Request, tenant: Tenant
) -> list[PaperPortfolioOut]:
    """Virtual portfolios for the tenant, marked to the newest known close."""
    views = await request.app.state.paper_trader.list_portfolios(tenant.id)
    return [_paper_out(view) for view in views]


@router.get(
    "/v1/paper-portfolios/comparison", response_model=list[PaperAnalyticsOut]
)
async def compare_paper_portfolios(
    request: Request,
    tenant: Tenant,
    ids: str = Query(min_length=1, description="Comma-separated paper portfolio ids"),
) -> list[PaperAnalyticsOut]:
    """Analytics for several paper portfolios, ranked by total return.

    Declared before the ``/{portfolio_id}`` detail route so "comparison" is
    never read as an id. Every id must belong to the caller: one unknown or
    foreign id answers 404 instead of being skipped, so the ranking cannot be
    used to probe another tenant's portfolios.
    """
    portfolio_ids = [part.strip() for part in ids.split(",") if part.strip()]
    if not 2 <= len(portfolio_ids) <= 10:
        raise HTTPException(status_code=422, detail="compare 2 to 10 portfolios")
    views = []
    for portfolio_id in portfolio_ids:
        view = await request.app.state.paper_trader.analytics(
            tenant.id, portfolio_id
        )
        if view is None:
            raise HTTPException(status_code=404, detail="paper portfolio not found")
        views.append(view)
    views.sort(
        key=lambda view: (-view.analytics.total_return_pct, view.portfolio_id)
    )
    return [_analytics_out(view.analytics, view.portfolio_id) for view in views]


@router.get("/v1/paper-fills", response_model=list[PaperFillMarkerOut])
async def list_paper_fills(
    tenant: Tenant,
    session_factory: SessionFactory,
    symbol: str = Query(min_length=1, max_length=32),
    limit: int = Query(default=200, ge=1, le=500),
) -> list[PaperFillMarkerOut]:
    """Recent paper fills for one symbol across the tenant's portfolios.

    The Market Data chart draws them as buy/sell markers, so they come oldest
    first. The tenant filter is on the fills themselves; another tenant's
    portfolio never contributes a marker.
    """
    rows = await list_symbol_fills(
        session_factory, tenant.id, symbol.strip().upper(), limit
    )
    return [
        PaperFillMarkerOut(
            portfolio_id=row.portfolio_id,
            side=row.side,
            price=row.price,
            size=row.size,
            notional=row.notional,
            fill_time_ms=row.fill_time_ms,
        )
        for row in rows
    ]


@router.get("/v1/paper-portfolios/{portfolio_id}", response_model=PaperPortfolioOut)
async def get_paper_portfolio(
    portfolio_id: str, request: Request, tenant: Tenant
) -> PaperPortfolioOut:
    """One portfolio with its open position and recent fills."""
    view = await request.app.state.paper_trader.get_portfolio(tenant.id, portfolio_id)
    if view is None:
        raise HTTPException(status_code=404, detail="paper portfolio not found")
    return _paper_out(view)


@router.get("/v1/paper-portfolios/{portfolio_id}/export")
async def export_paper_portfolio(
    portfolio_id: str,
    request: Request,
    tenant: Tenant,
    fmt: str = Query(default="csv", alias="format"),
) -> Response:
    """Download a paper portfolio's summary, positions, and fills as CSV/JSON."""
    view = await request.app.state.paper_trader.get_portfolio(tenant.id, portfolio_id)
    if view is None:
        raise HTTPException(status_code=404, detail="paper portfolio not found")
    summary = {
        "id": view.id,
        "tenant_id": view.tenant_id,
        "strategy_id": view.strategy_id,
        "symbol": view.symbol,
        "interval": view.interval,
        "status": view.status,
        "initial_equity": view.initial_equity,
        "cash": view.cash,
        "equity": view.equity,
        "mark_price": view.mark_price,
        "unrealized_pnl": view.unrealized_pnl,
        "realized_pnl": view.realized_pnl,
        "position_size": view.position_size,
        "stop_loss_pct": view.stop_loss_pct,
        "take_profit_pct": view.take_profit_pct,
        "trailing_stop_pct": view.trailing_stop_pct,
        "fee_bps": view.fee_bps,
        "slippage_bps": view.slippage_bps,
    }
    positions = []
    if view.open_position:
        positions.append({
            "id": view.open_position.id,
            "status": view.open_position.status,
            "size": view.open_position.size,
            "entry_price": view.open_position.entry_price,
            "entry_time_ms": view.open_position.entry_time_ms,
            "exit_price": view.open_position.exit_price,
            "exit_time_ms": view.open_position.exit_time_ms,
            "pnl": view.open_position.pnl,
        })
    fills = [
        {
            "side": fill.side,
            "price": fill.price,
            "raw_price": fill.raw_price,
            "size": fill.size,
            "notional": fill.notional,
            "fee": fill.fee,
            "reason": fill.reason,
            "fill_time_ms": fill.fill_time_ms,
        }
        for fill in view.fills
    ]
    if fmt == "json":
        return Response(
            content=json.dumps({"summary": summary, "positions": positions, "fills": fills}, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="paper-portfolio-{portfolio_id}.json"'},
        )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["section", "field", "value"])
    for k, v in summary.items():
        writer.writerow(["summary", k, v])
    writer.writerow([])
    writer.writerow(["position_id", "status", "size", "entry_price", "entry_time_ms", "exit_price", "exit_time_ms", "pnl"])
    for p in positions:
        writer.writerow([p["id"], p["status"], p["size"], p["entry_price"], p["entry_time_ms"], p["exit_price"], p["exit_time_ms"], p["pnl"]])
    writer.writerow([])
    writer.writerow(["side", "price", "raw_price", "size", "notional", "fee", "reason", "fill_time_ms"])
    for f in fills:
        writer.writerow([f["side"], f["price"], f["raw_price"], f["size"], f["notional"], f["fee"], f["reason"], f["fill_time_ms"]])
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="paper-portfolio-{portfolio_id}.csv"'},
    )


@router.get("/v1/paper-portfolios/{portfolio_id}/fills/export")
async def export_paper_portfolio_fills(
    portfolio_id: str,
    tenant: Tenant,
    session_factory: SessionFactory,
    fmt: str = Query(default="csv", alias="format"),
) -> Response:
    """Download a paper portfolio's fills as CSV or JSON."""
    async with session_factory() as session:
        portfolio = (
            await session.execute(
                select(PaperPortfolioModel).where(
                    PaperPortfolioModel.id == portfolio_id,
                    PaperPortfolioModel.tenant_id == tenant.id,
                )
            )
        ).scalar_one_or_none()
        if portfolio is None:
            raise HTTPException(status_code=404, detail="paper portfolio not found")
        fills = (
            await session.execute(
                select(PaperFillModel)
                .where(
                    PaperFillModel.portfolio_id == portfolio_id,
                    PaperFillModel.tenant_id == tenant.id,
                )
                .order_by(PaperFillModel.fill_time_ms.asc())
                .limit(10000)
            )
        ).scalars().all()
    rows = [
        {
            "side": fill.side,
            "price": fill.price,
            "raw_price": fill.raw_price,
            "size": fill.size,
            "notional": fill.notional,
            "fee": fill.fee,
            "reason": fill.reason,
            "fill_time_ms": fill.fill_time_ms,
            "portfolio_id": fill.portfolio_id,
        }
        for fill in fills
    ]
    if fmt == "json":
        return Response(
            content=json.dumps({"fills": rows}, indent=2),
            media_type="application/json",
            headers={
                "Content-Disposition": (
                    f'attachment; filename="paper-fills-{portfolio_id}.json"'
                )
            },
        )
    buf = io.StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=[
            "side",
            "price",
            "raw_price",
            "size",
            "notional",
            "fee",
            "reason",
            "fill_time_ms",
            "portfolio_id",
        ],
    )
    writer.writeheader()
    writer.writerows(rows)
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="paper-fills-{portfolio_id}.csv"'
        },
    )


@router.get(
    "/v1/paper-portfolios/{portfolio_id}/analytics",
    response_model=PaperAnalyticsOut,
)
async def paper_portfolio_analytics(
    portfolio_id: str, request: Request, tenant: Tenant
) -> PaperAnalyticsOut:
    """Equity curve, drawdown, win rate, and trade quality for one portfolio."""
    view = await request.app.state.paper_trader.analytics(tenant.id, portfolio_id)
    if view is None:
        raise HTTPException(status_code=404, detail="paper portfolio not found")
    a = view.analytics

    # Buy-and-hold of the same symbol over the portfolio's window, bounded to
    # the last 2,000 candles. It is supplementary: a query-service failure
    # leaves the portfolio's own analytics intact.
    benchmark = None
    to_ms = int(time.time() * 1000)
    interval_ms = INTERVAL_MS.get(view.interval, 60_000)
    from_ms = max(view.created_at_ms, to_ms - 2_000 * interval_ms)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            closes = await fetch_closes(
                client,
                request.app.state.settings,
                tenant_id=tenant.id,
                symbol=view.symbol,
                interval=view.interval,
                from_ms=from_ms,
                to_ms=to_ms,
            )
        benchmark = compute_benchmark(
            initial_equity=a.initial_equity,
            closes=closes,
            equity_curve=a.equity_curve,
            equity=a.equity,
        )
    except (httpx.HTTPError, ValueError):
        benchmark = None

    return _analytics_out(a, view.portfolio_id, benchmark)


@router.get("/v1/paper-portfolios/{portfolio_id}/execution-quality", response_model=ExecutionQualityOut)
async def paper_portfolio_execution_quality(
    portfolio_id: str,
    tenant: Tenant,
    session_factory: SessionFactory,
) -> ExecutionQualityOut:
    async with session_factory() as session:
        portfolio = (
            await session.execute(
                select(PaperPortfolioModel).where(
                    PaperPortfolioModel.id == portfolio_id,
                    PaperPortfolioModel.tenant_id == tenant.id,
                )
            )
        ).scalar_one_or_none()
        if portfolio is None:
            raise HTTPException(status_code=404, detail="paper portfolio not found")
        fills = (
            await session.execute(
                select(PaperFillModel)
                .where(
                    PaperFillModel.portfolio_id == portfolio_id,
                    PaperFillModel.tenant_id == tenant.id,
                )
                .order_by(PaperFillModel.fill_time_ms.asc())
            )
        ).scalars().all()
    report = build_execution_quality(
        [
            FillQualityInput(
                side=fill.side,
                price=fill.price,
                raw_price=fill.raw_price,
                size=fill.size,
                notional=fill.notional,
                fee=fill.fee,
                fill_time_ms=fill.fill_time_ms,
                reason=fill.reason,
            )
            for fill in fills
        ]
    )
    return ExecutionQualityOut(portfolio_id=portfolio_id, **report.__dict__)


@router.get("/v1/paper-portfolios/{portfolio_id}/analytics/export")
async def export_paper_portfolio_analytics(
    portfolio_id: str,
    request: Request,
    tenant: Tenant,
    fmt: str = Query(default="csv", alias="format"),
) -> Response:
    """Download a paper portfolio's analytics summary and equity curve."""
    view = await request.app.state.paper_trader.analytics(tenant.id, portfolio_id)
    if view is None:
        raise HTTPException(status_code=404, detail="paper portfolio not found")
    a = view.analytics
    summary = {
        "portfolio_id": view.portfolio_id,
        "initial_equity": a.initial_equity,
        "equity": a.equity,
        "realized_pnl": a.realized_pnl,
        "unrealized_pnl": a.unrealized_pnl,
        "total_return_pct": a.total_return_pct,
        "closed_trades": a.closed_trades,
        "wins": a.wins,
        "losses": a.losses,
        "win_rate_pct": a.win_rate_pct,
        "avg_win": a.avg_win,
        "avg_loss": a.avg_loss,
        "profit_factor": a.profit_factor,
        "expectancy": a.expectancy,
        "average_r": a.average_r,
        "max_drawdown_pct": a.max_drawdown_pct,
        "sharpe": a.sharpe,
        "fees_paid": a.fees_paid,
        "slippage_paid": a.slippage_paid,
    }
    curve = [
        {"step": i, "equity": p.equity, "realized_pnl": p.realized_pnl}
        for i, p in enumerate(a.equity_curve)
    ]
    if fmt == "json":
        payload = {**summary, "equity_curve": curve}
        return Response(
            content=json.dumps(payload, indent=2),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="paper-analytics-{portfolio_id}.json"'
            },
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["metric", "value"])
    for k, v in summary.items():
        writer.writerow([k, v])
    writer.writerow([])
    writer.writerow(["step", "equity", "realized_pnl"])
    for row in curve:
        writer.writerow([row["step"], row["equity"], row["realized_pnl"]])
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="paper-analytics-{portfolio_id}.csv"'
        },
    )


@router.get("/v1/notification-settings", response_model=NotificationSettingsOut)
async def get_notification_settings(
    tenant: Tenant, session_factory: SessionFactory
) -> NotificationSettingsOut:
    settings = await notification_store.get_settings(session_factory, tenant.id)
    return NotificationSettingsOut(
        tenant_id=settings.tenant_id,
        quiet_hours_enabled=settings.quiet_hours_enabled,
        quiet_start_minute=settings.quiet_start_minute,
        quiet_end_minute=settings.quiet_end_minute,
        timezone=settings.timezone,
        digest_enabled=settings.digest_enabled,
        digest_hour=settings.digest_hour,
    )


@router.put("/v1/notification-settings", response_model=NotificationSettingsOut)
async def put_notification_settings(
    payload: NotificationSettingsIn, tenant: Tenant, session_factory: SessionFactory
) -> NotificationSettingsOut:
    try:
        QuietHours(
            enabled=payload.quiet_hours_enabled,
            start_minute=payload.quiet_start_minute,
            end_minute=payload.quiet_end_minute,
            timezone=payload.timezone,
        )
        DigestSchedule(
            enabled=payload.digest_enabled,
            hour=payload.digest_hour,
            timezone=payload.timezone,
        )
    except NotificationConfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    settings = await notification_store.save_settings(
        session_factory,
        tenant_id=tenant.id,
        **payload.model_dump(),
    )
    return NotificationSettingsOut(tenant_id=settings.tenant_id, **payload.model_dump())


@router.get("/v1/alert-rules/{rule_id}/channels", response_model=RuleChannelsOut)
async def get_rule_channels(
    rule_id: str, tenant: Tenant, session_factory: SessionFactory
) -> RuleChannelsOut:
    channel_ids = await notification_store.channels_for_rule(
        session_factory, tenant.id, rule_id
    )
    return RuleChannelsOut(rule_id=rule_id, channel_ids=channel_ids)


@router.put("/v1/alert-rules/{rule_id}/channels", response_model=RuleChannelsOut)
async def put_rule_channels(
    rule_id: str,
    payload: RuleChannelsIn,
    tenant: Tenant,
    session_factory: SessionFactory,
) -> RuleChannelsOut:
    try:
        channel_ids = await notification_store.set_rule_channels(
            session_factory,
            tenant_id=tenant.id,
            rule_id=rule_id,
            channel_ids=payload.channel_ids,
        )
    except NotificationConfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if channel_ids is None:
        raise HTTPException(status_code=404, detail="alert rule not found")
    return RuleChannelsOut(rule_id=rule_id, channel_ids=channel_ids)


@router.get("/v1/notification-deliveries", response_model=list[DeliveryOut])
async def list_notification_deliveries(
    tenant: Tenant, session_factory: SessionFactory, limit: int = Query(50, ge=1, le=200)
) -> list[DeliveryOut]:
    rows = await notification_store.list_deliveries(
        session_factory, tenant_id=tenant.id, limit=limit
    )
    return [
        DeliveryOut(
            id=row.id,
            rule_id=row.rule_id,
            trigger_id=row.trigger_id,
            channel_id=row.channel_id,
            status=row.status,
            attempts=row.attempts,
            last_error=row.last_error,
            created_at=row.created_at,
            sent_at=row.sent_at,
        )
        for row in rows
    ]


@router.get("/v1/notification-attempts", response_model=list[DeliveryAttemptOut])
async def list_delivery_attempts(
    tenant: Tenant, session_factory: SessionFactory, limit: int = Query(50, ge=1, le=200)
) -> list[DeliveryAttemptOut]:
    rows = await notification_store.list_attempts(
        session_factory, tenant_id=tenant.id, limit=limit
    )
    return [
        DeliveryAttemptOut(
            id=row.id,
            outbox_id=row.outbox_id,
            attempt=row.attempt,
            status=row.status,
            error=row.error,
            attempted_at=row.attempted_at,
        )
        for row in rows
    ]


@router.get("/v1/notification-digests", response_model=list[DigestOut])
async def list_notification_digests(
    tenant: Tenant, session_factory: SessionFactory, limit: int = Query(30, ge=1, le=200)
) -> list[DigestOut]:
    rows = await notification_store.list_digests(
        session_factory, tenant_id=tenant.id, limit=limit
    )
    return [
        DigestOut(
            id=row.id,
            channel_id=row.channel_id,
            digest_date=row.digest_date,
            trigger_count=row.trigger_count,
            status=row.status,
            error=row.error,
            created_at=row.created_at,
            sent_at=row.sent_at,
        )
        for row in rows
    ]


def _derivative_out(row: Any) -> DerivativeSampleOut:
    from app.domain.derivatives import annualized_funding_pct

    return DerivativeSampleOut(
        symbol=row.symbol,
        ts_ms=row.ts_millis,
        funding_rate=row.funding_rate,
        annualized_funding_pct=annualized_funding_pct(row.funding_rate),
        mark_price=row.mark_price,
        open_interest=row.open_interest,
        long_short_ratio=row.long_short_ratio,
        source=row.source,
    )


@router.get("/v1/derivatives", response_model=list[DerivativeSampleOut])
async def list_derivative_samples(
    session_factory: SessionFactory,
    tenant: Tenant,
    symbol: str = Query(min_length=1, max_length=32),
    limit: int = Query(default=100, ge=1, le=500),
    since_ms: int | None = Query(default=None),
) -> list[DerivativeSampleOut]:
    """Funding, open interest and long/short history for one perpetual symbol.

    Samples are exchange-level market data written by the derivatives poller,
    newest last. They are not tenant-ingested, so every tenant sees the same
    series, but the tenant header is still required.
    """
    from app.infra.derivatives_store import list_samples

    async with session_factory() as session:
        rows = await list_samples(session, symbol.strip().upper(), limit, since_ms)
    return [_derivative_out(row) for row in rows]


def _funding_rows(samples: list[Any]) -> list[dict[str, Any]]:
    from app.domain.derivatives import annualized_funding_pct

    return [
        {
            "symbol": sample.symbol,
            "ts_ms": sample.ts_ms,
            "funding_rate": sample.funding_rate,
            "annualized_funding_pct": annualized_funding_pct(sample.funding_rate),
            "mark_price": sample.mark_price,
            "open_interest": sample.open_interest,
            "long_short_ratio": sample.long_short_ratio,
            "source": sample.source,
        }
        for sample in samples
    ]


@router.get("/v1/funding-arbitrage", response_model=list[DerivativeSampleOut])
async def list_funding_arbitrage(
    session_factory: SessionFactory,
    tenant: Tenant,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[DerivativeSampleOut]:
    """Perpetuals ranked by the absolute annualized funding of their newest sample.

    Positive annualized funding is what longs pay shorts (crowded longs: a
    short perpetual or cash-and-carry earns it); negative is the reverse.
    Samples are exchange-level market data written by the derivatives poller,
    so every tenant sees the same ranking, but the tenant header is still
    required.
    """
    from app.domain.derivatives import rank_funding
    from app.infra.derivatives_store import latest_samples

    async with session_factory() as session:
        samples = await latest_samples(session)
    ranked = rank_funding(samples)[:limit]
    return [DerivativeSampleOut(**row) for row in _funding_rows(ranked)]


@router.get("/v1/funding-carry", response_model=FundingCarryOut)
async def get_funding_carry(
    session_factory: SessionFactory,
    tenant: Tenant,
    symbol: str = Query(..., min_length=1, max_length=32),
    hours: int = Query(default=24, ge=1, le=720),
    notional: float = Query(default=10_000.0, gt=0),
    position: str = Query(default="short_perp"),
) -> FundingCarryOut:
    """Project funding carry over a bounded horizon from stored samples.

    Samples are exchange-level market data shared across tenants, but the
    tenant header is still required. Rates are averaged over the newest bounded
    history; no order is placed or simulated beyond the funding payments.
    """
    from app.domain.funding_carry import project
    from app.infra.derivatives_store import list_samples

    async with session_factory() as session:
        samples = await list_samples(session, symbol.strip().upper(), 200)
    try:
        report = project(symbol, samples, hours, notional, position)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return FundingCarryOut(**report.__dict__)


@router.get("/v1/alert-coverage", response_model=AlertCoverageOut)
async def get_alert_coverage(
    session_factory: SessionFactory,
    tenant: Tenant,
    symbols: str = Query(..., min_length=1, description="Comma-separated symbols (max 50)"),
) -> AlertCoverageOut:
    """Per-symbol alert rule coverage, snooze state, and last trigger time."""
    from app.domain.alert_coverage import MAX_SYMBOLS, build
    from app.infra.coverage_store import load_coverage_data

    parts = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    if not parts or len(parts) > MAX_SYMBOLS:
        raise HTTPException(
            status_code=422,
            detail=f"symbols must contain between 1 and {MAX_SYMBOLS} entries",
        )
    now_ms = int(time.time() * 1000)
    async with session_factory() as session:
        rules, triggers = await load_coverage_data(session, tenant.id)
    rows = build(parts, rules, triggers, now_ms)
    return AlertCoverageOut(
        now_ms=now_ms,
        rows=[AlertCoverageRowOut(**row.__dict__) for row in rows],
    )


@router.get("/v1/funding-arbitrage/export")
async def export_funding_arbitrage(
    session_factory: SessionFactory,
    tenant: Tenant,
    limit: int = Query(default=50, ge=1, le=200),
    fmt: str = Query(default="csv", alias="format"),
) -> Response:
    """Download the funding-arbitrage ranking as CSV or JSON."""
    from app.domain.derivatives import rank_funding
    from app.infra.derivatives_store import latest_samples

    async with session_factory() as session:
        samples = await latest_samples(session)
    rows = _funding_rows(rank_funding(samples)[:limit])
    if fmt == "json":
        return Response(
            content=json.dumps(rows, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="funding-arbitrage.json"'},
        )

    fieldnames = [
        "symbol", "ts_ms", "funding_rate", "annualized_funding_pct",
        "mark_price", "open_interest", "long_short_ratio", "source",
    ]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(rows)
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="funding-arbitrage.csv"'},
    )


def _market_digest_out(row: Any) -> MarketDigestOut:
    return MarketDigestOut(
        id=row.id,
        digest_date=row.digest_date,
        status=row.status,
        created_at=row.created_at,
    )


@router.get("/v1/market-digest-settings", response_model=MarketDigestSettingsOut)
async def get_market_digest_settings(
    session_factory: SessionFactory, tenant: Tenant
) -> MarketDigestSettingsOut:
    """The tenant's digest schedule; opt-in until it is saved."""
    row = await market_digest_store.get_settings(session_factory, tenant.id)
    return MarketDigestSettingsOut(
        enabled=row.enabled if row is not None else False,
        hour=row.hour if row is not None else 8,
    )


@router.put("/v1/market-digest-settings", response_model=MarketDigestSettingsOut)
async def put_market_digest_settings(
    body: MarketDigestSettingsIn, session_factory: SessionFactory, tenant: Tenant
) -> MarketDigestSettingsOut:
    """Upsert the schedule; ``enabled`` is the per-tenant opt-out switch."""
    row = await market_digest_store.save_settings(
        session_factory, tenant.id, enabled=body.enabled, hour=body.hour
    )
    return MarketDigestSettingsOut(enabled=row.enabled, hour=row.hour)


@router.get("/v1/market-digests", response_model=list[MarketDigestOut])
async def list_market_digests(
    session_factory: SessionFactory,
    tenant: Tenant,
    limit: int = Query(default=30, ge=1, le=100),
) -> list[MarketDigestOut]:
    rows = await market_digest_store.list_reports(session_factory, tenant.id, limit)
    return [_market_digest_out(row) for row in rows]


@router.get("/v1/market-digests/{report_id}", response_model=MarketDigestDetailOut)
async def get_market_digest(
    report_id: str, session_factory: SessionFactory, tenant: Tenant
) -> MarketDigestDetailOut:
    row = await market_digest_store.get_report(session_factory, tenant.id, report_id)
    if row is None:
        raise HTTPException(status_code=404, detail="market digest not found")
    base = _market_digest_out(row)
    return MarketDigestDetailOut(**base.model_dump(), content=row.content)
