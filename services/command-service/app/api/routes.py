"""Command API routes.

The routes stay thin: they translate the HTTP request into a command, hand it
to the application service, and map domain errors to status codes.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any

import httpx
from cryptoscope_shared.tenant import TenantIdentity
from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_idempotency_key, require_tenant
from app.api.schemas import (
    AddPortfolioPositionRequest,
    AlertTemplateOut,
    ChartNoteOut,
    ChartNoteRequest,
    ChartNoteUpdateRequest,
    ClosePortfolioPositionRequest,
    CreateShareLinkRequest,
    JournalCountOut,
    JournalInsightsOut,
    ChartWorkspaceOut,
    ChartWorkspaceRequest,
    CopilotConversationOut,
    CopilotMessageOut,
    CopilotMessageRequest,
    CopilotReplyOut,
    CreateAlertRuleRequest,
    CreatedResponse,
    CreateCopilotConversationRequest,
    CreatePaperPortfolioRequest,
    CreatePortfolioRequest,
    CreateStrategyRequest,
    CreateWatchlistRequest,
    PaperPortfolioOut,
    PortfolioDetailOut,
    PortfolioOut,
    PortfolioPositionOut,
    PublicShareOut,
    ShareLinkOut,
    StrategyOut,
    UpdatePortfolioPositionRequest,
    UpdateWatchlistRequest,
    WatchlistOut,
)
from app.domain import copilot
from app.domain import share as share_tokens
from app.domain.errors import NotFoundError
from app.domain.commands import (
    AddPortfolioPosition,
    ClosePortfolioPosition,
    CreateAlertRule,
    CreateChartNote,
    CreateChartWorkspace,
    CreatePaperPortfolio,
    CreatePortfolio,
    CreateShareLink,
    CreateStrategy,
    CreateWatchlist,
    UpdateChartNote,
    UpdateChartWorkspace,
    UpdatePortfolio,
    UpdatePortfolioPosition,
    UpdateWatchlist,
)
from app.domain.models import (
    ChartAnalysis,
    ChartNote,
    ChartWorkspace,
    CopilotMessage,
    PaperPortfolio,
    Portfolio,
    PortfolioPosition,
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
        )
    )
    return CreatedResponse(id=rule_id)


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


@router.delete("/watchlists/{watchlist_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_watchlist(
    watchlist_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> None:
    await service.delete_watchlist(tenant.id, watchlist_id)


@router.delete("/alert-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_alert_rule(
    rule_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> None:
    await service.delete_alert_rule(tenant.id, rule_id)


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
        symbol=portfolio.symbol,
        interval=portfolio.interval,
        initial_equity=portfolio.initial_equity,
        cash=portfolio.cash,
        position_size=portfolio.position_size,
        status=portfolio.status,
        last_open_time_ms=portfolio.last_open_time_ms,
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
        )
    )
    return CreatedResponse(id=portfolio_id)


@router.post("/paper-portfolios/{portfolio_id}/stop", response_model=PaperPortfolioOut)
async def stop_paper_portfolio(
    portfolio_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> PaperPortfolioOut:
    return _paper_portfolio_out(
        await service.stop_paper_portfolio(tenant.id, portfolio_id)
    )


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


@router.delete(
    "/chart-workspaces/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_chart_workspace(
    workspace_id: str,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    service: Annotated[CommandService, Depends(get_service)],
) -> None:
    await service.delete_chart_workspace(tenant.id, workspace_id)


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
) -> list[ChartNoteOut]:
    notes = await service.list_chart_notes(tenant.id, symbol, interval)
    return [_note_out(note) for note in notes]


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
) -> CopilotReplyOut:
    """One copilot turn: plan a tool, run it, answer, and persist both sides.

    Planning is a model call that returns a JSON tool request; a malformed
    reply falls back to keyword intent so an obvious question still reads real
    data. The tool set is read-only, so there is nothing to confirm before it
    runs.
    """
    settings = request.app.state.settings
    question = body.content.strip()
    await service.append_copilot_message(tenant.id, conversation_id, "user", question)

    plan = llm.analyze(
        settings,
        copilot.planning_prompt(question),
        system=copilot.PLANNING_SYSTEM,
    )
    call = copilot.parse_tool_request(plan) or copilot.fallback_tool(question)

    tool_meta: dict[str, Any] | None = None
    context: str | None = None
    if call is not None:
        tool_meta, context = await _execute_copilot_tool(settings, tenant.id, call)

    answer = llm.analyze(
        settings,
        copilot.answer_prompt(question, call, context),
        system=copilot.ANSWER_SYSTEM,
    )
    message = await service.append_copilot_message(
        tenant.id, conversation_id, "assistant", answer, tool=tool_meta
    )
    return CopilotReplyOut(message=_copilot_message_out(message), tool=tool_meta)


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
