"""Footprint aggregation from raw ticks and its REST route."""

from __future__ import annotations

from typing import Any

import pytest

from httpx import ASGITransport, AsyncClient

from app.domain import footprint
from app.domain.footprint import RawTick, TickPrint
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from tests.conftest import TENANT_ID, FakeReadRepository

START_MS = 1_700_000_040_000
MINUTE_MS = 60_000


def candle(
    open_time_ms: int,
    *,
    open_: float = 100.0,
    high: float = 110.0,
    low: float = 90.0,
    close: float = 100.0,
    volume: float = 10.0,
    buy_volume: float = 4.0,
) -> Candle:
    return Candle(
        open_time_ms=open_time_ms,
        open=open_,
        high=high,
        low=low,
        close=close,
        volume=volume,
        buy_volume=buy_volume,
    )


def tick(
    ts_ms: int,
    price: float,
    volume: float,
    buy_volume: float,
    prints: list[TickPrint] | None = None,
) -> RawTick:
    return RawTick(
        ts_ms=ts_ms,
        price=price,
        volume=volume,
        buy_volume=buy_volume,
        prints=prints or [],
    )


class TestFootprintCompute:
    def test_levels_reconcile_with_the_candle_totals(self) -> None:
        candles = [candle(START_MS, volume=10.0, buy_volume=4.0)]
        ticks = [tick(START_MS + 1_000, 100.0, 6.0, 3.0)]
        report = footprint.compute(candles, ticks, symbol="BTCUSDT", interval="1m", bins=10)

        bar = report.bars[0]
        assert bar.buy_volume == 4.0
        assert bar.sell_volume == 6.0
        assert bar.delta == -2.0
        assert sum(level.buy_volume for level in bar.levels) == 4.0
        assert sum(level.sell_volume for level in bar.levels) == 6.0
        assert report.total_delta == -2.0

    def test_prints_are_split_out_of_the_tick_at_their_own_price(self) -> None:
        report = footprint.compute(
            [candle(START_MS)],
            [
                tick(
                    START_MS,
                    100.0,
                    10.0,
                    5.0,
                    prints=[TickPrint(price=108.0, size=4.0, buy=True)],
                )
            ],
            bins=10,
        )
        levels = {round(level.price_low): level for level in report.bars[0].levels}
        # The print sits at 108; the rest of the tick stays at 100. Buckets
        # are then scaled onto the candle totals (observed buy 5 -> 4), so the
        # print keeps 4/5 of its raw size.
        assert levels[108].buy_volume == pytest.approx(3.2)
        assert levels[100].sell_volume > 0
        assert levels[100].buy_volume > 0
        assert levels[100].sell_volume > 0
        assert sum(level.total_volume for level in levels.values()) == 10.0

    def test_a_bar_without_ticks_has_no_levels(self) -> None:
        report = footprint.compute(
            [candle(START_MS), candle(START_MS + MINUTE_MS)], [], bins=10
        )
        assert all(bar.levels == [] for bar in report.bars)
        assert len(report.bars) == 2

    def test_ticks_outside_the_candle_windows_are_ignored(self) -> None:
        report = footprint.compute(
            [candle(START_MS)], [tick(START_MS + 5 * MINUTE_MS, 100.0, 1.0, 1.0)], bins=10
        )
        assert report.bars[0].levels == []

    def test_absorption_marks_heavy_delta_on_a_flat_bar(self) -> None:
        report = footprint.compute(
            [
                candle(
                    START_MS, open_=100.0, close=99.0, volume=10.0, buy_volume=9.0
                )
            ],
            [],
            bins=10,
            min_delta_ratio=0.6,
        )
        assert report.bars[0].absorption == "bullish"
        assert report.bullish_absorptions == 1

    def test_bearish_absorption_needs_a_non_falling_close(self) -> None:
        report = footprint.compute(
            [
                candle(
                    START_MS, open_=99.0, close=101.0, volume=10.0, buy_volume=1.0
                )
            ],
            [],
            bins=10,
        )
        assert report.bars[0].absorption == "bearish"

    def test_empty_window_is_safe(self) -> None:
        report = footprint.compute([], [], bins=10)
        assert report.bars == []
        assert report.total_delta == 0.0


class FakeTickRepository:
    def __init__(self, ticks: list[RawTick] | None = None) -> None:
        self._ticks = ticks or []
        self.calls: list[tuple[str, str, int, int]] = []

    async def raw_ticks(
        self, tenant_id: str, symbol: str, from_ms: int, to_ms: int
    ) -> list[RawTick]:
        self.calls.append((tenant_id, symbol, from_ms, to_ms))
        return list(self._ticks)


def _app(ticks: FakeTickRepository | None) -> Any:
    app = create_app()
    app.state.query_service = QueryService(
        FakeReadRepository(candles=[candle(START_MS)]), ticks
    )
    return app


HEADERS = {"X-Tenant-Id": TENANT_ID, "X-Tenant-Slug": "test"}


class TestFootprintRoute:
    async def test_returns_bucketed_bars(self) -> None:
        ticks = FakeTickRepository([tick(START_MS + 500, 100.0, 5.0, 2.0)])
        async with AsyncClient(
            transport=ASGITransport(app=_app(ticks)), base_url="http://test"
        ) as client:
            response = await client.get(
                "/v1/footprint",
                params={
                    "symbol": "btcusdt",
                    "interval": "1m",
                    "from_ms": START_MS,
                    "to_ms": START_MS + MINUTE_MS,
                    "bins": 10,
                },
                headers=HEADERS,
            )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["symbol"] == "BTCUSDT"
        assert body["bars"][0]["levels"]
        assert body["buy_volume"] == 4.0
        assert ticks.calls == [
            (TENANT_ID, "BTCUSDT", START_MS, START_MS + MINUTE_MS)
        ]

    async def test_is_503_without_the_tick_archive(self) -> None:
        async with AsyncClient(
            transport=ASGITransport(app=_app(None)), base_url="http://test"
        ) as client:
            response = await client.get(
                "/v1/footprint", params={"symbol": "BTCUSDT"}, headers=HEADERS
            )
        assert response.status_code == 503
        assert "not configured" in response.json()["detail"]

    async def test_rejects_an_out_of_range_bin_count(self) -> None:
        async with AsyncClient(
            transport=ASGITransport(app=_app(FakeTickRepository())), base_url="http://test"
        ) as client:
            response = await client.get(
                "/v1/footprint",
                params={"symbol": "BTCUSDT", "bins": 500},
                headers=HEADERS,
            )
        assert response.status_code == 422
