"""Alert trigger chart markers: windowing, bounds, tenant scoping, and route."""

from __future__ import annotations

from typing import Any, Self

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.routes import router
from app.domain.trigger_markers import MAX_MARKERS, TriggerMarkerInput, build_trigger_markers

TENANT = "11111111-1111-1111-1111-111111111111"
NOW = 1_700_000_000_000


def row(symbol: str, ms: int, rule_id: str = "rule-1", value: float = 100.0) -> TriggerMarkerInput:
    return TriggerMarkerInput(
        rule_id=rule_id,
        symbol=symbol,
        comparator="above",
        threshold=95.0,
        current_value=value,
        triggered_at_ms=ms,
        interval="1m",
    )


def test_filters_by_symbol_and_window_oldest_first() -> None:
    rows = [
        row("BTCUSDT", NOW - 10_000, value=101.0),
        row("ETHUSDT", NOW - 9_000, value=50.0),
        row("btcusdt", NOW - 5_000, value=102.0),
        row("BTCUSDT", NOW + 1_000, value=103.0),
    ]

    markers = build_trigger_markers(rows, symbol="btcusdt", from_ms=NOW - 6_000, to_ms=NOW, limit=10)

    assert [m.triggered_at_ms for m in markers] == [NOW - 5_000]
    assert markers[0].symbol == "BTCUSDT"
    assert markers[0].price == 102.0
    assert markers[0].comparator == "above"
    assert markers[0].threshold == 95.0
    assert markers[0].rule_id == "rule-1"


def test_caps_at_limit_and_keeps_most_recent() -> None:
    rows = [row("BTCUSDT", NOW - (MAX_MARKERS - i) * 1_000) for i in range(MAX_MARKERS + 10)]

    markers = build_trigger_markers(rows, symbol="BTCUSDT", from_ms=0, to_ms=NOW + 10_000, limit=MAX_MARKERS)

    assert len(markers) == MAX_MARKERS
    assert markers[0].triggered_at_ms == rows[10].triggered_at_ms
    assert markers[-1].triggered_at_ms == rows[-1].triggered_at_ms
    assert len({m.id for m in markers}) == MAX_MARKERS


def test_rejects_invalid_bounds() -> None:
    with pytest.raises(ValueError, match="from_ms"):
        build_trigger_markers([], symbol="BTCUSDT", from_ms=NOW, to_ms=NOW - 1, limit=10)
    with pytest.raises(ValueError, match="limit"):
        build_trigger_markers([], symbol="BTCUSDT", from_ms=0, to_ms=NOW, limit=MAX_MARKERS + 1)


class StubSession:
    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        pass


def _app(monkeypatch: pytest.MonkeyPatch, seen: list[Any]) -> FastAPI:
    application = FastAPI()
    application.include_router(router)
    application.state.session_factory = lambda: StubSession()

    async def fake_load(session: Any, tenant_id: str, symbol: str, from_ms: int, to_ms: int, limit: int):
        seen.append((tenant_id, symbol, from_ms, to_ms, limit))
        return [row(symbol, NOW - 1_000, value=101.5), row(symbol, NOW - 2_000, value=100.0)]

    monkeypatch.setattr("app.infra.trigger_marker_store.load_trigger_markers", fake_load)
    return application


async def test_route_returns_markers_for_verified_tenant(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []
    async with AsyncClient(
        transport=ASGITransport(app=_app(monkeypatch, seen)), base_url="http://test"
    ) as client:
        resp = await client.get(
            "/v1/trigger-markers",
            params={"symbol": "btcusdt", "from_ms": NOW - 10_000, "to_ms": NOW, "limit": 50},
            headers={"X-Tenant-Id": TENANT},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["count"] == 2
    assert [m["triggered_at_ms"] for m in body["markers"]] == [NOW - 2_000, NOW - 1_000]
    assert body["markers"][0]["price"] == 100.0
    assert seen == [(TENANT, "BTCUSDT", NOW - 10_000, NOW, 50)]


async def test_route_requires_tenant_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=_app(monkeypatch, [])), base_url="http://test"
    ) as client:
        resp = await client.get("/v1/trigger-markers", params={"symbol": "BTCUSDT"})

    assert resp.status_code == 401
