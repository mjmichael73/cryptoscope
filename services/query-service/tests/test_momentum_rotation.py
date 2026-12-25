"""Multi-horizon momentum rotation: math, service bounds, and the route."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import momentum
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from tests.conftest import TENANT_ID, FakeReadRepository

HOUR = 3_600_000
DAY = 24 * HOUR
START = 1_700_000_000_000


def candles(closes: list[float], step_ms: int = HOUR, end_ms: int = START + 200 * DAY) -> list[Candle]:
    start = end_ms - (len(closes) - 1) * step_ms
    return [
        Candle(
            open_time_ms=start + i * step_ms,
            open=close,
            high=close,
            low=close,
            close=close,
            volume=1.0,
        )
        for i, close in enumerate(closes)
    ]


class MultiSymbolRepo(FakeReadRepository):
    def __init__(self, series: dict[str, list[Candle]], symbols: list[str] | None = None) -> None:
        super().__init__(symbols=symbols or list(series))
        self._series = series

    async def candles(self, tenant_id, symbol, interval, from_ms, to_ms):
        self.calls.append((tenant_id, symbol, interval, from_ms, to_ms))
        return [
            c for c in self._series.get(symbol, [])
            if from_ms <= c.open_time_ms <= to_ms
        ]


def test_horizon_bars_handles_unrepresentable_horizons() -> None:
    assert momentum.horizon_bars("1h", "1h") == 1
    assert momentum.horizon_bars("1h", "7d") == 168
    assert momentum.horizon_bars("1d", "1h") is None


def test_build_computes_returns_score_and_rank() -> None:
    # BTC: flat for 7d then +10% in the last hour (accelerating).
    btc = [100.0] * 168 + [110.0]
    # ETH: +20% over 7d, flat in the last hour (decelerating).
    eth = [100.0] + [120.0] * 168
    data = {
        "BTCUSDT": candles(btc),
        "ETHUSDT": candles(eth),
        "DOGEUSDT": candles([100.0, 101.0]),  # no 24h or 7d coverage
    }
    rows = momentum.build(["BTCUSDT", "ETHUSDT", "DOGEUSDT"], data, "1h")
    by = {r.symbol: r for r in rows}

    assert by["BTCUSDT"].return_1h_pct == pytest.approx(10.0)
    assert by["BTCUSDT"].return_24h_pct == pytest.approx(10.0)
    assert by["BTCUSDT"].return_7d_pct == pytest.approx(10.0)
    assert by["ETHUSDT"].return_1h_pct == pytest.approx(0.0)
    assert by["ETHUSDT"].return_7d_pct == pytest.approx(20.0)
    assert by["DOGEUSDT"].return_24h_pct is None
    assert by["DOGEUSDT"].horizons == ["1h"]

    # The hourly score favours recent acceleration, so a flat 7d winner ranks
    # behind a symbol that is moving now.
    assert by["BTCUSDT"].score > by["DOGEUSDT"].score > by["ETHUSDT"].score
    assert [r.symbol for r in rows] == ["BTCUSDT", "DOGEUSDT", "ETHUSDT"]
    assert [r.rank for r in rows] == [1, 2, 3]


def test_build_rejects_zero_or_missing_base() -> None:
    rows = momentum.build(["BTCUSDT"], {"BTCUSDT": candles([0.0] * 170)}, "1h")
    assert rows[0].score is None
    assert rows[0].rank is None
    assert rows[0].horizons == []


def test_bounded_from_ms_limits_bars_and_window() -> None:
    to_ms = START + 30 * DAY
    assert momentum.bounded_from_ms(to_ms, "1h") == to_ms - 7 * DAY
    assert momentum.bounded_from_ms(to_ms, "1m") == to_ms - momentum.MAX_BARS * 60_000


async def test_service_bounds_symbols_and_scopes_reads() -> None:
    repo = MultiSymbolRepo({"BTCUSDT": candles([100.0] * 170)})
    service = QueryService(repo)
    report = await service.momentum_rotation(
        TENANT_ID, ["btcusdt", "BTCUSDT", " ETHUSDT "], "1h", START + 200 * DAY
    )
    assert [r.symbol for r in report.rows] == ["BTCUSDT", "ETHUSDT"]
    assert all(call[0] == TENANT_ID for call in repo.calls)

    with pytest.raises(ValidationError):
        await service.momentum_rotation(
            TENANT_ID, [f"S{i}" for i in range(momentum.MAX_SYMBOLS + 1)]
        )
    with pytest.raises(ValidationError):
        await service.momentum_rotation(TENANT_ID, ["BTCUSDT"], "2h")


def _app() -> Any:
    app = create_app()
    repo = MultiSymbolRepo(
        {
            "BTCUSDT": candles([100.0] * 168 + [110.0]),
            "ETHUSDT": candles([100.0] * 168 + [95.0]),
        }
    )
    app.state.query_service = QueryService(repo)
    return app


def _headers() -> dict[str, str]:
    return {"X-Tenant-Id": TENANT_ID, "X-Tenant-Slug": "test"}


async def test_route_returns_ranked_rotation() -> None:
    async with AsyncClient(
        transport=ASGITransport(app=_app()), base_url="http://test"
    ) as client:
        resp = await client.get(
            "/v1/momentum-rotation",
            headers=_headers(),
            params={"to_ms": str(START + 200 * DAY)},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["interval"] == "1h"
    assert [r["symbol"] for r in body["rows"]] == ["BTCUSDT", "ETHUSDT"]
    assert body["rows"][0]["rank"] == 1
    assert body["rows"][1]["return_1h_pct"] == pytest.approx(-5.0)


async def test_route_requires_tenant_and_rejects_too_many_symbols() -> None:
    async with AsyncClient(
        transport=ASGITransport(app=_app()), base_url="http://test"
    ) as client:
        missing = await client.get("/v1/momentum-rotation")
        assert missing.status_code == 401
        many = await client.get(
            "/v1/momentum-rotation",
            headers=_headers(),
            params={"symbols": ",".join(f"S{i}" for i in range(31))},
        )
        assert many.status_code == 422
