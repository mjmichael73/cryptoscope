"""Portfolio stress-test simulator: shock math, validation, and the route."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.portfolio import Holding
from app.domain.portfolio_stress import build_stress
from app.domain.service import QueryService
from app.main import create_app
from tests.conftest import TENANT_ID, FakeReadRepository

START = 1_700_000_000_000


def holding(symbol: str, quantity: float = 1.0, side: str = "long") -> Holding:
    return Holding(symbol=symbol, side=side, quantity=quantity, average_cost=100.0)


def candle(close: float, open_time_ms: int = START) -> Candle:
    return Candle(
        open_time_ms=open_time_ms,
        open=close,
        high=close,
        low=close,
        close=close,
        volume=1.0,
    )


def _headers() -> dict[str, str]:
    return {"X-Tenant-Id": TENANT_ID, "X-Tenant-Slug": "test"}


def _app(latest: dict[str, Candle]) -> Any:
    app = create_app()
    app.state.query_service = QueryService(FakeReadRepository(latest=latest))
    return app


class TestStressMath:
    def test_benchmark_shock_reprices_longs_and_shorts(self) -> None:
        report = build_stress(
            [holding("BTCUSDT", 2.0), holding("ETHUSDT", 3.0, side="short")],
            {"BTCUSDT": 100.0, "ETHUSDT": 50.0},
            as_of_ms=START,
            benchmark="BTCUSDT",
            benchmark_shock_pct=-20.0,
        )

        assert report.base_market_value == pytest.approx(200.0 - 150.0)
        assert report.stressed_market_value == pytest.approx(160.0 - 120.0)
        assert report.pnl == pytest.approx(-10.0)
        assert report.pnl_pct == pytest.approx(-20.0)
        by_symbol = {row.symbol: row for row in report.positions}
        assert by_symbol["BTCUSDT"].shocked_price == pytest.approx(80.0)
        assert by_symbol["BTCUSDT"].pnl == pytest.approx(-40.0)
        assert by_symbol["ETHUSDT"].shocked_price == pytest.approx(40.0)
        assert by_symbol["ETHUSDT"].pnl == pytest.approx(30.0)
        assert [row.symbol for row in report.positions] == ["BTCUSDT", "ETHUSDT"]

    def test_explicit_symbol_shock_overrides_benchmark_shock(self) -> None:
        report = build_stress(
            [holding("BTCUSDT", 1.0), holding("ETHUSDT", 1.0)],
            {"BTCUSDT": 100.0, "ETHUSDT": 50.0},
            as_of_ms=START,
            benchmark="BTCUSDT",
            benchmark_shock_pct=10.0,
            shocks={"ETHUSDT": -50.0},
        )

        by_symbol = {row.symbol: row for row in report.positions}
        assert by_symbol["BTCUSDT"].shocked_price == pytest.approx(110.0)
        assert by_symbol["ETHUSDT"].shocked_price == pytest.approx(25.0)
        assert report.pnl == pytest.approx(-15.0)

    def test_missing_symbol_is_reported_not_valued_at_zero(self) -> None:
        report = build_stress(
            [holding("BTCUSDT", 1.0), holding("UNKNOWNUSDT", 1.0)],
            {"BTCUSDT": 100.0, "UNKNOWNUSDT": 0.0},
            as_of_ms=START,
            benchmark="BTCUSDT",
            benchmark_shock_pct=-10.0,
        )

        assert report.missing_symbols == ("UNKNOWNUSDT",)
        assert [row.symbol for row in report.positions] == ["BTCUSDT"]
        assert report.pnl == pytest.approx(-10.0)

    def test_weights_use_absolute_market_value(self) -> None:
        report = build_stress(
            [holding("BTCUSDT", 1.0), holding("ETHUSDT", 3.0, side="short")],
            {"BTCUSDT": 100.0, "ETHUSDT": 50.0},
            as_of_ms=START,
            benchmark="BTCUSDT",
            benchmark_shock_pct=-10.0,
        )

        by_symbol = {row.symbol: row for row in report.positions}
        assert by_symbol["BTCUSDT"].base_weight_pct == pytest.approx(40.0)
        assert by_symbol["ETHUSDT"].base_weight_pct == pytest.approx(60.0)
        assert sum(row.shocked_weight_pct for row in report.positions) == pytest.approx(100.0)

    @pytest.mark.parametrize("shock", [-96.0, 96.0])
    def test_out_of_range_shock_is_rejected(self, shock: float) -> None:
        with pytest.raises(ValidationError, match="shock"):
            build_stress(
                [holding("BTCUSDT")],
                {"BTCUSDT": 100.0},
                as_of_ms=START,
                benchmark="BTCUSDT",
                benchmark_shock_pct=shock,
            )

    def test_requires_at_least_one_shock(self) -> None:
        with pytest.raises(ValidationError, match="shock"):
            build_stress(
                [holding("BTCUSDT")],
                {"BTCUSDT": 100.0},
                as_of_ms=START,
                benchmark="BTCUSDT",
            )


class TestStressRoute:
    async def test_post_returns_stressed_values_tenant_scoped(self) -> None:
        latest = {
            "BTCUSDT": candle(100.0, START),
            "ETHUSDT": candle(50.0, START + 1),
        }
        async with AsyncClient(
            transport=ASGITransport(app=_app(latest)), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/v1/portfolio-stress",
                headers=_headers(),
                json={
                    "positions": [
                        {"symbol": "btcusdt", "quantity": 2.0, "average_cost": 100.0},
                        {"symbol": "ETHUSDT", "side": "short", "quantity": 3.0, "average_cost": 50.0},
                    ],
                    "benchmark": "BTCUSDT",
                    "benchmark_shock_pct": -20.0,
                    "shocks": {"ETHUSDT": -50.0},
                },
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["benchmark"] == "BTCUSDT"
        assert body["as_of_ms"] == START + 1
        assert body["pnl"] == pytest.approx(35.0)
        assert body["missing_symbols"] == []
        assert len(body["positions"]) == 2
        assert body["positions"][0]["symbol"] == "ETHUSDT"

    async def test_tenant_header_is_required(self) -> None:
        async with AsyncClient(
            transport=ASGITransport(app=_app({"BTCUSDT": candle(100.0)})),
            base_url="http://test",
        ) as client:
            resp = await client.post(
                "/v1/portfolio-stress",
                json={
                    "positions": [{"symbol": "BTCUSDT", "quantity": 1, "average_cost": 1}],
                    "benchmark_shock_pct": -10.0,
                },
            )

        assert resp.status_code == 401

    async def test_uses_tenant_from_verified_identity(self) -> None:
        repo = FakeReadRepository(latest={"BTCUSDT": candle(100.0)})
        app = create_app()
        app.state.query_service = QueryService(repo)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/v1/portfolio-stress",
                headers=_headers(),
                json={
                    "positions": [{"symbol": "BTCUSDT", "quantity": 1, "average_cost": 1}],
                    "benchmark_shock_pct": -10.0,
                },
            )

        assert resp.status_code == 200
        assert repo.latest_calls == [(TENANT_ID, ["BTCUSDT"], "1m")]
