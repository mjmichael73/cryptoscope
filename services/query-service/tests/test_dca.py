"""DCA vs lump-sum simulator: pure math, service bounds, and route."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import dca
from app.domain.errors import ValidationError
from app.domain.service import QueryService
from app.main import create_app
from tests.conftest import TENANT_ID, FakeReadRepository, make_candles

STEP = 60_000


def _candles(closes: list[float]):
    return make_candles(closes, start_ms=0, step_ms=STEP)


def test_flat_market_dca_and_lump_sum_tie() -> None:
    result = dca.simulate(
        _candles([100.0, 100.0, 100.0, 100.0]),
        symbol="BTCUSDT",
        interval="1h",
        investment_usd=100.0,
        every_bars=2,
    )
    assert result.contributions == 2
    assert result.total_invested_usd == 200.0
    assert result.units == pytest.approx(2.0)
    assert result.average_cost == pytest.approx(100.0)
    assert result.final_value_usd == pytest.approx(200.0)
    assert result.return_usd == pytest.approx(0.0)
    assert result.return_pct == pytest.approx(0.0)
    assert result.lump_sum.return_pct == pytest.approx(0.0)
    # Two buy points plus a final mark on the last bar.
    assert len(result.buys) == 2
    assert len(result.curve) == 3
    assert result.curve[-1].value_usd == pytest.approx(200.0)


def test_rising_market_lump_sum_beats_dca() -> None:
    result = dca.simulate(
        _candles([100.0, 110.0, 120.0, 130.0]),
        symbol="BTCUSDT",
        interval="1h",
        investment_usd=100.0,
        every_bars=2,
    )
    # Buys at 100 and 120: 1 + 0.8333 units, marked at 130.
    assert result.units == pytest.approx(1 + 100 / 120)
    assert result.final_value_usd == pytest.approx((1 + 100 / 120) * 130)
    assert result.return_pct == pytest.approx(19.1666667, abs=1e-4)
    assert result.lump_sum.return_pct == pytest.approx(30.0)
    assert result.return_pct < result.lump_sum.return_pct


def test_falling_market_dca_loses_less_than_lump_sum() -> None:
    result = dca.simulate(
        _candles([100.0, 90.0, 80.0, 70.0]),
        symbol="BTCUSDT",
        interval="1h",
        investment_usd=100.0,
        every_bars=2,
    )
    # Buys at 100 and 80: 1 + 1.25 units, marked at 70.
    assert result.units == pytest.approx(2.25)
    assert result.final_value_usd == pytest.approx(157.5)
    assert result.return_pct == pytest.approx(-21.25)
    assert result.lump_sum.return_pct == pytest.approx(-30.0)
    assert result.return_pct > result.lump_sum.return_pct


def test_fees_reduce_units_and_are_reported() -> None:
    result = dca.simulate(
        _candles([100.0, 100.0]),
        symbol="BTCUSDT",
        interval="1h",
        investment_usd=100.0,
        every_bars=100,
        fee_bps=100.0,  # 1%
    )
    assert result.contributions == 1
    assert result.total_fees_usd == pytest.approx(1.0)
    assert result.buys[0].fee_usd == pytest.approx(1.0)
    assert result.units == pytest.approx(0.99)
    assert result.average_cost == pytest.approx(100 / 0.99)
    assert result.final_value_usd == pytest.approx(99.0)
    assert result.lump_sum.fee_usd == pytest.approx(1.0)


def test_max_contributions_caps_the_schedule() -> None:
    result = dca.simulate(
        _candles([100.0] * 100),
        symbol="BTCUSDT",
        interval="1h",
        investment_usd=10.0,
        every_bars=1,
        max_contributions=5,
    )
    assert result.contributions == 5
    assert result.total_invested_usd == pytest.approx(50.0)
    assert [buy.index for buy in result.buys] == [0, 1, 2, 3, 4]


def test_invalid_arguments_raise() -> None:
    candles = _candles([100.0, 101.0])
    with pytest.raises(ValidationError):
        dca.simulate([], symbol="X", interval="1h", investment_usd=100)
    with pytest.raises(ValidationError):
        dca.simulate(candles, symbol="X", interval="1h", investment_usd=0)
    with pytest.raises(ValidationError):
        dca.simulate(candles, symbol="X", interval="1h", investment_usd=100, every_bars=0)
    with pytest.raises(ValidationError):
        dca.simulate(candles, symbol="X", interval="1h", investment_usd=100, fee_bps=150)
    with pytest.raises(ValidationError):
        dca.simulate(candles, symbol="X", interval="2m", investment_usd=100)
    with pytest.raises(ValidationError):
        dca.simulate(
            [type("C", (), {"close": 0.0, "open_time_ms": 0})()],
            symbol="X",
            interval="1h",
            investment_usd=100,
        )


@pytest.mark.asyncio
async def test_service_loads_candles_and_validates_window() -> None:
    repo = FakeReadRepository(candles=_candles([100.0, 110.0, 120.0, 130.0]))
    service = QueryService(repo)
    result = await service.dca_simulator(
        TENANT_ID,
        symbol="btcusdt",
        investment_usd=100.0,
        every_bars=2,
        to_ms=3 * STEP,
    )
    assert result.symbol == "BTCUSDT"
    assert result.contributions == 2
    assert repo.calls and all(call[0] == TENANT_ID for call in repo.calls)

    with pytest.raises(ValidationError):
        await service.dca_simulator(TENANT_ID, symbol="BTCUSDT", investment_usd=100, lookback_days=400)
    # A fine interval over a long window exceeds the bar cap.
    with pytest.raises(ValidationError):
        await service.dca_simulator(
            TENANT_ID, symbol="BTCUSDT", interval="1m", lookback_days=30, investment_usd=100
        )
    with pytest.raises(ValidationError):
        await service.dca_simulator(TENANT_ID, symbol="  ", investment_usd=100)


def _headers() -> dict[str, str]:
    return {"x-tenant-id": TENANT_ID, "x-tenant-slug": "demo"}


def _app() -> object:
    app = create_app()
    app.state.query_service = QueryService(
        FakeReadRepository(candles=_candles([100.0, 110.0, 120.0, 130.0]))
    )
    return app


@pytest.mark.asyncio
async def test_dca_route_returns_simulation() -> None:
    async with AsyncClient(transport=ASGITransport(app=_app()), base_url="http://test") as client:
        resp = await client.post(
            "/v1/dca-simulator",
            headers=_headers(),
            json={
                "symbol": "BTCUSDT",
                "interval": "1h",
                "lookback_days": 30,
                "investment_usd": 100,
                "every_bars": 2,
                "fee_bps": 0,
                "to_ms": 3 * STEP,
            },
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["contributions"] == 2
    assert body["total_invested_usd"] == 200.0
    assert len(body["buys"]) == 2
    assert len(body["curve"]) >= 2
    assert body["lump_sum"]["return_pct"] == pytest.approx(30.0)


@pytest.mark.asyncio
async def test_dca_route_rejects_invalid_body() -> None:
    async with AsyncClient(transport=ASGITransport(app=_app()), base_url="http://test") as client:
        resp = await client.post(
            "/v1/dca-simulator",
            headers=_headers(),
            json={"symbol": "BTCUSDT", "investment_usd": -5},
        )
    assert resp.status_code == 422
