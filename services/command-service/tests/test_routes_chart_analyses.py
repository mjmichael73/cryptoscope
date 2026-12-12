"""Route tests for chart-analysis creation and listing."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.domain.models import ChartAnalysis
from app.infra import llm

TENANT = "11111111-2222-3333-4444-555555555555"
OTHER_TENANT = "22222222-2222-2222-2222-222222222222"
HEADERS = {"X-Tenant-Id": TENANT}

CANDLES = [
    {"open_time_ms": i, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}
    for i in range(5)
]
BODY = {"chart_id": "chart-1", "symbol": "BTCUSDT", "interval": "1m", "candles": CANDLES}


@pytest.fixture
def llm_calls(monkeypatch) -> list[str]:
    calls: list[str] = []

    def fake_analyze(settings, prompt):
        calls.append(prompt)
        return "analysis text"

    monkeypatch.setattr(llm, "analyze", fake_analyze)
    return calls


async def test_create_chart_analysis_returns_201(client, db, llm_calls) -> None:
    resp = await client.post("/v1/chart-analyses", headers=HEADERS, json=BODY)

    assert resp.status_code == 201
    body = resp.json()
    assert body["response"] == "analysis text"
    assert body["symbol"] == "BTCUSDT"
    assert body["id"]
    async with db[0]() as session:
        rows = (await session.scalars(select(ChartAnalysis))).all()
    assert len(rows) == 1
    assert rows[0].tenant_id == TENANT
    assert '"chart":"chart-1"' in llm_calls[0]
    assert '"close":1.0' in llm_calls[0]


async def test_create_chart_analysis_rejects_short_candle_lists(client) -> None:
    resp = await client.post(
        "/v1/chart-analyses", headers=HEADERS, json={**BODY, "candles": CANDLES[:4]}
    )

    assert resp.status_code == 422


async def test_create_chart_analysis_maps_llm_configuration_errors(
    client, monkeypatch
) -> None:
    def failing(settings, prompt):
        raise HTTPException(503, "LLM_API_KEY is not configured")

    monkeypatch.setattr(llm, "analyze", failing)

    resp = await client.post("/v1/chart-analyses", headers=HEADERS, json=BODY)

    assert resp.status_code == 503
    assert resp.json() == {"detail": "LLM_API_KEY is not configured"}


async def _seed(db, tenant: str, chart: str, response: str, created_at: datetime) -> None:
    async with db[0]() as session:
        session.add(
            ChartAnalysis(
                tenant_id=tenant,
                chart_id=chart,
                symbol="BTCUSDT",
                interval="1m",
                response=response,
                created_at=created_at,
            )
        )
        await session.commit()


async def test_list_chart_analyses_filters_and_orders(client, db) -> None:
    now = datetime(2026, 6, 1, tzinfo=UTC)
    await _seed(db, TENANT, "chart-1", "old", now)
    await _seed(db, TENANT, "chart-1", "new", now + timedelta(minutes=1))
    await _seed(db, TENANT, "chart-2", "other chart", now)
    await _seed(db, OTHER_TENANT, "chart-1", "other tenant", now)

    resp = await client.get(
        "/v1/chart-analyses",
        headers=HEADERS,
        params={"chart_id": "chart-1", "symbol": "BTCUSDT", "interval": "1m"},
    )

    assert resp.status_code == 200
    assert [row["response"] for row in resp.json()] == ["new", "old"]


async def test_list_chart_analyses_is_capped_at_50(client, db) -> None:
    now = datetime(2026, 6, 1, tzinfo=UTC)
    async with db[0]() as session:
        for i in range(51):
            session.add(
                ChartAnalysis(
                    tenant_id=TENANT,
                    chart_id="chart-1",
                    symbol="BTCUSDT",
                    interval="1m",
                    response=f"r{i}",
                    created_at=now + timedelta(seconds=i),
                )
            )
        await session.commit()

    resp = await client.get(
        "/v1/chart-analyses",
        headers=HEADERS,
        params={"chart_id": "chart-1", "symbol": "BTCUSDT", "interval": "1m"},
    )

    rows = resp.json()
    assert len(rows) == 50
    assert rows[0]["response"] == "r50"


async def test_list_chart_analyses_requires_all_filters(client) -> None:
    resp = await client.get(
        "/v1/chart-analyses",
        headers=HEADERS,
        params={"chart_id": "chart-1", "interval": "1m"},
    )

    assert resp.status_code == 422
