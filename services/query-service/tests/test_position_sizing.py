"""Volatility-aware position sizing: math, service bounds, and the route."""

from __future__ import annotations

import time
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.position_sizing import size
from app.domain.service import QueryService
from app.main import create_app
from tests.conftest import TENANT_ID, FakeReadRepository

MINUTE = 60_000


def candles(closes: list[float], highs: list[float] | None = None, lows: list[float] | None = None) -> list[Candle]:
    end_ms = int(time.time() * 1000)
    start = end_ms - (len(closes) - 1) * MINUTE
    return [
        Candle(
            open_time_ms=start + i * MINUTE,
            open=close,
            high=(highs[i] if highs else close + 1.0),
            low=(lows[i] if lows else close - 1.0),
            close=close,
            volume=1.0,
        )
        for i, close in enumerate(closes)
    ]


def test_atr_sizing_derives_quantity_stop_and_targets() -> None:
    series = candles([100.0] * 15)
    result = size("BTCUSDT", series, "1h", equity=10_000.0, risk_pct=1.0, atr_period=14, atr_multiple=2.0)
    # Every bar's true range is 2.0, so ATR = 2 and stop distance = 4.
    assert result.atr == pytest.approx(2.0)
    assert result.stop_source == "atr"
    assert result.stop_distance == pytest.approx(4.0)
    assert result.stop_price == pytest.approx(96.0)
    assert result.requested_risk == pytest.approx(100.0)
    assert result.quantity == pytest.approx(25.0)
    assert result.notional == pytest.approx(2_500.0)
    assert result.risk_amount == pytest.approx(100.0)
    assert result.capped is False
    assert [t.price for t in result.targets] == [pytest.approx(104.0), pytest.approx(108.0), pytest.approx(112.0)]


def test_short_side_flips_stop_and_targets() -> None:
    result = size("BTCUSDT", candles([100.0] * 15), "1h", equity=10_000.0, side="short", stop_pct=5.0)
    assert result.stop_source == "stop_pct"
    assert result.stop_price == pytest.approx(105.0)
    assert [t.price for t in result.targets] == [pytest.approx(95.0), pytest.approx(90.0), pytest.approx(85.0)]


def test_notional_cap_reduces_risk_and_marks_capped() -> None:
    result = size(
        "BTCUSDT",
        candles([100.0] * 15),
        "1h",
        equity=10_000.0,
        risk_pct=10.0,
        stop_pct=2.0,
        max_notional_pct=20.0,
    )
    assert result.notional == pytest.approx(2_000.0)
    assert result.quantity == pytest.approx(20.0)
    assert result.risk_amount == pytest.approx(40.0)
    assert result.capped is True


def test_validation_rejects_bad_inputs_and_insufficient_history() -> None:
    with pytest.raises(ValidationError):
        size("BTCUSDT", candles([100.0] * 15), "1h", equity=0)
    with pytest.raises(ValidationError):
        size("BTCUSDT", candles([100.0] * 15), "1h", equity=1_000.0, atr_period=14, atr_multiple=0)
    with pytest.raises(ValidationError):
        size("BTCUSDT", candles([100.0] * 3), "1h", equity=1_000.0, atr_period=14)
    with pytest.raises(ValidationError):
        size("BTCUSDT", [], "1h", equity=1_000.0, stop_pct=2.0)


async def test_service_scopes_candles_to_tenant() -> None:
    repo = FakeReadRepository(candles=candles([100.0] * 15))
    result = await QueryService(repo).position_sizing(TENANT_ID, "btcusdt", "1m", 10_000.0)
    assert result.symbol == "BTCUSDT"
    assert result.quantity == pytest.approx(25.0)
    assert repo.calls[0][0] == TENANT_ID
    assert repo.calls[0][1] == "BTCUSDT"


def _app() -> Any:
    app = create_app()
    app.state.query_service = QueryService(FakeReadRepository(candles=candles([100.0] * 15)))
    return app


def _headers() -> dict[str, str]:
    return {"X-Tenant-Id": TENANT_ID, "X-Tenant-Slug": "test"}


async def test_route_returns_sizing_result() -> None:
    async with AsyncClient(
        transport=ASGITransport(app=_app()), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/v1/position-sizing",
            headers=_headers(),
            json={"symbol": "btcusdt", "interval": "1m", "equity": 10_000, "risk_pct": 1},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["quantity"] == pytest.approx(25.0)
    assert len(body["targets"]) == 3


async def test_route_requires_tenant_and_validates_body() -> None:
    async with AsyncClient(
        transport=ASGITransport(app=_app()), base_url="http://test"
    ) as client:
        missing = await client.post("/v1/position-sizing", json={"symbol": "BTCUSDT", "equity": 100})
        assert missing.status_code == 401
        invalid = await client.post(
            "/v1/position-sizing", headers=_headers(), json={"symbol": "BTCUSDT", "equity": -1}
        )
        assert invalid.status_code == 422
