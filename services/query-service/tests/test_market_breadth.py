"""Market breadth: pure aggregation, service bounds, and route."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import market_breadth
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from tests.conftest import TENANT_ID, FakeReadRepository

HOUR = 3_600_000
START = 1_700_000_000_000


def candles(closes: list[float], volumes: list[float] | None = None) -> list[Candle]:
    vols = volumes or [100.0] * len(closes)
    return [
        Candle(open_time_ms=START + i * HOUR, open=c, high=c, low=c, close=c, volume=vols[i])
        for i, c in enumerate(closes)
    ]


class MultiSymbolRepo(FakeReadRepository):
    def __init__(self, series: dict[str, list[Candle]], symbols: list[str] | None = None) -> None:
        super().__init__(symbols=symbols or list(series))
        self._series = series

    async def candles(self, tenant_id, symbol, interval, from_ms, to_ms):
        self.calls.append((tenant_id, symbol, interval, from_ms, to_ms))
        return [c for c in self._series.get(symbol, []) if from_ms <= c.open_time_ms <= to_ms]


def test_build_classifies_advancers_decliners_and_leaders() -> None:
    # 25 bars so 1d lookback (24 bars) has a base
    up = candles([100.0] * 24 + [110.0], volumes=[10.0] * 25)
    down = candles([100.0] * 24 + [90.0], volumes=[5.0] * 25)
    flat = candles([100.0] * 25, volumes=[1.0] * 25)
    report = market_breadth.build(["UP", "DOWN", "FLAT"], {"UP": up, "DOWN": down, "FLAT": flat}, "1h", 1, 0, START + 24 * HOUR)
    assert report.symbols_evaluated == 3
    assert report.advancers == 1
    assert report.decliners == 1
    assert report.unchanged == 1
    assert report.avg_return_pct == pytest.approx((10.0 - 10.0 + 0.0) / 3)
    assert report.total_volume > 0
    assert report.top_gainer is not None and report.top_gainer.symbol == "UP"
    assert report.top_gainer.return_pct == pytest.approx(10.0)
    assert report.top_loser is not None and report.top_loser.symbol == "DOWN"
    assert report.top_loser.return_pct == pytest.approx(-10.0)


def test_build_handles_empty_series() -> None:
    report = market_breadth.build(["BTCUSDT"], {"BTCUSDT": []}, "1h", 1, 0, 0)
    assert report.symbols_evaluated == 0
    assert report.advancers == 0
    assert report.top_gainer is None


@pytest.mark.asyncio
async def test_service_market_breadth_scopes_tenant_and_bounds() -> None:
    series = {"BTCUSDT": candles([100.0] * 24 + [110.0])}
    repo = MultiSymbolRepo(series)
    svc = QueryService(repo)
    report = await svc.market_breadth(TENANT_ID, ["BTCUSDT"], "1h", 1, START + 24 * HOUR)
    assert report.advancers == 1
    assert repo.calls
    assert all(call[0] == TENANT_ID for call in repo.calls)

    with pytest.raises(ValidationError):
        await svc.market_breadth(TENANT_ID, [f"S{i}" for i in range(31)], "1h", 1, START)
    with pytest.raises(ValidationError):
        await svc.market_breadth(TENANT_ID, ["BTCUSDT"], "1h", 0, START)


def _headers() -> dict[str, str]:
    return {"x-tenant-id": TENANT_ID, "x-tenant-slug": "demo"}


def _app() -> object:
    series = {"BTCUSDT": candles([100.0] * 24 + [110.0])}
    app = create_app()
    app.state.query_service = QueryService(MultiSymbolRepo(series))
    return app


@pytest.mark.asyncio
async def test_market_breadth_route_returns_report() -> None:
    async with AsyncClient(transport=ASGITransport(app=_app()), base_url="http://test") as client:
        resp = await client.get(
            "/v1/market-breadth",
            headers=_headers(),
            params={"symbols": "BTCUSDT", "interval": "1h", "lookback_days": 1, "to_ms": START + 24 * HOUR},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["interval"] == "1h"
    assert body["advancers"] == 1
    assert body["top_gainer"]["symbol"] == "BTCUSDT"

@pytest.mark.asyncio
async def test_market_breadth_export_csv_and_json() -> None:
    app = _app()
    params = {"symbols": "BTCUSDT", "interval": "1h", "lookback_days": 1, "to_ms": START + 24 * HOUR}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        csv_resp = await client.get("/v1/market-breadth/export", headers=_headers(), params={**params, "format": "csv"})
        json_resp = await client.get("/v1/market-breadth/export", headers=_headers(), params={**params, "format": "json"})
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    assert "advancers" in csv_resp.text
    assert "BTCUSDT" in csv_resp.text
    assert json_resp.status_code == 200
    body = json_resp.json()
    assert body["advancers"] == 1
    assert body["top_gainer_symbol"] == "BTCUSDT"

