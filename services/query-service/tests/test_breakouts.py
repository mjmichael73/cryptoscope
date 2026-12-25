"""Breakout scanner: pure detection, service bounds, and route."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import breakouts
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from tests.conftest import TENANT_ID, FakeReadRepository

HOUR = 3_600_000
START = 1_700_000_000_000


def candles(closes: list[float], highs: list[float] | None = None, lows: list[float] | None = None) -> list[Candle]:
    highs = highs or closes
    lows = lows or closes
    out = []
    for i, close in enumerate(closes):
        out.append(Candle(open_time_ms=START + i * HOUR, open=close, high=highs[i], low=lows[i], close=close, volume=1.0))
    return out


class MultiSymbolRepo(FakeReadRepository):
    def __init__(self, series: dict[str, list[Candle]], symbols: list[str] | None = None) -> None:
        super().__init__(symbols=symbols or list(series))
        self._series = series

    async def candles(self, tenant_id, symbol, interval, from_ms, to_ms):
        self.calls.append((tenant_id, symbol, interval, from_ms, to_ms))
        return [c for c in self._series.get(symbol, []) if from_ms <= c.open_time_ms <= to_ms]


def test_build_detects_up_and_down_breakouts() -> None:
    up = candles([10, 10, 10, 10, 10, 12], highs=[10, 10, 10, 10, 10, 12], lows=[9, 9, 9, 9, 9, 11])
    down = candles([10, 10, 10, 10, 10, 8], highs=[11, 11, 11, 11, 11, 9], lows=[10, 10, 10, 10, 10, 8])
    flat = candles([10, 10, 10, 10, 10, 10], highs=[11, 11, 11, 11, 11, 10], lows=[9, 9, 9, 9, 9, 10])
    rows = breakouts.build(["UP", "DOWN", "FLAT"], {"UP": up, "DOWN": down, "FLAT": flat}, lookback=5)
    by = {r.symbol: r for r in rows}
    assert by["UP"].direction == "up"
    assert by["UP"].level == 10
    assert by["UP"].magnitude_pct == pytest.approx(20.0)
    assert by["DOWN"].direction == "down"
    assert by["DOWN"].level == 10
    assert by["DOWN"].magnitude_pct == pytest.approx(-20.0)
    assert by["FLAT"].direction == "none"
    assert by["FLAT"].magnitude_pct is None
    # breakout rows rank before non-breakout
    assert rows[0].direction in {"up", "down"}


def test_build_handles_insufficient_history() -> None:
    rows = breakouts.build(["BTCUSDT"], {"BTCUSDT": candles([1, 2, 3])}, lookback=5)
    assert rows[0].direction == "none"
    assert rows[0].level is None
    assert rows[0].bars == 3


@pytest.mark.asyncio
async def test_service_breakouts_scopes_tenant_and_bounds_symbols() -> None:
    series = {"BTCUSDT": candles([10] * 21 + [12], highs=[10] * 21 + [12], lows=[9] * 21 + [11])}
    repo = MultiSymbolRepo(series)
    svc = QueryService(repo)
    report = await svc.breakouts(TENANT_ID, ["BTCUSDT"], "1h", 20, START + 21 * HOUR)
    assert report.rows[0].direction == "up"
    assert repo.calls
    assert all(call[0] == TENANT_ID for call in repo.calls)

    with pytest.raises(ValidationError):
        await svc.breakouts(TENANT_ID, [f"S{i}" for i in range(31)], "1h", 20, START)
    with pytest.raises(ValidationError):
        await svc.breakouts(TENANT_ID, ["BTCUSDT"], "1h", 1, START)


def _headers() -> dict[str, str]:
    return {"x-tenant-id": TENANT_ID, "x-tenant-slug": "demo"}


def _app() -> object:
    series = {"BTCUSDT": candles([10] * 21 + [12], highs=[10] * 21 + [12], lows=[9] * 21 + [11])}
    app = create_app()
    app.state.query_service = QueryService(MultiSymbolRepo(series))
    return app


@pytest.mark.asyncio
async def test_breakouts_route_returns_report() -> None:
    async with AsyncClient(
        transport=ASGITransport(app=_app()), base_url="http://test"
    ) as client:
        resp = await client.get(
            "/v1/breakouts",
            headers=_headers(),
            params={"symbols": "BTCUSDT", "interval": "1h", "lookback": 20, "to_ms": START + 21 * HOUR},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["interval"] == "1h"
    assert body["rows"][0]["symbol"] == "BTCUSDT"
    assert body["rows"][0]["direction"] == "up"
