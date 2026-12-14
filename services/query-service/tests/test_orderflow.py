"""Order flow: delta math, divergence markers, and the REST view."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import orderflow
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from tests.conftest import TENANT_ID, FakeReadRepository


def candle(ts: int, close: float, volume: float = 10.0, buy: float = 5.0) -> Candle:
    return Candle(
        open_time_ms=ts,
        open=close,
        high=close,
        low=close,
        close=close,
        volume=volume,
        buy_volume=buy,
    )


class TestOrderFlowCompute:
    def test_splits_each_bar_and_runs_the_delta(self) -> None:
        summary = orderflow.compute(
            [candle(1, 100, volume=10, buy=7), candle(2, 101, volume=4, buy=1)]
        )
        first, second = summary.rows
        assert (first.buy_volume, first.sell_volume, first.delta) == (7, 3, 4)
        assert first.cumulative_delta == 4
        assert (second.delta, second.cumulative_delta) == (-2, 2)
        assert first.buy_ratio == pytest.approx(0.7)
        assert summary.total_delta == 2
        assert summary.buy_volume == 8
        assert summary.sell_volume == 6

    def test_no_volume_has_no_buy_ratio(self) -> None:
        summary = orderflow.compute([candle(1, 100, volume=0, buy=0)])
        assert summary.rows[0].buy_ratio is None

    def test_marks_a_bearish_divergence(self) -> None:
        # Price rises throughout, but the newest bar absorbs a huge sell
        # imbalance that pushes cumulative delta below its level five bars back.
        candles = [candle(i, 100.0 + i, volume=10, buy=8) for i in range(6)]
        candles.append(candle(6, 106.0, volume=100, buy=0))
        summary = orderflow.compute(candles, lookback=5)

        assert summary.rows[6].divergence == "bearish"
        assert summary.bearish_divergences == 1
        assert summary.bullish_divergences == 0

    def test_marks_a_bullish_divergence(self) -> None:
        # Price falls throughout, but the newest bar is a burst of taker buying
        # that lifts cumulative delta above its level five bars back.
        candles = [candle(i, 100.0 - i, volume=10, buy=2) for i in range(6)]
        candles.append(candle(6, 94.0, volume=100, buy=100))
        summary = orderflow.compute(candles, lookback=5)

        assert summary.rows[6].divergence == "bullish"
        assert summary.bullish_divergences == 1

    def test_collapses_consecutive_markers_to_the_newest(self) -> None:
        candles = [candle(i, 100.0 + i, volume=10, buy=8) for i in range(6)]
        candles.append(candle(6, 106.0, volume=100, buy=0))
        candles.append(candle(7, 107.0, volume=100, buy=0))
        summary = orderflow.compute(candles, lookback=5)

        assert [row.divergence for row in summary.rows] == [
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            "bearish",
        ]
        assert summary.bearish_divergences == 1

    def test_needs_a_full_lookback_before_signalling(self) -> None:
        summary = orderflow.compute([candle(0, 100), candle(1, 90)], lookback=5)
        assert all(row.divergence is None for row in summary.rows)


class TestOrderFlowService:
    async def test_reads_the_caller_tenant_series(self) -> None:
        repo = FakeReadRepository(candles=[candle(1, 100)])
        service = QueryService(repo)
        await service.order_flow(TENANT_ID, "btcusdt", "1m", 0, 10, lookback=3)
        assert repo.calls[0][:3] == (TENANT_ID, "BTCUSDT", "1m")

    async def test_rejects_a_reversed_window(self) -> None:
        service = QueryService(FakeReadRepository())
        with pytest.raises(ValidationError, match="from_ms"):
            await service.order_flow(TENANT_ID, "BTCUSDT", "1m", 10, 5)

    async def test_rejects_an_out_of_range_lookback(self) -> None:
        service = QueryService(FakeReadRepository())
        with pytest.raises(ValidationError, match="lookback"):
            await service.order_flow(TENANT_ID, "BTCUSDT", "1m", 0, 10, lookback=0)


@pytest.fixture
def headers() -> dict[str, str]:
    return {"X-Tenant-Id": TENANT_ID, "X-Tenant-Slug": "test"}


class TestOrderFlowRoute:
    def _app(self) -> Any:
        app = create_app()
        app.state.query_service = QueryService(
            FakeReadRepository(
                candles=[candle(1000, 100, volume=10, buy=8), candle(2000, 101, volume=10, buy=2)]
            )
        )
        return app

    async def test_returns_rows_and_summary(self, headers) -> None:
        app = self._app()
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/v1/orderflow",
                params={"symbol": "BTCUSDT", "from_ms": 0, "to_ms": 5000},
                headers=headers,
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["symbol"] == "BTCUSDT"
        assert body["total_delta"] == 0
        assert body["buy_volume"] == 10
        assert body["sell_volume"] == 10
        assert [row["delta"] for row in body["rows"]] == [6, -6]
        assert [row["cumulative_delta"] for row in body["rows"]] == [6, 0]

    async def test_requires_a_tenant(self) -> None:
        app = self._app()
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/v1/orderflow", params={"symbol": "BTCUSDT"})
        assert resp.status_code == 401
