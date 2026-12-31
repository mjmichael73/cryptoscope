"""Strategy simulation and the synchronous strategy-backtest route."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.routes import router
from app.domain.strategy import simulate

TENANT = "11111111-1111-1111-1111-111111111111"
SYMBOL = "BTCUSDT"
MINUTE = 60_000


def cond(comparator: str, threshold: float, symbol: str = SYMBOL) -> dict[str, Any]:
    return {
        "type": "condition",
        "symbol": symbol,
        "comparator": comparator,
        "threshold": threshold,
    }


ENTRY = cond("above", 100.0)
EXIT = cond("below", 90.0)


class TestSimulate:
    closes: ClassVar[list[tuple[int, float]]] = [
        (0, 95.0),
        (MINUTE, 105.0),
        (2 * MINUTE, 110.0),
        (3 * MINUTE, 85.0),
        (4 * MINUTE, 80.0),
    ]

    def test_round_trip_records_the_trade(self) -> None:
        result = simulate(self.closes, ENTRY, EXIT, symbol=SYMBOL)

        assert [fill.reason for fill in result.fills] == ["entry", "exit"]
        assert [fill.side for fill in result.fills] == ["buy", "sell"]
        trade = result.trades[0]
        assert trade.entry_price == 105.0
        assert trade.exit_price == 85.0
        assert trade.pnl_pct == pytest.approx((85 - 105) / 105 * 100, abs=1e-3)
        assert result.final_equity == pytest.approx(10_000 * 85 / 105, rel=1e-3)
        assert result.win_rate_pct == 0.0
        # The position was open for the bar after entry and the exit bar.
        assert result.exposure_pct == 40.0
        assert result.max_drawdown_pct > 0
        assert len(result.equity_curve) == len(self.closes)

    def test_half_position_halves_the_pnl(self) -> None:
        full = simulate(self.closes, ENTRY, EXIT, symbol=SYMBOL)
        half = simulate(self.closes, ENTRY, EXIT, symbol=SYMBOL, position_size=0.5)
        assert half.total_return_pct == pytest.approx(full.total_return_pct / 2, rel=1e-3)

    def test_open_position_is_closed_at_the_end(self) -> None:
        closes = [(0, 101.0), (MINUTE, 102.0), (2 * MINUTE, 103.0)]
        result = simulate(closes, cond("above", 100.0), cond("below", 1.0), symbol=SYMBOL)

        assert len(result.trades) == 1
        assert result.fills[-1].reason == "end"
        assert result.trades[0].exit_price == 103.0
        assert result.win_rate_pct == 100.0

    def test_no_signal_leaves_equity_flat(self) -> None:
        result = simulate([(0, 50.0), (MINUTE, 51.0)], ENTRY, EXIT, symbol=SYMBOL)
        assert result.trades == []
        assert result.final_equity == 10_000.0
        assert result.total_return_pct == 0.0
        assert result.win_rate_pct is None
        assert result.exposure_pct == 0.0

    def test_empty_series_is_safe(self) -> None:
        result = simulate([], ENTRY, EXIT, symbol=SYMBOL)
        assert result.fills == [] and result.equity_curve == []


def _app() -> FastAPI:
    application = FastAPI()
    application.include_router(router)
    application.state.settings = SimpleNamespace(
        query_service_url="http://query-service:8000",
        internal_auth_token="shared",
    )
    return application


async def _post(
    app: FastAPI, payload: dict[str, Any], headers: dict[str, str] | None = None
) -> Any:
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-Tenant-Id": TENANT} if headers is None else headers,
    ) as client:
        return await client.post("/v1/strategy-backtests", json=payload)


def payload(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "symbol": SYMBOL,
        "interval": "1m",
        "days": 1,
        "entry_expression": ENTRY,
        "exit_expression": EXIT,
        "position_size": 1.0,
    }
    values.update(overrides)
    return values


class TestStrategyBacktestRoute:
    async def test_replays_the_saved_trees(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: dict[str, Any] = {}

        async def fake_fetch(client: Any, settings: Any, **kwargs: Any) -> list[tuple[int, float]]:
            calls.update(kwargs)
            return [(0, 95.0), (MINUTE, 105.0), (2 * MINUTE, 85.0)]

        monkeypatch.setattr("app.api.routes.fetch_closes", fake_fetch)
        resp = await _post(_app(), payload())

        assert resp.status_code == 200
        body = resp.json()
        assert body["symbol"] == SYMBOL
        assert body["bars"] == 3
        assert body["trades"][0]["entry_price"] == 105.0
        assert body["equity_curve"][-1]["equity"] == pytest.approx(10_000 * 85 / 105, rel=1e-3)
        assert calls["tenant_id"] == TENANT
        assert calls["symbol"] == SYMBOL

    async def test_requires_a_tenant(self) -> None:
        resp = await _post(_app(), payload(), headers={})
        assert resp.status_code == 401

    async def test_rejects_an_expression_for_another_symbol(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def unexpected(*args: Any, **kwargs: Any) -> Any:
            raise AssertionError("must not fetch candles for an invalid strategy")

        monkeypatch.setattr("app.api.routes.fetch_closes", unexpected)
        resp = await _post(_app(), payload(entry_expression=cond("above", 1.0, "ETHUSDT")))
        assert resp.status_code == 422
        assert "entry expression" in resp.json()["detail"]

    async def test_rejects_an_empty_candle_range(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def empty_fetch(*args: Any, **kwargs: Any) -> list[tuple[int, float]]:
            return []

        monkeypatch.setattr("app.api.routes.fetch_closes", empty_fetch)
        resp = await _post(_app(), payload())
        assert resp.status_code == 422
        assert "no candles" in resp.json()["detail"]

    async def test_rejects_an_unsupported_interval(self) -> None:
        resp = await _post(_app(), payload(interval="2m"))
        assert resp.status_code == 422
