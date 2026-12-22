"""Portfolio risk: concentration, VaR, beta, validation, and the route."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.portfolio import Holding
from app.domain.portfolio_risk import build_portfolio_risk
from app.domain.service import QueryService
from app.main import create_app
from tests.conftest import TENANT_ID, FakeReadRepository

START = 1_700_000_000_000
MINUTE = 60_000


def series(closes: list[float], start: int = START) -> list[tuple[int, float]]:
    return [(start + i * MINUTE, close) for i, close in enumerate(closes)]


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


class TestRiskMath:
    def test_concentration_is_absolute_value_weighted(self) -> None:
        report = build_portfolio_risk(
            [holding("BTCUSDT", 1.0), holding("ETHUSDT", 3.0)],
            {
                "BTCUSDT": series([100.0, 100.0]),
                "ETHUSDT": series([100.0, 100.0]),
            },
            benchmark="BTCUSDT",
        )

        assert report.holdings == 2
        assert report.top_holding_pct == pytest.approx(75.0)
        assert report.hhi == pytest.approx(0.25**2 + 0.75**2)

    def test_short_does_not_cancel_a_long_in_concentration(self) -> None:
        report = build_portfolio_risk(
            [
                holding("BTCUSDT", 1.0, side="long"),
                holding("BTCUSDT", 1.0, side="short"),
            ],
            {"BTCUSDT": series([100.0, 100.0])},
            benchmark="BTCUSDT",
        )

        assert report.top_holding_pct == pytest.approx(50.0)
        assert report.hhi == pytest.approx(0.5)

    def test_historical_var_is_the_loss_tail(self) -> None:
        report = build_portfolio_risk(
            [holding("BTCUSDT", 1.0)],
            {"BTCUSDT": series([100.0, 90.0, 95.0])},
            benchmark="BTCUSDT",
        )

        assert report.bars == 2
        assert report.var_95_pct == pytest.approx(9.2222, rel=1e-3)
        assert report.var_95 == pytest.approx(8.7611, rel=1e-3)

    def test_a_profitable_window_reports_no_var(self) -> None:
        report = build_portfolio_risk(
            [holding("BTCUSDT", 1.0)],
            {"BTCUSDT": series([100.0, 101.0, 102.0])},
            benchmark="BTCUSDT",
        )

        assert report.var_95_pct == 0.0
        assert report.var_95 == 0.0

    def test_beta_of_the_benchmark_itself_is_one(self) -> None:
        report = build_portfolio_risk(
            [holding("BTCUSDT", 1.0)],
            {"BTCUSDT": series([100.0, 101.0, 102.0, 103.0])},
            benchmark="BTCUSDT",
        )

        assert report.beta == pytest.approx(1.0)

    def test_a_flat_benchmark_has_no_beta(self) -> None:
        report = build_portfolio_risk(
            [holding("BTCUSDT", 1.0)],
            {
                "BTCUSDT": series([100.0, 105.0, 95.0]),
                "ETHUSDT": series([100.0, 100.0, 100.0]),
            },
            benchmark="ETHUSDT",
        )

        assert report.beta is None

    def test_a_missing_symbol_is_reported_not_guessed(self) -> None:
        report = build_portfolio_risk(
            [holding("BTCUSDT", 1.0), holding("NOPEUSDT", 1.0)],
            {"BTCUSDT": series([100.0, 101.0])},
            benchmark="BTCUSDT",
        )

        assert report.holdings == 1
        assert report.missing_symbols == ("NOPEUSDT",)

    def test_series_are_aligned_on_shared_timestamps(self) -> None:
        closes = [100.0, 101.0, 102.0, 103.0]
        shifted = [(t + MINUTE, close) for t, close in series(closes)]
        report = build_portfolio_risk(
            [holding("BTCUSDT", 1.0), holding("ETHUSDT", 1.0)],
            {"BTCUSDT": series(closes), "ETHUSDT": shifted},
            benchmark="BTCUSDT",
        )

        # Three shared timestamps make two portfolio returns.
        assert report.bars == 2


class TestRiskService:
    async def test_reads_each_symbol_once(self) -> None:
        repo = FakeReadRepository(
            candles=[
                candle(100.0, START),
                candle(101.0, START + MINUTE),
                candle(102.0, START + 2 * MINUTE),
            ],
            latest={
                "BTCUSDT": candle(102.0, START + 2 * MINUTE),
                "ETHUSDT": candle(50.0, START + 2 * MINUTE),
            },
        )
        service = QueryService(repo)

        report = await service.portfolio_risk(
            TENANT_ID,
            [holding(" btcusdt "), holding("ETHUSDT", 2.0)],
            "1m",
            "btcusdt",
            60,
        )

        assert report.benchmark == "BTCUSDT"
        assert report.holdings == 2
        # One read per distinct symbol: the two holdings plus no extra
        # benchmark read, because BTCUSDT is also a holding.
        assert [call[1] for call in repo.calls] == ["BTCUSDT", "ETHUSDT"]
        assert repo.latest_calls == [(TENANT_ID, ["BTCUSDT", "ETHUSDT"], "1m")]

    async def test_rejects_an_out_of_range_lookback(self) -> None:
        with pytest.raises(ValidationError, match="lookback"):
            await QueryService(FakeReadRepository()).portfolio_risk(
                TENANT_ID, [holding("BTCUSDT")], "1m", "BTCUSDT", 5
            )

    async def test_rejects_an_empty_book(self) -> None:
        with pytest.raises(ValidationError, match="at least one position"):
            await QueryService(FakeReadRepository()).portfolio_risk(
                TENANT_ID, [], "1m"
            )

    async def test_rejects_an_empty_candle_range(self) -> None:
        with pytest.raises(ValidationError, match="not enough aligned candles"):
            await QueryService(
                FakeReadRepository(latest={"BTCUSDT": candle(100.0)})
            ).portfolio_risk(TENANT_ID, [holding("BTCUSDT")], "1m")


def _headers() -> dict[str, str]:
    return {"X-Tenant-Id": TENANT_ID, "X-Tenant-Slug": "test"}


def _app() -> Any:
    app = create_app()
    app.state.query_service = QueryService(
        FakeReadRepository(
            candles=[
                candle(100.0, START),
                candle(101.0, START + MINUTE),
                candle(102.0, START + 2 * MINUTE),
            ],
            latest={"BTCUSDT": candle(102.0, START + 2 * MINUTE)},
            symbols=["BTCUSDT"],
        )
    )
    return app


class TestRiskRoute:
    async def test_post_returns_the_risk_read(self) -> None:
        async with AsyncClient(
            transport=ASGITransport(app=_app()), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/v1/portfolio-risk",
                headers=_headers(),
                json={
                    "positions": [
                        {"symbol": "btcusdt", "quantity": 1.0, "average_cost": 100.0}
                    ],
                    "benchmark": "btcusdt",
                    "lookback": 60,
                },
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["benchmark"] == "BTCUSDT"
        assert body["holdings"] == 1
        assert body["top_holding_pct"] == pytest.approx(100.0)
        assert body["beta"] == pytest.approx(1.0)

    async def test_tenant_header_is_required(self) -> None:
        async with AsyncClient(
            transport=ASGITransport(app=_app()), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/v1/portfolio-risk",
                json={"positions": [{"symbol": "BTCUSDT", "quantity": 1, "average_cost": 1}]},
            )

        assert resp.status_code == 401
