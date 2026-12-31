"""Command API routes.

The routes stay thin: they translate the HTTP request into a command, hand it
to the application service, and map domain errors to status codes.
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any

import httpx
from cryptoscope_shared.tenant import TenantIdentity
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.api.deps import require_idempotency_key, require_tenant
from app.api.schemas import (
    AddPortfolioPositionRequest,
    AlertRuleStatusOut,
    AlertTemplateOut,
    BulkAlertRuleStatusOut,
    BulkAlertRuleStatusRequest,
    BulkDeleteAlertRulesOut,
    BulkDeleteAlertRulesRequest,
    BulkDeleteWatchlistsOut,
    BulkDeleteWatchlistsRequest,
    BulkSnoozeAlertRulesOut,
    BulkSnoozeAlertRulesRequest,
    ChartNoteOut,
    ChartNoteRequest,
    ChartNoteUpdateRequest,
    ChartWorkspaceOut,
    ChartWorkspaceRequest,
    ClosePortfolioPositionRequest,
    CloseReplaySessionRequest,
    CopilotConversationOut,
    CopilotDraftOut,
    CopilotDraftResolutionOut,
    CopilotMessageOut,
    CopilotMessageRequest,
    CopilotReplyOut,
    CopilotUsageDayOut,
    CopilotUsageOut,
    CreateAlertRuleRequest,
    CreateCopilotConversationRequest,
    CreatedResponse,
    CreatePaperPortfolioRequest,
    CreatePortfolioRequest,
    CreatePortfolioSnapshotRequest,
    CreateReplaySessionRequest,
    CreateScreenerScreenRequest,
    CreateShareLinkRequest,
    CreateStrategyRequest,
    CreateWatchlistRequest,
    DashboardLayoutOut,
    DashboardLayoutRequest,
    ImportAlertRulesOut,
    ImportAlertRulesRequest,
    ImportPortfolioPositionsOut,
    ImportPortfolioPositionsRequest,
    ImportWatchlistRequest,
    JournalCountOut,
    JournalInsightsOut,
    MergeWatchlistSymbolsRequest,
    PaperPortfolioOut,
    PortfolioDetailOut,
    PortfolioOut,
    PortfolioPositionOut,
    PortfolioSnapshotOut,
    PublicShareOut,
    RemoveWatchlistSymbolsRequest,
    RenameChartWorkspaceRequest,
    RenameDashboardLayoutRequest,
    RenamePortfolioRequest,
    RenameScreenerScreenRequest,
    RenameWatchlistRequest,
    ReplayFillOut,
    ReplayOrderRequest,
    ReplayPositionOut,
    ReplaySessionDetailOut,
    ReplaySessionOut,
    ScreenerScreenOut,
    ShareLinkOut,
    StrategyOut,
    UpdateAlertRuleStatusRequest,
    UpdatePaperPortfolioRequest,
    UpdatePortfolioPositionRequest,
    UpdateWatchlistRequest,
    WatchlistOut,
)
from app.domain import copilot, watchlist_import
from app.domain import share as share_tokens
from app.domain.commands import (
    AddPortfolioPosition,
    BulkDeleteAlertRules,
    BulkDeleteWatchlists,
    BulkSnoozeAlertRules,
    BulkUpdateAlertRuleStatus,
    ClosePortfolioPosition,
    CloseReplaySession,
    CreateAlertRule,
    CreateChartNote,
    CreateChartWorkspace,
    CreateDashboardLayout,
    CreatePaperPortfolio,
    CreatePortfolio,
    CreateReplaySession,
    CreateScreenerScreen,
    CreateShareLink,
    CreateStrategy,
    CreateWatchlist,
    MergeWatchlistSymbols,
    PlaceReplayOrder,
    RemoveWatchlistSymbols,
    RenameChartWorkspace,
    RenameDashboardLayout,
    RenameScreenerScreen,
    RenameWatchlist,
    UpdateAlertRuleStatus,
    UpdateChartNote,
    UpdateChartWorkspace,
    UpdateDashboardLayout,
    UpdatePortfolio,
    UpdatePortfolioPosition,
    UpdateWatchlist,
)
from app.domain.errors import NotFoundError, RateLimitedError, ValidationError
from app.domain.models import (
    ChartAnalysis,
    ChartNote,
    ChartWorkspace,
    CopilotDraft,
    CopilotMessage,
    DashboardLayout,
    PaperPortfolio,
    Portfolio,
    PortfolioPosition,
    ReplayFill,
    ReplayPosition,
    ReplaySession,
    ShareLink,
    Strategy,
)
from app.domain.service import CommandService
from app.domain.templates import ALERT_TEMPLATES
from app.infra import llm
from app.infra.repository import SqlAlchemyWriteRepository

router = APIRouter(prefix="/v1")


class CandleInput(BaseModel):
    open_time_ms: int
    open: float
    high: float
    low: float
    close: float
    volume: float


class ChartAnalysisRequest(BaseModel):
    chart_id: str = Field(min_length=1, max_length=32)
    symbol: str = Field(min_length=1, max_length=32)
    interval: str = Field(min_length=1, max_length=8)
    candles: list[CandleInput] = Field(min_length=5, max_length=500)
    indicators: dict[str, list[dict[str, float | int | None]]] = Field(default_factory=dict)


class ChartAnalysisOut(BaseModel):
    id: str
    chart_id: str
    symbol: str
    interval: str
    response: str
    created_at: datetime


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """One database session per request, closed when the response is done."""
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        await session.close()


async def get_service(request: Request) -> AsyncIterator[CommandService]:
    """The write service bound to this request's session and publisher."""
    session = request.app.state.session_factory()
    try:
        yield CommandService(
            SqlAlchemyWriteRepository(session), request.app.state.publisher
        )
    finally:
        await session.close()


@router.post("/chart-analyses", response_model=ChartAnalysisOut, status_code=201)
async def create_chart_analysis(
    body: ChartAnalysisRequest,
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ChartAnalysisOut:
    prompt = json.dumps({
        "chart": body.chart_id,
        "symbol": body.symbol,
        "interval": body.interval,
        "candles": [c.model_dump() for c in body.candles],
        "indicators": body.indicators,
    }, separators=(",", ":"))
    analysis = await asyncio.to_thread(llm.analyze, request.app.state.settings, prompt)
    row = ChartAnalysis(
        tenant_id=tenant.id, chart_id=body.chart_id, symbol=body.symbol,
        interval=body.interval, response=analysis,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return ChartAnalysisOut(id=row.id, chart_id=row.chart_id, symbol=row.symbol,
        interval=row.interval, response=row.response, created_at=row.created_at)


@router.get("/chart-analyses", response_model=list[ChartAnalysisOut])
async def list_chart_analyses(
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    session: Annotated[AsyncSession, Depends(get_session)],
    chart_id: str = Query(min_length=1, max_length=32),
    symbol: str = Query(min_length=1, max_length=32),
    interval: str = Query(min_length=1, max_length=8),
) -> list[ChartAnalysisOut]:
    rows = (await session.scalars(select(ChartAnalysis).where(
        ChartAnalysis.tenant_id == tenant.id,
        ChartAnalysis.chart_id == chart_id,
        ChartAnalysis.symbol == symbol,
        ChartAnalysis.interval == interval,
    ).order_by(ChartAnalysis.created_at.desc()).limit(50))).all()
    return [ChartAnalysisOut(id=r.id, chart_id=r.chart_id, symbol=r.symbol,
        interval=r.interval, response=r.response, created_at=r.created_at) for r in rows]


@router.post(
    "/watchlists",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_watchlist(
    body: CreateWatchlistRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    watchlist_id = await service.create_watchlist(
        CreateWatchlist(
            tenant_id=tenant.id,
            idempotency_key=idempotency_key,
            name=body.name,
            symbols=body.symbols,
        )
    )
    return CreatedResponse(id=watchlist_id)


@router.post(
    "/watchlists/import",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def import_watchlist(
    body: ImportWatchlistRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    try:
        name, symbols = watchlist_import.parse(body.content, body.name, body.format)
    except ValueError as exc:
        raise ValidationError(str(exc)) from None
    watchlist_id = await service.create_watchlist(
        CreateWatchlist(
            tenant_id=tenant.id,
            idempotency_key=idempotency_key,
            name=name,
            symbols=symbols,
        )
    )
    return CreatedResponse(id=watchlist_id)


@router.post(
    "/alert-rules",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_alert_rule(
    body: CreateAlertRuleRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    rule_id = await service.create_alert_rule(
        CreateAlertRule(
            tenant_id=tenant.id,
            idempotency_key=idempotency_key,
            symbol=body.symbol,
            symbol_b=body.symbol_b,
            comparator=body.comparator,
            threshold=body.threshold,
            interval=body.interval,
            window_seconds=body.window_seconds,
            cooldown_seconds=body.cooldown_seconds,
            expression=body.expression,
            paper_action=body.paper_action,
            paper_portfolio_id=body.paper_portfolio_id,
        )
    )
    return CreatedResponse(id=rule_id)


@router.post("/alert-rules/import", response_model=ImportAlertRulesOut)
async def import_alert_rules(
    body: ImportAlertRulesRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> ImportAlertRulesOut:
    """Create alert rules from an export-shaped payload.

    Each rule is validated by the normal create path. Replays of the same
    import (same idempotency key and payload) return the original ids.
    """
    import hashlib

    ids: list[str] = []
    seen: set[str] = set()
    for index, rule in enumerate(body.rules):
        fingerprint = hashlib.sha256(
            json.dumps(rule.model_dump(mode="json"), sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()[:16]
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        rule_id = await service.create_alert_rule(
            CreateAlertRule(
                tenant_id=tenant.id,
                idempotency_key=f"{idempotency_key}:{index}:{fingerprint}",
                symbol=rule.symbol,
                symbol_b=rule.symbol_b,
                comparator=rule.comparator,
                threshold=rule.threshold,
                interval=rule.interval,
                window_seconds=rule.window_seconds,
                cooldown_seconds=rule.cooldown_seconds,
                expression=rule.expression,
                paper_action=rule.paper_action,
                paper_portfolio_id=rule.paper_portfolio_id,
            )
        )
        ids.append(rule_id)
    created = len(ids)
    return ImportAlertRulesOut(created=created, skipped=len(body.rules) - created, ids=ids)


@router.get("/alert-templates", response_model=list[AlertTemplateOut])
async def list_alert_templates() -> list[AlertTemplateOut]:
    return [AlertTemplateOut(**template) for template in ALERT_TEMPLATES]


@router.get("/watchlists", response_model=list[WatchlistOut])
async def list_watchlists(
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> list[WatchlistOut]:
    watchlists = await service.list_watchlists(tenant.id)
    return [
        WatchlistOut(
            id=w.id,
            tenant_id=w.tenant_id,
            name=w.name,
            symbols=list(w.symbols),
            created_at=w.created_at,
        )
        for w in watchlists
    ]


@router.get("/watchlists/{watchlist_id}", response_model=WatchlistOut)
async def get_watchlist(
    watchlist_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> WatchlistOut:
    watchlist = await service.get_watchlist(tenant.id, watchlist_id)
    return WatchlistOut(
        id=watchlist.id,
        tenant_id=watchlist.tenant_id,
        name=watchlist.name,
        symbols=list(watchlist.symbols),
        created_at=watchlist.created_at,
    )


@router.get("/watchlists/{watchlist_id}/export")
async def export_watchlist(
    watchlist_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
    fmt: str = Query("csv", alias="format", pattern="^(csv|json)$"),
) -> Response:
    watchlist = await service.get_watchlist(tenant.id, watchlist_id)
    rows = [
        {"symbol": symbol, "watchlist": watchlist.name, "watchlist_id": watchlist.id}
        for symbol in watchlist.symbols
    ]
    if fmt == "json":
        return Response(
            content=json.dumps(
                {
                    "id": watchlist.id,
                    "name": watchlist.name,
                    "symbols": list(watchlist.symbols),
                    "rows": rows,
                },
                indent=2,
            ),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="watchlist-{watchlist.id}.json"'
            },
        )
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=["watchlist_id", "watchlist", "symbol"])
    writer.writeheader()
    writer.writerows(rows)
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="watchlist-{watchlist.id}.csv"'
        },
    )


@router.post(
    "/watchlists/{watchlist_id}/duplicate",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def duplicate_watchlist(
    watchlist_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    new_id = await service.duplicate_watchlist(tenant.id, watchlist_id, idempotency_key)
    return CreatedResponse(id=new_id)


@router.put("/watchlists/{watchlist_id}", response_model=WatchlistOut)
async def update_watchlist(
    watchlist_id: str,
    body: UpdateWatchlistRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> WatchlistOut:
    watchlist = await service.update_watchlist(
        UpdateWatchlist(
            tenant_id=tenant.id,
            watchlist_id=watchlist_id,
            name=body.name,
            symbols=body.symbols,
        )
    )
    return WatchlistOut(
        id=watchlist.id,
        tenant_id=watchlist.tenant_id,
        name=watchlist.name,
        symbols=list(watchlist.symbols),
        created_at=watchlist.created_at,
    )


@router.patch("/watchlists/{watchlist_id}", response_model=WatchlistOut)
async def rename_watchlist(
    watchlist_id: str,
    body: RenameWatchlistRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> WatchlistOut:
    watchlist = await service.rename_watchlist(
        RenameWatchlist(
            tenant_id=tenant.id,
            watchlist_id=watchlist_id,
            name=body.name,
        )
    )
    return WatchlistOut(
        id=watchlist.id,
        tenant_id=watchlist.tenant_id,
        name=watchlist.name,
        symbols=list(watchlist.symbols),
        created_at=watchlist.created_at,
    )


@router.post("/watchlists/{watchlist_id}/symbols", response_model=WatchlistOut)
async def merge_watchlist_symbols(
    watchlist_id: str,
    body: MergeWatchlistSymbolsRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> WatchlistOut:
    watchlist = await service.merge_watchlist_symbols(
        MergeWatchlistSymbols(
            tenant_id=tenant.id,
            watchlist_id=watchlist_id,
            symbols=body.symbols,
        )
    )
    return WatchlistOut(
        id=watchlist.id,
        tenant_id=watchlist.tenant_id,
        name=watchlist.name,
        symbols=list(watchlist.symbols),
        created_at=watchlist.created_at,
    )

@router.post("/watchlists/{watchlist_id}/symbols/remove", response_model=WatchlistOut)
async def remove_watchlist_symbols(
    watchlist_id: str,
    body: RemoveWatchlistSymbolsRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> WatchlistOut:
    watchlist = await service.remove_watchlist_symbols(
        RemoveWatchlistSymbols(
            tenant_id=tenant.id,
            watchlist_id=watchlist_id,
            symbols=body.symbols,
        )
    )
    return WatchlistOut(
        id=watchlist.id,
        tenant_id=watchlist.tenant_id,
        name=watchlist.name,
        symbols=list(watchlist.symbols),
        created_at=watchlist.created_at,
    )


@router.post("/watchlists/bulk-delete", response_model=BulkDeleteWatchlistsOut)
async def bulk_delete_watchlists(
    body: BulkDeleteWatchlistsRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> BulkDeleteWatchlistsOut:
    result = await service.bulk_delete_watchlists(
        BulkDeleteWatchlists(
            tenant_id=tenant.id,
            watchlist_ids=body.watchlist_ids,
        )
    )
    return BulkDeleteWatchlistsOut(**result)


@router.delete("/watchlists/{watchlist_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_watchlist(
    watchlist_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> None:
    await service.delete_watchlist(tenant.id, watchlist_id)


@router.post("/alert-rules/bulk-status", response_model=BulkAlertRuleStatusOut)
async def bulk_update_alert_rule_status(
    body: BulkAlertRuleStatusRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> BulkAlertRuleStatusOut:
    result = await service.bulk_set_alert_rule_status(
        BulkUpdateAlertRuleStatus(
            tenant_id=tenant.id,
            rule_ids=body.rule_ids,
            status=body.status,
        )
    )
    return BulkAlertRuleStatusOut(**result)


@router.post("/alert-rules/bulk-snooze", response_model=BulkSnoozeAlertRulesOut)
async def bulk_snooze_alert_rules(
    body: BulkSnoozeAlertRulesRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> BulkSnoozeAlertRulesOut:
    result = await service.bulk_snooze_alert_rules(
        BulkSnoozeAlertRules(
            tenant_id=tenant.id,
            rule_ids=body.rule_ids,
            snooze_seconds=body.snooze_seconds,
        )
    )
    return BulkSnoozeAlertRulesOut(**result)

@router.post("/alert-rules/bulk-delete", response_model=BulkDeleteAlertRulesOut)
async def bulk_delete_alert_rules(
    body: BulkDeleteAlertRulesRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> BulkDeleteAlertRulesOut:
    result = await service.bulk_delete_alert_rules(
        BulkDeleteAlertRules(
            tenant_id=tenant.id,
            rule_ids=body.rule_ids,
        )
    )
    return BulkDeleteAlertRulesOut(**result)


@router.delete("/alert-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_alert_rule(
    rule_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> None:
    await service.delete_alert_rule(tenant.id, rule_id)


@router.patch("/alert-rules/{rule_id}", response_model=AlertRuleStatusOut)
async def update_alert_rule_status(
    rule_id: str,
    body: UpdateAlertRuleStatusRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> AlertRuleStatusOut:
    rule = await service.set_alert_rule_status(
        UpdateAlertRuleStatus(
            tenant_id=tenant.id,
            rule_id=rule_id,
            status=body.status,
            snooze_seconds=body.snooze_seconds,
        )
    )
    return AlertRuleStatusOut(id=rule.id, status=rule.status, snoozed_until=rule.snoozed_until)


@router.post(
    "/alert-rules/{rule_id}/duplicate",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def duplicate_alert_rule(
    rule_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    new_id = await service.duplicate_alert_rule(tenant.id, rule_id, idempotency_key)
    return CreatedResponse(id=new_id)


def _strategy_out(strategy: Strategy) -> StrategyOut:
    return StrategyOut(
        id=strategy.id,
        name=strategy.name,
        symbol=strategy.symbol,
        interval=strategy.interval,
        entry_expression=strategy.entry_expression,
        exit_expression=strategy.exit_expression,
        position_size=strategy.position_size,
        enabled=strategy.enabled,
        created_at=strategy.created_at,
    )


@router.post(
    "/strategies",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_strategy(
    body: CreateStrategyRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    strategy_id = await service.create_strategy(
        CreateStrategy(
            tenant_id=tenant.id,
            idempotency_key=idempotency_key,
            name=body.name,
            symbol=body.symbol,
            interval=body.interval,
            entry_expression=body.entry_expression,
            exit_expression=body.exit_expression,
            position_size=body.position_size,
        )
    )
    return CreatedResponse(id=strategy_id)


@router.get("/strategies", response_model=list[StrategyOut])
async def list_strategies(
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> list[StrategyOut]:
    strategies = await service.list_strategies(tenant.id)
    return [_strategy_out(strategy) for strategy in strategies]


@router.get("/strategies/{strategy_id}", response_model=StrategyOut)
async def get_strategy(
    strategy_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> StrategyOut:
    return _strategy_out(await service.get_strategy(tenant.id, strategy_id))


@router.delete("/strategies/{strategy_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_strategy(
    strategy_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> None:
    await service.delete_strategy(tenant.id, strategy_id)


def _paper_portfolio_out(portfolio: PaperPortfolio) -> PaperPortfolioOut:
    return PaperPortfolioOut(
        id=portfolio.id,
        tenant_id=portfolio.tenant_id,
        strategy_id=portfolio.strategy_id,
        name=portfolio.name,
        symbol=portfolio.symbol,
        interval=portfolio.interval,
        initial_equity=portfolio.initial_equity,
        cash=portfolio.cash,
        position_size=portfolio.position_size,
        status=portfolio.status,
        last_open_time_ms=portfolio.last_open_time_ms,
        stop_loss_pct=portfolio.stop_loss_pct,
        take_profit_pct=portfolio.take_profit_pct,
        trailing_stop_pct=portfolio.trailing_stop_pct,
        fee_bps=portfolio.fee_bps,
        slippage_bps=portfolio.slippage_bps,
        created_at=portfolio.created_at,
        updated_at=portfolio.updated_at,
    )


@router.post(
    "/paper-portfolios",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_paper_portfolio(
    body: CreatePaperPortfolioRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    portfolio_id = await service.create_paper_portfolio(
        CreatePaperPortfolio(
            tenant_id=tenant.id,
            idempotency_key=idempotency_key,
            strategy_id=body.strategy_id,
            initial_equity=body.initial_equity,
            stop_loss_pct=body.stop_loss_pct,
            take_profit_pct=body.take_profit_pct,
            trailing_stop_pct=body.trailing_stop_pct,
            fee_bps=body.fee_bps,
            slippage_bps=body.slippage_bps,
        )
    )
    return CreatedResponse(id=portfolio_id)


@router.patch("/paper-portfolios/{portfolio_id}", response_model=PaperPortfolioOut)
async def update_paper_portfolio(
    portfolio_id: str,
    body: UpdatePaperPortfolioRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> PaperPortfolioOut:
    return _paper_portfolio_out(
        await service.update_paper_portfolio(tenant.id, portfolio_id, body.name)
    )


@router.post("/paper-portfolios/{portfolio_id}/stop", response_model=PaperPortfolioOut)
async def stop_paper_portfolio(
    portfolio_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> PaperPortfolioOut:
    return _paper_portfolio_out(
        await service.stop_paper_portfolio(tenant.id, portfolio_id)
    )


@router.post("/paper-portfolios/{portfolio_id}/reset", response_model=PaperPortfolioOut)
async def reset_paper_portfolio(
    portfolio_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> PaperPortfolioOut:
    return _paper_portfolio_out(
        await service.reset_paper_portfolio(tenant.id, portfolio_id)
    )


@router.post(
    "/paper-portfolios/{portfolio_id}/duplicate",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def duplicate_paper_portfolio(
    portfolio_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    new_id = await service.duplicate_paper_portfolio(tenant.id, portfolio_id, idempotency_key)
    return CreatedResponse(id=new_id)


@router.delete("/paper-portfolios/{portfolio_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_paper_portfolio(
    portfolio_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> None:
    await service.delete_paper_portfolio(tenant.id, portfolio_id)


@router.post(
    "/screener-screens",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_screener_screen(
    body: CreateScreenerScreenRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    """Save a named screener filter set for the caller's tenant."""
    screen_id = await service.create_screener_screen(
        CreateScreenerScreen(
            tenant_id=tenant.id,
            idempotency_key=idempotency_key,
            name=body.name,
            filters=body.filters,
        )
    )
    return CreatedResponse(id=screen_id)


def _screener_screen_out(screen) -> ScreenerScreenOut:
    return ScreenerScreenOut(
        id=screen.id,
        tenant_id=screen.tenant_id,
        name=screen.name,
        filters=screen.filters,
        created_at=screen.created_at,
    )


@router.get("/screener-screens", response_model=list[ScreenerScreenOut])
async def list_screener_screens(
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> list[ScreenerScreenOut]:
    return [_screener_screen_out(screen) for screen in await service.list_screener_screens(tenant.id)]


@router.patch("/screener-screens/{screen_id}", response_model=ScreenerScreenOut)
async def rename_screener_screen(
    screen_id: str,
    body: RenameScreenerScreenRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> ScreenerScreenOut:
    screen = await service.rename_screener_screen(
        RenameScreenerScreen(tenant_id=tenant.id, screen_id=screen_id, name=body.name)
    )
    return _screener_screen_out(screen)


@router.delete("/screener-screens/{screen_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_screener_screen(
    screen_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> None:
    await service.delete_screener_screen(tenant.id, screen_id)


@router.post(
    "/screener-screens/{screen_id}/duplicate",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def duplicate_screener_screen(
    screen_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    new_id = await service.duplicate_screener_screen(tenant.id, screen_id, idempotency_key)
    return CreatedResponse(id=new_id)


def _replay_session_out(session: ReplaySession) -> ReplaySessionOut:
    return ReplaySessionOut(
        id=session.id,
        tenant_id=session.tenant_id,
        symbol=session.symbol,
        interval=session.interval,
        initial_equity=session.initial_equity,
        cash=session.cash,
        realized_pnl=session.realized_pnl,
        status=session.status,
        last_price=session.last_price,
        last_time_ms=session.last_time_ms,
        fee_bps=session.fee_bps,
        slippage_bps=session.slippage_bps,
        created_at=session.created_at,
        updated_at=session.updated_at,
    )


def _replay_position_out(position: ReplayPosition) -> ReplayPositionOut:
    return ReplayPositionOut(
        id=position.id,
        session_id=position.session_id,
        symbol=position.symbol,
        size=position.size,
        entry_price=position.entry_price,
        entry_time_ms=position.entry_time_ms,
        exit_price=position.exit_price,
        exit_time_ms=position.exit_time_ms,
        pnl=position.pnl,
        status=position.status,
    )


def _replay_fill_out(fill: ReplayFill) -> ReplayFillOut:
    return ReplayFillOut(
        side=fill.side,
        price=fill.price,
        raw_price=fill.raw_price,
        size=fill.size,
        notional=fill.notional,
        fee=fill.fee,
        reason=fill.reason,
        fill_time_ms=fill.fill_time_ms,
    )


async def _replay_detail(
    service: CommandService, tenant_id: str, session: ReplaySession
) -> ReplaySessionDetailOut:
    """Compose a session with its open position, recent fills, and marks."""
    position = await service.get_open_replay_position(tenant_id, session.id)
    fills = await service.list_replay_fills(tenant_id, session.id)
    marked = position.size * session.last_price if position is not None else 0.0
    unrealized = (
        (session.last_price - position.entry_price) * position.size
        if position is not None
        else 0.0
    )
    return ReplaySessionDetailOut(
        **_replay_session_out(session).model_dump(),
        equity=session.cash + marked,
        unrealized_pnl=unrealized,
        open_position=_replay_position_out(position) if position is not None else None,
        fills=[_replay_fill_out(fill) for fill in fills],
    )


@router.post(
    "/replay-sessions",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_replay_session(
    body: CreateReplaySessionRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    session_id = await service.create_replay_session(
        CreateReplaySession(
            tenant_id=tenant.id,
            idempotency_key=idempotency_key,
            symbol=body.symbol,
            interval=body.interval,
            initial_equity=body.initial_equity,
            fee_bps=body.fee_bps,
            slippage_bps=body.slippage_bps,
        )
    )
    return CreatedResponse(id=session_id)


@router.get("/replay-sessions", response_model=list[ReplaySessionOut])
async def list_replay_sessions(
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> list[ReplaySessionOut]:
    sessions = await service.list_replay_sessions(tenant.id)
    return [_replay_session_out(session) for session in sessions]


@router.get(
    "/replay-sessions/{session_id}", response_model=ReplaySessionDetailOut
)
async def get_replay_session(
    session_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> ReplaySessionDetailOut:
    session = await service.get_replay_session(tenant.id, session_id)
    return await _replay_detail(service, tenant.id, session)


@router.delete(
    "/replay-sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_replay_session(
    session_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> None:
    await service.delete_replay_session(tenant.id, session_id)


@router.post(
    "/replay-sessions/{session_id}/orders",
    response_model=ReplaySessionDetailOut,
)
async def place_replay_order(
    session_id: str,
    body: ReplayOrderRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> ReplaySessionDetailOut:
    session = await service.place_replay_order(
        PlaceReplayOrder(
            tenant_id=tenant.id,
            session_id=session_id,
            side=body.side,
            price=body.price,
            time_ms=body.time_ms,
            size=body.size,
        )
    )
    return await _replay_detail(service, tenant.id, session)


@router.post(
    "/replay-sessions/{session_id}/close",
    response_model=ReplaySessionDetailOut,
)
async def close_replay_session(
    session_id: str,
    body: CloseReplaySessionRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> ReplaySessionDetailOut:
    session = await service.close_replay_session(
        CloseReplaySession(
            tenant_id=tenant.id,
            session_id=session_id,
            price=body.price,
            time_ms=body.time_ms,
        )
    )
    return await _replay_detail(service, tenant.id, session)


def _workspace_out(workspace: ChartWorkspace) -> ChartWorkspaceOut:
    return ChartWorkspaceOut(
        id=workspace.id,
        tenant_id=workspace.tenant_id,
        name=workspace.name,
        symbol=workspace.symbol,
        interval=workspace.interval,
        indicators=list(workspace.indicators),
        created_at=workspace.created_at,
        updated_at=workspace.updated_at,
    )


@router.post(
    "/chart-workspaces",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_chart_workspace(
    body: ChartWorkspaceRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    workspace_id = await service.create_chart_workspace(
        CreateChartWorkspace(
            tenant_id=tenant.id,
            idempotency_key=idempotency_key,
            name=body.name,
            symbol=body.symbol,
            interval=body.interval,
            indicators=body.indicators,
        )
    )
    return CreatedResponse(id=workspace_id)


@router.get("/chart-workspaces", response_model=list[ChartWorkspaceOut])
async def list_chart_workspaces(
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> list[ChartWorkspaceOut]:
    workspaces = await service.list_chart_workspaces(tenant.id)
    return [_workspace_out(workspace) for workspace in workspaces]


@router.get("/chart-workspaces/{workspace_id}", response_model=ChartWorkspaceOut)
async def get_chart_workspace(
    workspace_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> ChartWorkspaceOut:
    return _workspace_out(await service.get_chart_workspace(tenant.id, workspace_id))


@router.put("/chart-workspaces/{workspace_id}", response_model=ChartWorkspaceOut)
async def update_chart_workspace(
    workspace_id: str,
    body: ChartWorkspaceRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> ChartWorkspaceOut:
    workspace = await service.update_chart_workspace(
        UpdateChartWorkspace(
            tenant_id=tenant.id,
            workspace_id=workspace_id,
            name=body.name,
            symbol=body.symbol,
            interval=body.interval,
            indicators=body.indicators,
        )
    )
    return _workspace_out(workspace)


@router.patch("/chart-workspaces/{workspace_id}", response_model=ChartWorkspaceOut)
async def rename_chart_workspace(
    workspace_id: str,
    body: RenameChartWorkspaceRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> ChartWorkspaceOut:
    workspace = await service.rename_chart_workspace(
        RenameChartWorkspace(tenant_id=tenant.id, workspace_id=workspace_id, name=body.name)
    )
    return _workspace_out(workspace)


@router.post(
    "/chart-workspaces/{workspace_id}/duplicate",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def duplicate_chart_workspace(
    workspace_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    new_id = await service.duplicate_chart_workspace(tenant.id, workspace_id, idempotency_key)
    return CreatedResponse(id=new_id)


@router.delete(
    "/chart-workspaces/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_chart_workspace(
    workspace_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> None:
    await service.delete_chart_workspace(tenant.id, workspace_id)


def _dashboard_layout_out(layout: DashboardLayout) -> DashboardLayoutOut:
    return DashboardLayoutOut(
        id=layout.id,
        tenant_id=layout.tenant_id,
        name=layout.name,
        symbol=layout.symbol,
        interval=layout.interval,
        widgets=list(layout.widgets),
        created_at=layout.created_at,
        updated_at=layout.updated_at,
    )


@router.post(
    "/dashboards",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_dashboard_layout(
    body: DashboardLayoutRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    layout_id = await service.create_dashboard_layout(
        CreateDashboardLayout(
            tenant_id=tenant.id,
            idempotency_key=idempotency_key,
            name=body.name,
            symbol=body.symbol,
            interval=body.interval,
            widgets=body.widgets,
        )
    )
    return CreatedResponse(id=layout_id)


@router.get("/dashboards", response_model=list[DashboardLayoutOut])
async def list_dashboard_layouts(
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> list[DashboardLayoutOut]:
    layouts = await service.list_dashboard_layouts(tenant.id)
    return [_dashboard_layout_out(layout) for layout in layouts]


@router.get("/dashboards/{layout_id}", response_model=DashboardLayoutOut)
async def get_dashboard_layout(
    layout_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> DashboardLayoutOut:
    return _dashboard_layout_out(await service.get_dashboard_layout(tenant.id, layout_id))


@router.put("/dashboards/{layout_id}", response_model=DashboardLayoutOut)
async def update_dashboard_layout(
    layout_id: str,
    body: DashboardLayoutRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> DashboardLayoutOut:
    layout = await service.update_dashboard_layout(
        UpdateDashboardLayout(
            tenant_id=tenant.id,
            layout_id=layout_id,
            name=body.name,
            symbol=body.symbol,
            interval=body.interval,
            widgets=body.widgets,
        )
    )
    return _dashboard_layout_out(layout)

@router.patch("/dashboards/{layout_id}", response_model=DashboardLayoutOut)
async def rename_dashboard_layout(
    layout_id: str,
    body: RenameDashboardLayoutRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> DashboardLayoutOut:
    layout = await service.rename_dashboard_layout(
        RenameDashboardLayout(tenant_id=tenant.id, layout_id=layout_id, name=body.name)
    )
    return _dashboard_layout_out(layout)


@router.post(
    "/dashboards/{layout_id}/duplicate",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def duplicate_dashboard_layout(
    layout_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    new_id = await service.duplicate_dashboard_layout(tenant.id, layout_id, idempotency_key)
    return CreatedResponse(id=new_id)


@router.delete("/dashboards/{layout_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_dashboard_layout(
    layout_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> None:
    await service.delete_dashboard_layout(tenant.id, layout_id)


def _note_out(note: ChartNote) -> ChartNoteOut:
    return ChartNoteOut(
        id=note.id,
        tenant_id=note.tenant_id,
        symbol=note.symbol,
        interval=note.interval,
        open_time_ms=note.open_time_ms,
        price=note.price,
        note=note.note,
        tag=note.tag,
        created_at=note.created_at,
        updated_at=note.updated_at,
    )


@router.post(
    "/chart-notes",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_chart_note(
    body: ChartNoteRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    note_id = await service.create_chart_note(
        CreateChartNote(
            tenant_id=tenant.id,
            idempotency_key=idempotency_key,
            symbol=body.symbol,
            interval=body.interval,
            open_time_ms=body.open_time_ms,
            price=body.price,
            note=body.note,
            tag=body.tag,
        )
    )
    return CreatedResponse(id=note_id)


@router.get("/chart-notes", response_model=list[ChartNoteOut])
async def list_chart_notes(
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
    symbol: str | None = Query(default=None),
    interval: str | None = Query(default=None),
    tag: str | None = Query(default=None),
) -> list[ChartNoteOut]:
    notes = await service.list_chart_notes(tenant.id, symbol, interval, tag)
    return [_note_out(note) for note in notes]


@router.get("/chart-notes/export")
async def export_chart_notes(
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
    symbol: str | None = Query(default=None),
    interval: str | None = Query(default=None),
    tag: str | None = Query(default=None),
    format: str = Query(default="csv", pattern="^(csv|json)$"),
) -> Response:
    notes = await service.list_chart_notes(tenant.id, symbol, interval, tag)
    rows = [_note_out(note).model_dump(mode="json") for note in notes]
    if format == "json":
        return Response(content=json.dumps(rows), media_type="application/json")
    output = io.StringIO()
    fieldnames = ["id","symbol","interval","open_time_ms","price","note","tag","created_at","updated_at"]
    writer = csv.DictWriter(output, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return Response(content=output.getvalue(), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=chart-notes.csv"})


@router.get("/journal-insights", response_model=JournalInsightsOut)
async def get_journal_insights(
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> JournalInsightsOut:
    """Aggregate the caller's chart notes into journal statistics."""
    insights = await service.journal_insights(tenant.id)
    return JournalInsightsOut(
        total=insights.total,
        tagged=insights.tagged,
        untagged=insights.untagged,
        tags=[JournalCountOut(key=count.key, count=count.count) for count in insights.tags],
        symbols=[
            JournalCountOut(key=count.key, count=count.count)
            for count in insights.symbols
        ],
        hours=list(insights.hours),
        weekdays=list(insights.weekdays),
        avg_note_length=insights.avg_note_length,
        shortest_note_length=insights.shortest_note_length,
        longest_note_length=insights.longest_note_length,
        first_anchor_ms=insights.first_anchor_ms,
        last_anchor_ms=insights.last_anchor_ms,
    )


@router.get("/chart-notes/{note_id}", response_model=ChartNoteOut)
async def get_chart_note(
    note_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> ChartNoteOut:
    return _note_out(await service.get_chart_note(tenant.id, note_id))


@router.put("/chart-notes/{note_id}", response_model=ChartNoteOut)
async def update_chart_note(
    note_id: str,
    body: ChartNoteUpdateRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> ChartNoteOut:
    note = await service.update_chart_note(
        UpdateChartNote(
            tenant_id=tenant.id,
            note_id=note_id,
            note=body.note,
            tag=body.tag,
        )
    )
    return _note_out(note)


@router.delete("/chart-notes/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_chart_note(
    note_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> None:
    await service.delete_chart_note(tenant.id, note_id)


def _copilot_message_out(message: CopilotMessage) -> CopilotMessageOut:
    return CopilotMessageOut(
        id=message.id,
        role=message.role,
        content=message.content,
        tool=message.tool,
        created_at=message.created_at,
    )


def _copilot_draft_out(draft: CopilotDraft) -> CopilotDraftOut:
    return CopilotDraftOut(
        id=draft.id,
        conversation_id=draft.conversation_id,
        kind=draft.kind,
        payload=draft.payload,
        status=draft.status,
        summary=copilot.draft_summary_for(draft.kind, draft.payload or {}),
        created_at=draft.created_at,
        updated_at=draft.updated_at,
    )


async def _execute_copilot_tool(
    settings: Any, tenant_id: str, call: copilot.ToolCall
) -> tuple[dict[str, Any], str]:
    """Run one read-only tool against query-service and summarize the result.

    A failed tool is reported to the model as context instead of failing the
    chat: the answer can still say what it could not check.
    """
    path, params = copilot.tool_path(call)
    meta: dict[str, Any] = {"tool": call.tool, "path": path, "params": params}
    headers = {"X-Tenant-Id": tenant_id}
    if settings.internal_auth_token:
        headers["X-Internal-Auth"] = settings.internal_auth_token
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                settings.query_service_url.rstrip("/") + path,
                params=params,
                headers=headers,
            )
            response.raise_for_status()
            payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        return meta, f"The {call.tool} tool failed: {exc.__class__.__name__}."

    if isinstance(payload, dict) and "candles" in payload and call.tool == "candles":
        payload = payload["candles"]
    return meta, copilot.summarize(call.tool, payload)


@router.post(
    "/copilot/conversations",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_copilot_conversation(
    body: CreateCopilotConversationRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    conversation_id = await service.create_copilot_conversation(tenant.id, body.title)
    return CreatedResponse(id=conversation_id)


@router.get("/copilot/conversations", response_model=list[CopilotConversationOut])
async def list_copilot_conversations(
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> list[CopilotConversationOut]:
    conversations = await service.list_copilot_conversations(tenant.id)
    return [
        CopilotConversationOut(
            id=conversation.id,
            title=conversation.title,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
        )
        for conversation in conversations
    ]


@router.get(
    "/copilot/conversations/{conversation_id}/messages",
    response_model=list[CopilotMessageOut],
)
async def list_copilot_messages(
    conversation_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> list[CopilotMessageOut]:
    messages = await service.list_copilot_messages(tenant.id, conversation_id)
    return [_copilot_message_out(message) for message in messages]


@router.get("/copilot/usage", response_model=CopilotUsageOut)
async def get_copilot_usage(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
    days: int = Query(default=30, ge=1, le=90),
) -> CopilotUsageOut:
    """Tenant-scoped daily copilot token/cost usage and today's budget."""
    settings = request.app.state.settings
    report = await service.copilot_usage(
        tenant.id,
        days,
        token_limit=settings.llm_daily_token_limit,
        cost_limit_usd=settings.llm_daily_cost_limit_usd,
    )
    return CopilotUsageOut(
        days=report.days,
        start_day=report.start_day,
        end_day=report.end_day,
        daily=[
            CopilotUsageDayOut(day=day.day, tokens=day.tokens, cost_usd=day.cost_usd)
            for day in report.daily
        ],
        total_tokens=report.total_tokens,
        total_cost_usd=report.total_cost_usd,
        active_days=report.active_days,
        today_tokens=report.today_tokens,
        today_cost_usd=report.today_cost_usd,
        token_limit=report.token_limit,
        cost_limit_usd=report.cost_limit_usd,
        tokens_remaining=report.tokens_remaining,
        cost_remaining_usd=report.cost_remaining_usd,
    )


async def _copilot_llm(
    settings: Any,
    service: CommandService,
    tenant_id: str,
    prompt: str,
    system: str,
) -> str:
    """One budgeted model call: refuse overspend, then record the estimate.

    The projection is the prompt plus the provider's output cap, so a call
    that would cross the tenant's daily cap is rejected before it is sent.
    The recorded figure is the prompt plus the actual reply.
    """
    projected = copilot.estimate_tokens(system, prompt) + settings.llm_max_tokens
    await service.check_llm_budget(
        tenant_id,
        projected_tokens=projected,
        projected_cost_usd=copilot.estimate_cost_usd(
            projected, settings.llm_cost_per_1k_tokens
        ),
        token_limit=settings.llm_daily_token_limit,
        cost_limit_usd=settings.llm_daily_cost_limit_usd,
    )
    reply = await run_in_threadpool(llm.analyze, settings, prompt, system=system)
    used = copilot.estimate_tokens(system, prompt, reply)
    await service.record_llm_usage(
        tenant_id,
        tokens=used,
        cost_usd=copilot.estimate_cost_usd(used, settings.llm_cost_per_1k_tokens),
    )
    return reply


async def _copilot_turn(
    settings: Any,
    service: CommandService,
    tenant_id: str,
    conversation_id: str,
    question: str,
) -> AsyncIterator[dict[str, Any]]:
    """The events of one turn, shared by the JSON and SSE transports.

    A draft tool only persists a proposal; it never runs the write. The
    confirmation route is the sole place a draft becomes a real change.
    """
    yield {"type": "status", "stage": "planning"}
    plan = await _copilot_llm(
        settings,
        service,
        tenant_id,
        copilot.planning_prompt(question),
        copilot.PLANNING_SYSTEM,
    )
    call = copilot.parse_tool_request(plan) or copilot.fallback_tool(question)

    tool_meta: dict[str, Any] | None = None
    context: str | None = None
    draft: CopilotDraft | None = None
    if call is not None and call.tool in copilot.DRAFT_TOOL_NAMES:
        if copilot.draft_payload(call) is not None:
            draft = await service.add_copilot_draft(
                tenant_id, conversation_id, call
            )
            yield {"type": "draft", "draft": _copilot_draft_out(draft)}
        context = copilot.draft_summary(call)
    elif call is not None:
        yield {"type": "status", "stage": "tool"}
        tool_meta, context = await _execute_copilot_tool(settings, tenant_id, call)
        yield {"type": "tool", "tool": tool_meta}

    yield {"type": "status", "stage": "answering"}
    if draft is not None:
        # Deterministic text: no model output decides whether a write happens.
        answer = (
            "Draft ready: "
            f"{copilot.draft_summary_for(draft.kind, draft.payload)}. "
            "Nothing is written until you confirm it."
        )
    else:
        answer = await _copilot_llm(
            settings,
            service,
            tenant_id,
            copilot.answer_prompt(question, call, context),
            copilot.ANSWER_SYSTEM,
        )

    tool_record: dict[str, Any] = dict(tool_meta) if tool_meta else {}
    if draft is not None:
        tool_record["draft_id"] = draft.id
    message = await service.append_copilot_message(
        tenant_id,
        conversation_id,
        "assistant",
        answer,
        tool=tool_record or None,
    )
    yield {"type": "answer", "text": answer}
    yield {
        "type": "done",
        "message": _copilot_message_out(message),
        "tool": tool_meta,
        "draft": _copilot_draft_out(draft) if draft is not None else None,
    }


def _json_default(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"{type(value).__name__} is not JSON serializable")


async def _copilot_sse(
    settings: Any,
    service: CommandService,
    tenant_id: str,
    conversation_id: str,
    question: str,
) -> AsyncIterator[str]:
    """Serialize turn events as data-only SSE frames.

    Errors after the response starts cannot reach FastAPI's exception
    handlers, so known failures become an ``error`` frame the client renders.
    """
    try:
        async for event in _copilot_turn(
            settings, service, tenant_id, conversation_id, question
        ):
            yield f"data: {json.dumps(event, default=_json_default)}\n\n"
    except HTTPException as exc:
        yield f"data: {json.dumps({'type': 'error', 'detail': str(exc.detail)})}\n\n"
    except (NotFoundError, RateLimitedError, ValidationError) as exc:
        yield f"data: {json.dumps({'type': 'error', 'detail': str(exc)})}\n\n"


@router.post(
    "/copilot/conversations/{conversation_id}/messages",
    response_model=CopilotReplyOut,
)
async def post_copilot_message(
    conversation_id: str,
    body: CopilotMessageRequest,
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CopilotReplyOut | StreamingResponse:
    """One copilot turn: plan a tool, run it, answer, and persist both sides.

    Planning is a model call that returns a JSON tool request; a malformed
    reply falls back to keyword intent so an obvious question still reads real
    data. An ``Accept: text/event-stream`` client receives the same events as
    SSE frames (status, tool, draft, answer, done); everyone else gets the
    final reply as JSON. A draft tool only records a proposal for the confirm
    route to execute.
    """
    settings = request.app.state.settings
    question = body.content.strip()
    await service.append_copilot_message(tenant.id, conversation_id, "user", question)

    if "text/event-stream" in request.headers.get("accept", ""):
        return StreamingResponse(
            _copilot_sse(settings, service, tenant.id, conversation_id, question),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # The JSON transport drains the same event stream, so both paths answer,
    # persist, and budget identically.
    done: dict[str, Any] | None = None
    async for event in _copilot_turn(
        settings, service, tenant.id, conversation_id, question
    ):
        if event["type"] == "done":
            done = event
    if done is None:  # pragma: no cover - the generator always ends with done
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "copilot turn ended without a reply"
        )
    return CopilotReplyOut(
        message=done["message"], tool=done["tool"], draft=done["draft"]
    )


@router.get(
    "/copilot/conversations/{conversation_id}/drafts",
    response_model=list[CopilotDraftOut],
)
async def list_copilot_drafts(
    conversation_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> list[CopilotDraftOut]:
    drafts = await service.list_copilot_drafts(tenant.id, conversation_id)
    return [_copilot_draft_out(draft) for draft in drafts]


@router.post(
    "/copilot/conversations/{conversation_id}/drafts/{draft_id}/confirm",
    response_model=CopilotDraftResolutionOut,
)
async def confirm_copilot_draft(
    conversation_id: str,
    draft_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CopilotDraftResolutionOut:
    """Execute one pending draft; the user's click is the only write trigger."""
    result = await service.confirm_copilot_draft(
        tenant.id, draft_id, conversation_id=conversation_id
    )
    resource_id = result.get("resource_id")
    return CopilotDraftResolutionOut(
        draft_id=str(result["draft_id"]),
        kind=str(result["kind"]),
        status=str(result["status"]),
        resource_id=str(resource_id) if resource_id is not None else None,
    )


@router.post(
    "/copilot/conversations/{conversation_id}/drafts/{draft_id}/cancel",
    response_model=CopilotDraftOut,
)
async def cancel_copilot_draft(
    conversation_id: str,
    draft_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CopilotDraftOut:
    draft = await service.cancel_copilot_draft(
        tenant.id, draft_id, conversation_id=conversation_id
    )
    return _copilot_draft_out(draft)


def _portfolio_out(portfolio: Portfolio) -> PortfolioOut:
    return PortfolioOut(
        id=portfolio.id,
        tenant_id=portfolio.tenant_id,
        name=portfolio.name,
        created_at=portfolio.created_at,
        updated_at=portfolio.updated_at,
    )


def _position_out(position: PortfolioPosition) -> PortfolioPositionOut:
    return PortfolioPositionOut(
        id=position.id,
        portfolio_id=position.portfolio_id,
        tenant_id=position.tenant_id,
        symbol=position.symbol,
        side=position.side,
        quantity=position.quantity,
        average_cost=position.average_cost,
        realized_pnl=position.realized_pnl,
        opened_at=position.opened_at,
        closed_at=position.closed_at,
        created_at=position.created_at,
        updated_at=position.updated_at,
    )


@router.post(
    "/portfolios",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_portfolio(
    body: CreatePortfolioRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    portfolio_id = await service.create_portfolio(
        CreatePortfolio(
            tenant_id=tenant.id,
            idempotency_key=idempotency_key,
            name=body.name,
        )
    )
    return CreatedResponse(id=portfolio_id)


@router.get("/portfolios", response_model=list[PortfolioOut])
async def list_portfolios(
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> list[PortfolioOut]:
    return [_portfolio_out(p) for p in await service.list_portfolios(tenant.id)]


@router.get("/portfolios/{portfolio_id}", response_model=PortfolioDetailOut)
async def get_portfolio(
    portfolio_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> PortfolioDetailOut:
    portfolio = await service.get_portfolio(tenant.id, portfolio_id)
    positions = await service.list_portfolio_positions(tenant.id, portfolio_id)
    summary = _portfolio_out(portfolio)
    return PortfolioDetailOut(
        **summary.model_dump(),
        positions=[_position_out(position) for position in positions],
    )


@router.put("/portfolios/{portfolio_id}", response_model=PortfolioOut)
async def update_portfolio(
    portfolio_id: str,
    body: CreatePortfolioRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> PortfolioOut:
    portfolio = await service.update_portfolio(
        UpdatePortfolio(
            tenant_id=tenant.id, portfolio_id=portfolio_id, name=body.name
        )
    )
    return _portfolio_out(portfolio)

@router.patch("/portfolios/{portfolio_id}", response_model=PortfolioOut)
async def rename_portfolio(
    portfolio_id: str,
    body: RenamePortfolioRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> PortfolioOut:
    portfolio = await service.update_portfolio(
        UpdatePortfolio(
            tenant_id=tenant.id, portfolio_id=portfolio_id, name=body.name
        )
    )
    return _portfolio_out(portfolio)


@router.post(
    "/portfolios/{portfolio_id}/duplicate",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def duplicate_portfolio(
    portfolio_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> CreatedResponse:
    new_id = await service.duplicate_portfolio(tenant.id, portfolio_id, idempotency_key)
    return CreatedResponse(id=new_id)


@router.delete("/portfolios/{portfolio_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_portfolio(
    portfolio_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> None:
    await service.delete_portfolio(tenant.id, portfolio_id)


@router.post(
    "/portfolios/{portfolio_id}/positions",
    response_model=PortfolioPositionOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_portfolio_position(
    portfolio_id: str,
    body: AddPortfolioPositionRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> PortfolioPositionOut:
    position = await service.add_portfolio_position(
        AddPortfolioPosition(
            tenant_id=tenant.id,
            portfolio_id=portfolio_id,
            symbol=body.symbol,
            side=body.side,
            quantity=body.quantity,
            price=body.price,
        )
    )
    return _position_out(position)


@router.get(
    "/portfolios/{portfolio_id}/positions",
    response_model=list[PortfolioPositionOut],
)
async def list_portfolio_positions(
    portfolio_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> list[PortfolioPositionOut]:
    positions = await service.list_portfolio_positions(tenant.id, portfolio_id)
    return [_position_out(position) for position in positions]


@router.delete("/portfolios/{portfolio_id}/positions", status_code=status.HTTP_204_NO_CONTENT)
async def clear_portfolio_positions(
    portfolio_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> None:
    await service.clear_portfolio_positions(tenant.id, portfolio_id)


@router.post(
    "/portfolios/{portfolio_id}/positions/import",
    response_model=ImportPortfolioPositionsOut,
)
async def import_portfolio_positions(
    portfolio_id: str,
    body: ImportPortfolioPositionsRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> ImportPortfolioPositionsOut:
    positions, created, updated = await service.import_portfolio_positions(
        tenant.id,
        portfolio_id,
        [item.model_dump() for item in body.positions],
    )
    return ImportPortfolioPositionsOut(
        created=created,
        updated=updated,
        positions=[_position_out(position) for position in positions],
    )


@router.get("/portfolios/{portfolio_id}/export")
async def export_portfolio(
    portfolio_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
    fmt: str = Query("csv", alias="format", pattern="^(csv|json)$"),
) -> Response:
    portfolio = await service.get_portfolio(tenant.id, portfolio_id)
    positions = await service.list_portfolio_positions(tenant.id, portfolio_id)
    rows = [
        {
            "position_id": p.id,
            "symbol": p.symbol,
            "side": p.side,
            "quantity": p.quantity,
            "average_cost": p.average_cost,
            "realized_pnl": p.realized_pnl,
            "opened_at": p.opened_at.isoformat(),
            "updated_at": p.updated_at.isoformat(),
        }
        for p in positions
    ]
    meta = {
        "id": portfolio.id,
        "tenant_id": portfolio.tenant_id,
        "name": portfolio.name,
        "created_at": portfolio.created_at.isoformat(),
        "updated_at": portfolio.updated_at.isoformat(),
    }
    if fmt == "json":
        return Response(
            content=json.dumps({"portfolio": meta, "positions": rows}, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="portfolio-{portfolio.id}.json"'},
        )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["portfolio_id", portfolio.id])
    writer.writerow(["name", portfolio.name])
    writer.writerow(["created_at", portfolio.created_at.isoformat()])
    writer.writerow([])
    fieldnames = ["position_id","symbol","side","quantity","average_cost","realized_pnl","opened_at","updated_at"]
    dw = csv.DictWriter(buf, fieldnames=fieldnames)
    dw.writeheader()
    dw.writerows(rows)
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="portfolio-{portfolio.id}.csv"'},
    )


@router.get("/portfolios/{portfolio_id}/positions/export")
async def export_portfolio_positions(
    portfolio_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
    fmt: str = Query("csv", alias="format", pattern="^(csv|json)$"),
) -> Response:
    portfolio = await service.get_portfolio(tenant.id, portfolio_id)
    positions = await service.list_portfolio_positions(tenant.id, portfolio_id)
    rows = [
        {
            "portfolio_id": portfolio.id,
            "portfolio_name": portfolio.name,
            "position_id": p.id,
            "symbol": p.symbol,
            "side": p.side,
            "quantity": p.quantity,
            "average_cost": p.average_cost,
            "realized_pnl": p.realized_pnl,
            "opened_at": p.opened_at.isoformat(),
            "updated_at": p.updated_at.isoformat(),
        }
        for p in positions
    ]
    if fmt == "json":
        return Response(
            content=json.dumps({"portfolio_id": portfolio.id, "name": portfolio.name, "positions": rows}, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="portfolio-{portfolio.id}-positions.json"'},
        )
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=["portfolio_id","portfolio_name","position_id","symbol","side","quantity","average_cost","realized_pnl","opened_at","updated_at"])
    writer.writeheader()
    writer.writerows(rows)
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="portfolio-{portfolio.id}-positions.csv"'},
    )


@router.put(
    "/portfolios/{portfolio_id}/positions/{position_id}",
    response_model=PortfolioPositionOut,
)
async def update_portfolio_position(
    portfolio_id: str,
    position_id: str,
    body: UpdatePortfolioPositionRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> PortfolioPositionOut:
    position = await service.update_portfolio_position(
        UpdatePortfolioPosition(
            tenant_id=tenant.id,
            portfolio_id=portfolio_id,
            position_id=position_id,
            quantity=body.quantity,
            average_cost=body.average_cost,
        )
    )
    return _position_out(position)


@router.post(
    "/portfolios/{portfolio_id}/positions/{position_id}/close",
    response_model=PortfolioPositionOut,
)
async def close_portfolio_position(
    portfolio_id: str,
    position_id: str,
    body: ClosePortfolioPositionRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> PortfolioPositionOut:
    position = await service.close_portfolio_position(
        ClosePortfolioPosition(
            tenant_id=tenant.id,
            portfolio_id=portfolio_id,
            position_id=position_id,
            quantity=body.quantity,
            price=body.price,
        )
    )
    return _position_out(position)


def _portfolio_snapshot_out(snapshot):
    return PortfolioSnapshotOut(
        id=snapshot.id,
        portfolio_id=snapshot.portfolio_id,
        total_market_value=snapshot.total_market_value,
        total_cost_basis=snapshot.total_cost_basis,
        total_unrealized_pnl=snapshot.total_unrealized_pnl,
        as_of_ms=snapshot.as_of_ms,
        created_at=snapshot.created_at,
    )


@router.post(
    "/portfolios/{portfolio_id}/snapshots",
    response_model=PortfolioSnapshotOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_portfolio_snapshot(
    portfolio_id: str,
    body: CreatePortfolioSnapshotRequest,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> PortfolioSnapshotOut:
    snapshot = await service.create_portfolio_snapshot(
        tenant.id,
        portfolio_id,
        idempotency_key,
        total_market_value=body.total_market_value,
        total_cost_basis=body.total_cost_basis,
        total_unrealized_pnl=body.total_unrealized_pnl,
        as_of_ms=body.as_of_ms,
    )
    return _portfolio_snapshot_out(snapshot)


@router.get(
    "/portfolios/{portfolio_id}/snapshots",
    response_model=list[PortfolioSnapshotOut],
)
async def list_portfolio_snapshots(
    portfolio_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
    limit: int = Query(default=200, ge=1, le=1000),
) -> list[PortfolioSnapshotOut]:
    snapshots = await service.list_portfolio_snapshots(tenant.id, portfolio_id, limit)
    return [_portfolio_snapshot_out(snapshot) for snapshot in snapshots]

@router.delete("/portfolios/{portfolio_id}/snapshots", status_code=status.HTTP_204_NO_CONTENT)
async def clear_portfolio_snapshots(
    portfolio_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> None:
    await service.clear_portfolio_snapshots(tenant.id, portfolio_id)


@router.delete(
    "/portfolios/{portfolio_id}/snapshots/{snapshot_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_portfolio_snapshot(
    portfolio_id: str,
    snapshot_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> None:
    await service.delete_portfolio_snapshot(tenant.id, portfolio_id, snapshot_id)


@router.get("/portfolios/{portfolio_id}/snapshots/export")
async def export_portfolio_snapshots(
    portfolio_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
    limit: int = Query(default=1000, ge=1, le=5000),
    fmt: str = Query(default="csv", alias="format"),
) -> Response:
    snapshots = await service.list_portfolio_snapshots(tenant.id, portfolio_id, limit)
    rows = [
        {
            "id": s.id,
            "portfolio_id": s.portfolio_id,
            "total_market_value": s.total_market_value,
            "total_cost_basis": s.total_cost_basis,
            "total_unrealized_pnl": s.total_unrealized_pnl,
            "as_of_ms": s.as_of_ms,
            "created_at": s.created_at.isoformat(),
        }
        for s in snapshots
    ]
    if fmt == "json":
        return Response(
            content=json.dumps(rows, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="portfolio-snapshots-{portfolio_id}.json"'},
        )
    buf = io.StringIO()
    fieldnames = ["id", "portfolio_id", "total_market_value", "total_cost_basis", "total_unrealized_pnl", "as_of_ms", "created_at"]
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(rows)
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="portfolio-snapshots-{portfolio_id}.csv"'},
    )


def _share_out(link: ShareLink, secret: str) -> ShareLinkOut:
    token = share_tokens.sign(link.id, secret)
    return ShareLinkOut(
        id=link.id,
        target_type=link.target_type,
        target_id=link.target_id,
        title=link.title,
        token=token,
        path=f"/share/{token}",
        created_at=link.created_at,
        expires_at=link.expires_at,
        revoked_at=link.revoked_at,
    )


@router.post(
    "/shares",
    response_model=ShareLinkOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_share_link(
    body: CreateShareLinkRequest,
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
    service: Annotated[CommandService, Depends(get_service)],
) -> ShareLinkOut:
    link = await service.create_share_link(
        CreateShareLink(
            tenant_id=tenant.id,
            idempotency_key=idempotency_key,
            target_type=body.target_type,
            target_id=body.target_id,
            title=body.title,
            snapshot=body.snapshot,
            expires_in_days=body.expires_in_days,
        )
    )
    return _share_out(link, request.app.state.settings.share_secret)


@router.get("/shares", response_model=list[ShareLinkOut])
async def list_share_links(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> list[ShareLinkOut]:
    secret = request.app.state.settings.share_secret
    return [
        _share_out(link, secret) for link in await service.list_share_links(tenant.id)
    ]


@router.delete("/shares/{share_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_share_link(
    share_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> None:
    await service.revoke_share_link(tenant.id, share_id)


@router.get("/public/shares/{token}", response_model=PublicShareOut)
async def read_public_share(
    token: str,
    request: Request,
    service: Annotated[CommandService, Depends(get_service)],
) -> PublicShareOut:
    """Anonymous read of one shared snapshot.

    The token is an HMAC over the share id; a tampered or foreign token is a
    404 exactly like a revoked or expired link, so the route never reveals
    which gate failed. No tenant header is read or trusted here.
    """
    share_id = share_tokens.verify(token, request.app.state.settings.share_secret)
    if share_id is None:
        raise NotFoundError("share link not found")
    link = await service.resolve_public_share(share_id)
    return PublicShareOut(
        id=link.id,
        target_type=link.target_type,
        target_id=link.target_id,
        title=link.title,
        snapshot=link.snapshot,
        created_at=link.created_at,
        expires_at=link.expires_at,
    )
