"""Command API routes.

The routes stay thin: they translate the HTTP request into a command, hand it
to the application service, and map domain errors to status codes.
"""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Annotated

from cryptoscope_shared.tenant import TenantIdentity
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import require_idempotency_key, require_tenant
from app.api.schemas import (
    AlertTemplateOut,
    CreateAlertRuleRequest,
    CreatedResponse,
    CreateWatchlistRequest,
    UpdateWatchlistRequest,
    WatchlistOut,
)
from app.domain.commands import CreateAlertRule, CreateWatchlist, UpdateWatchlist
from app.domain.errors import ConflictError, NotFoundError, ValidationError
from app.domain.service import CommandService
from app.domain.templates import ALERT_TEMPLATES
from app.infra.repository import SqlAlchemyWriteRepository
from app.domain.models import ChartAnalysis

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


def _call_llm(settings, prompt: str) -> str:
    api_format = settings.llm_api_format.strip().lower()
    if api_format not in {"openai", "openai_responses", "anthropic", "google"}:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "LLM_API_FORMAT must be 'openai', 'openai_responses', 'anthropic', or 'google'",
        )
    if settings.llm_auth_required and not settings.llm_api_key:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "LLM_API_KEY is not configured")
    base_url = settings.llm_base_url.rstrip("/")
    if api_format == "google":
        model = settings.llm_model.removeprefix("models/")
        url = base_url if base_url.endswith(":generateContent") else (
            base_url + "/models/" + urllib.parse.quote(model, safe="") + ":generateContent"
            if base_url.endswith("/v1beta")
            else base_url + "/v1beta/models/" + urllib.parse.quote(model, safe="") + ":generateContent"
        )
        request_body = {
            "systemInstruction": {"parts": [{"text": "Analyze the supplied cryptocurrency chart data. Explain observed trend, momentum, volatility, and notable indicator signals. Be factual, cite the data, avoid certainty or personalized financial advice."}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.3, "maxOutputTokens": settings.llm_max_tokens},
        }
    elif api_format == "anthropic":
        url = base_url if base_url.endswith("/messages") else (
            base_url + "/messages" if base_url.endswith("/v1") else base_url + "/v1/messages"
        )
        request_body = {
            "model": settings.llm_model,
            "max_tokens": settings.llm_max_tokens,
            "system": "Analyze the supplied cryptocurrency chart data. Explain observed trend, momentum, volatility, and notable indicator signals. Be factual, cite the data, avoid certainty or personalized financial advice.",
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
        }
    elif api_format == "openai_responses":
        url = base_url if base_url.endswith("/responses") else (
            base_url + "/responses" if base_url.endswith("/v1")
            else base_url + "/v1/responses"
        )
        request_body = {
            "model": settings.llm_model,
            "instructions": "Analyze the supplied cryptocurrency chart data. Explain observed trend, momentum, volatility, and notable indicator signals. Be factual, cite the data, avoid certainty or personalized financial advice.",
            "input": prompt,
            "max_output_tokens": settings.llm_max_tokens,
        }
    else:
        url = base_url if base_url.endswith("/chat/completions") else (
            base_url + "/chat/completions" if base_url.endswith("/v1")
            else base_url + "/v1/chat/completions"
        )
        request_body = {
            "model": settings.llm_model,
            "messages": [
                {"role": "system", "content": "Analyze the supplied cryptocurrency chart data. Explain observed trend, momentum, volatility, and notable indicator signals. Be factual, cite the data, avoid certainty or personalized financial advice."},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.3,
            "max_tokens": settings.llm_max_tokens,
        }
    headers = {"Content-Type": "application/json"}
    auth_header = settings.llm_auth_header or {
        "openai": "Authorization",
        "openai_responses": "Authorization",
        "anthropic": "x-api-key",
        "google": "x-goog-api-key",
    }[api_format]
    auth_scheme = settings.llm_auth_scheme or (
        "Bearer" if api_format in {"openai", "openai_responses"} else ""
    )
    if settings.llm_api_key:
        headers[auth_header] = (
            f"{auth_scheme} {settings.llm_api_key}".strip()
            if auth_scheme else settings.llm_api_key
        )
    if api_format == "anthropic":
        headers["anthropic-version"] = "2023-06-01"
    try:
        extra_headers = json.loads(settings.llm_extra_headers or "{}")
        if not isinstance(extra_headers, dict) or not all(
            isinstance(key, str) and isinstance(value, str)
            for key, value in extra_headers.items()
        ):
            raise ValueError("LLM_EXTRA_HEADERS must be a JSON object of string values")
        headers.update(extra_headers)
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "LLM_EXTRA_HEADERS must be a JSON object of string values",
        ) from exc
    req = urllib.request.Request(
        url, data=json.dumps(request_body).encode(), headers=headers
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            result = json.loads(response.read())
        if api_format == "google":
            parts = result["candidates"][0]["content"]["parts"]
            content = "\n".join(
                part["text"] for part in parts if isinstance(part.get("text"), str)
            )
        elif api_format == "anthropic":
            blocks = result["content"]
            content = "\n".join(
                block["text"] for block in blocks
                if block.get("type") == "text" and isinstance(block.get("text"), str)
            )
        elif api_format == "openai_responses":
            content = result.get("output_text")
            if not isinstance(content, str):
                content = "\n".join(
                    text
                    for item in result.get("output", [])
                    for part in item.get("content", [])
                    if (text := part.get("text")) and isinstance(text, str)
                )
        else:
            content = result["choices"][0]["message"]["content"]
        if not isinstance(content, str) or not content.strip():
            raise ValueError("empty response")
        return content.strip()
    except (urllib.error.URLError, urllib.error.HTTPError, KeyError, IndexError, ValueError) as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "LLM request failed") from exc


@router.post("/chart-analyses", response_model=ChartAnalysisOut, status_code=201)
async def create_chart_analysis(
    body: ChartAnalysisRequest,
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
) -> ChartAnalysisOut:
    session = request.app.state.session_factory()
    try:
        prompt = json.dumps({
            "chart": body.chart_id,
            "symbol": body.symbol,
            "interval": body.interval,
            "candles": [c.model_dump() for c in body.candles],
            "indicators": body.indicators,
        }, separators=(",", ":"))
        analysis = await asyncio.to_thread(_call_llm, request.app.state.settings, prompt)
        row = ChartAnalysis(
            tenant_id=tenant.id, chart_id=body.chart_id, symbol=body.symbol,
            interval=body.interval, response=analysis,
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return ChartAnalysisOut(id=row.id, chart_id=row.chart_id, symbol=row.symbol,
            interval=row.interval, response=row.response, created_at=row.created_at)
    finally:
        await session.close()


@router.get("/chart-analyses", response_model=list[ChartAnalysisOut])
async def list_chart_analyses(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    chart_id: str = Query(min_length=1, max_length=32),
    symbol: str = Query(min_length=1, max_length=32),
    interval: str = Query(min_length=1, max_length=8),
) -> list[ChartAnalysisOut]:
    session = request.app.state.session_factory()
    try:
        rows = (await session.scalars(select(ChartAnalysis).where(
            ChartAnalysis.tenant_id == tenant.id,
            ChartAnalysis.chart_id == chart_id,
            ChartAnalysis.symbol == symbol,
            ChartAnalysis.interval == interval,
        ).order_by(ChartAnalysis.created_at.desc()).limit(50))).all()
        return [ChartAnalysisOut(id=r.id, chart_id=r.chart_id, symbol=r.symbol,
            interval=r.interval, response=r.response, created_at=r.created_at) for r in rows]
    finally:
        await session.close()


async def _service(request: Request) -> CommandService:
    session_factory = request.app.state.session_factory
    publisher = request.app.state.publisher
    session = session_factory()
    request.state.session = session
    return CommandService(SqlAlchemyWriteRepository(session), publisher)


@router.post(
    "/watchlists",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_watchlist(
    body: CreateWatchlistRequest,
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
) -> CreatedResponse:
    service = await _service(request)
    try:
        watchlist_id = await service.create_watchlist(
            CreateWatchlist(
                tenant_id=tenant.id,
                idempotency_key=idempotency_key,
                name=body.name,
                symbols=body.symbols,
            )
        )
    except ValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    finally:
        await request.state.session.close()
    return CreatedResponse(id=watchlist_id)


@router.post(
    "/alert-rules",
    response_model=CreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_alert_rule(
    body: CreateAlertRuleRequest,
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
    idempotency_key: Annotated[str, Depends(require_idempotency_key)],
) -> CreatedResponse:
    service = await _service(request)
    try:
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
    except ValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    finally:
        await request.state.session.close()
    return CreatedResponse(id=rule_id)


@router.get("/alert-templates", response_model=list[AlertTemplateOut])
async def list_alert_templates() -> list[AlertTemplateOut]:
    return [AlertTemplateOut(**template) for template in ALERT_TEMPLATES]


@router.get("/watchlists", response_model=list[WatchlistOut])
async def list_watchlists(
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
) -> list[WatchlistOut]:
    service = await _service(request)
    try:
        watchlists = await service.list_watchlists(tenant.id)
    finally:
        await request.state.session.close()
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
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
) -> WatchlistOut:
    service = await _service(request)
    try:
        watchlist = await service.get_watchlist(tenant.id, watchlist_id)
    except NotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    finally:
        await request.state.session.close()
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
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
) -> WatchlistOut:
    service = await _service(request)
    try:
        watchlist = await service.update_watchlist(
            UpdateWatchlist(
                tenant_id=tenant.id,
                watchlist_id=watchlist_id,
                name=body.name,
                symbols=body.symbols,
            )
        )
    except ValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    finally:
        await request.state.session.close()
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
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
) -> None:
    service = await _service(request)
    try:
        await service.delete_watchlist(tenant.id, watchlist_id)
    except NotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    finally:
        await request.state.session.close()


@router.delete("/alert-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_alert_rule(
    rule_id: str,
    request: Request,
    tenant: Annotated[TenantIdentity, Depends(require_tenant)],
) -> None:
    service = await _service(request)
    try:
        await service.delete_alert_rule(tenant.id, rule_id)
    except NotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    finally:
        await request.state.session.close()
