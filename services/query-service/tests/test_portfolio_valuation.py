"""Portfolio valuation: PnL math, missing prices, validation, and the route."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.portfolio import Holding, PricePoint, value
from app.domain.service import QueryService
from app.main import create_app
from tests.conftest import TENANT_ID, FakeReadRepository


def _candle(symbol_close: float, open_time_ms: int = 1_700_000_000_000) -> Candle:
    return Candle(
        open_time_ms=open_time_ms,
        open=symbol_close,
        high=symbol_close,
        low=symbol_close,
        close=symbol_close,
        volume=1.0,
    )


class TestValuationMath:
    def test_long_position_pnl(self) -> None:
        result = value(
            [Holding(symbol="BTCUSDT", quantity=2.0, average_cost=100.0)],
            {"BTCUSDT": PricePoint(open_time_ms=5, price=120.0)},
        )

        position = result.positions[0]
        assert position.market_value == pytest.approx(240.0)
        assert position.cost_basis == pytest.approx(200.0)
        assert position.unrealized_pnl == pytest.approx(40.0)
        assert position.unrealized_pnl_pct == pytest.approx(20.0)
        assert position.allocation_pct == pytest.approx(100.0)
        assert result.total_market_value == pytest.approx(240.0)
        assert result.total_unrealized_pnl == pytest.approx(40.0)
        assert result.as_of_ms == 5

    def test_short_position_pnl_is_inverted(self) -> None:
        result = value(
            [Holding(symbol="ETHUSDT", side="short", quantity=1.0, average_cost=100.0)],
            {"ETHUSDT": PricePoint(open_time_ms=7, price=90.0)},
        )

        position = result.positions[0]
        assert position.market_value == pytest.approx(90.0)
        assert position.unrealized_pnl == pytest.approx(10.0)
        assert position.unrealized_pnl_pct == pytest.approx(10.0)

    def test_allocation_splits_across_positions(self) -> None:
        result = value(
            [
                Holding(symbol="BTCUSDT", quantity=1.0, average_cost=100.0),
                Holding(symbol="ETHUSDT", quantity=3.0, average_cost=50.0),
            ],
            {
                "BTCUSDT": PricePoint(open_time_ms=10, price=100.0),
                "ETHUSDT": PricePoint(open_time_ms=20, price=100.0),
            },
        )

        assert [p.allocation_pct for p in result.positions] == pytest.approx([25.0, 75.0])
        assert result.as_of_ms == 20

    def test_a_missing_price_is_reported_not_guessed(self) -> None:
        result = value(
            [
                Holding(symbol="BTCUSDT", quantity=1.0, average_cost=100.0),
                Holding(symbol="NOPEUSDT", quantity=1.0, average_cost=1.0),
            ],
            {"BTCUSDT": PricePoint(open_time_ms=10, price=110.0)},
        )

        assert [p.symbol for p in result.positions] == ["BTCUSDT"]
        assert result.missing_symbols == ("NOPEUSDT",)

    def test_zero_cost_basis_reports_zero_percent(self) -> None:
        result = value(
            [Holding(symbol="BTCUSDT", quantity=1.0, average_cost=0.0)],
            {"BTCUSDT": PricePoint(open_time_ms=1, price=10.0)},
        )

        assert result.positions[0].unrealized_pnl_pct == 0.0


class TestValuationService:
    async def test_prices_positions_from_the_latest_candles(self) -> None:
        repo = FakeReadRepository(
            candles=[_candle(120.0)],
            latest={"BTCUSDT": _candle(120.0), "ETHUSDT": _candle(50.0, 2)},
        )
        service = QueryService(repo)

        result = await service.value_portfolio(
            TENANT_ID,
            [
                Holding(symbol=" btcusdt ", quantity=1.0, average_cost=100.0),
                Holding(symbol="ETHUSDT", quantity=2.0, average_cost=40.0),
            ],
            "1m",
        )

        assert [p.symbol for p in result.positions] == ["BTCUSDT", "ETHUSDT"]
        assert result.total_unrealized_pnl == pytest.approx(40.0)
        assert repo.latest_calls == [(TENANT_ID, ["BTCUSDT", "ETHUSDT"], "1m")]

    async def test_empty_positions_are_rejected(self) -> None:
        with pytest.raises(ValidationError, match="at least one position"):
            await QueryService(FakeReadRepository()).value_portfolio(
                TENANT_ID, [], "1m"
            )

    async def test_unknown_interval_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="interval"):
            await QueryService(FakeReadRepository()).value_portfolio(
                TENANT_ID,
                [Holding(symbol="BTCUSDT", quantity=1.0, average_cost=1.0)],
                "2m",
            )

    async def test_too_many_positions_are_rejected(self) -> None:
        holdings = [
            Holding(symbol=f"S{i}", quantity=1.0, average_cost=1.0) for i in range(51)
        ]
        with pytest.raises(ValidationError, match="at most 50"):
            await QueryService(FakeReadRepository()).value_portfolio(
                TENANT_ID, holdings, "1m"
            )

    async def test_invalid_holding_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="quantity must be positive"):
            await QueryService(FakeReadRepository()).value_portfolio(
                TENANT_ID,
                [Holding(symbol="BTCUSDT", quantity=0.0, average_cost=1.0)],
                "1m",
            )


def _headers() -> dict[str, str]:
    return {"X-Tenant-Id": TENANT_ID, "X-Tenant-Slug": "test"}


def _app() -> Any:
    app = create_app()
    app.state.query_service = QueryService(
        FakeReadRepository(
            latest={"BTCUSDT": _candle(120.0)}, symbols=["BTCUSDT"]
        )
    )
    return app


class TestValuationRoute:
    async def test_post_returns_the_valuation(self) -> None:
        async with AsyncClient(
            transport=ASGITransport(app=_app()), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/v1/portfolio-valuation",
                headers=_headers(),
                json={
                    "positions": [
                        {
                            "symbol": "btcusdt",
                            "quantity": 2.0,
                            "average_cost": 100.0,
                        }
                    ]
                },
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["positions"][0]["symbol"] == "BTCUSDT"
        assert body["positions"][0]["unrealized_pnl"] == pytest.approx(40.0)
        assert body["total_market_value"] == pytest.approx(240.0)

    async def test_tenant_header_is_required(self) -> None:
        async with AsyncClient(
            transport=ASGITransport(app=_app()), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/v1/portfolio-valuation",
                json={"positions": [{"symbol": "BTCUSDT", "quantity": 1, "average_cost": 1}]},
            )

        assert resp.status_code == 401

    async def test_invalid_body_is_rejected(self) -> None:
        async with AsyncClient(
            transport=ASGITransport(app=_app()), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/v1/portfolio-valuation",
                headers=_headers(),
                json={"positions": [{"symbol": "BTCUSDT", "quantity": -1, "average_cost": 1}]},
            )

        assert resp.status_code == 422
