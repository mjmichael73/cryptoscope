"""Fixtures for the query service tests."""

from __future__ import annotations

import pytest

from app.domain.models import Candle, DepthSnapshot, LargePrint, Liquidation, SymbolSummary

TENANT_ID = "11111111-1111-1111-1111-111111111111"


def make_candles(closes: list[float], start_ms: int = 0, step_ms: int = 60_000) -> list[Candle]:
    return [
        Candle(
            open_time_ms=start_ms + i * step_ms,
            open=close,
            high=close,
            low=close,
            close=close,
            volume=1.0,
        )
        for i, close in enumerate(closes)
    ]


class FakeReadRepository:
    def __init__(
        self,
        candles: list[Candle] | None = None,
        symbols: list[str] | None = None,
        summaries: list[SymbolSummary] | None = None,
        screener_series: dict[str, list[Candle]] | None = None,
        prints: list[LargePrint] | None = None,
        depth: list[DepthSnapshot] | None = None,
        liquidations: list[Liquidation] | None = None,
        latest: dict[str, Candle] | None = None,
    ) -> None:
        self._candles = candles or []
        self._symbols = symbols or []
        self._summaries = summaries or []
        self._screener_series = screener_series or {}
        self._prints = prints or []
        self._depth = depth or []
        self._liquidations = liquidations or []
        self._latest = latest or {}
        self.calls: list[tuple] = []
        self.search_calls: list[tuple] = []
        self.screener_calls: list[tuple] = []
        self.print_calls: list[tuple] = []
        self.depth_calls: list[tuple] = []
        self.liquidation_calls: list[tuple] = []
        self.latest_calls: list[tuple] = []

    async def candles(self, tenant_id, symbol, interval, from_ms, to_ms):
        self.calls.append((tenant_id, symbol, interval, from_ms, to_ms))
        return [c for c in self._candles if from_ms <= c.open_time_ms <= to_ms]

    async def screener_candles(self, tenant_id, interval, from_ms, to_ms):
        self.screener_calls.append((tenant_id, interval, from_ms, to_ms))
        return {
            symbol: [c for c in candles if from_ms <= c.open_time_ms <= to_ms]
            for symbol, candles in self._screener_series.items()
        }

    async def large_prints(
        self, tenant_id, symbol, from_ms, to_ms, min_notional, limit
    ):
        self.print_calls.append(
            (tenant_id, symbol, from_ms, to_ms, min_notional, limit)
        )
        return [
            print_
            for print_ in self._prints
            if from_ms <= print_.ts_ms <= to_ms
            and print_.notional >= min_notional
        ][:limit]

    async def symbols(self, tenant_id):
        return list(self._symbols)

    async def depth(self, tenant_id, symbol, limit):
        self.depth_calls.append((tenant_id, symbol, limit))
        return list(self._depth)[-limit:]

    async def liquidations(self, tenant_id, symbol, limit):
        self.liquidation_calls.append((tenant_id, symbol, limit))
        return [row for row in self._liquidations if row.symbol == symbol][-limit:]

    async def search_symbols(self, tenant_id, query, limit):
        self.search_calls.append((tenant_id, query, limit))
        return list(self._summaries)

    async def latest_candles(self, tenant_id, symbols, interval):
        self.latest_calls.append((tenant_id, list(symbols), interval))
        return {s: c for s, c in self._latest.items() if s in symbols}


@pytest.fixture
def read_repo() -> FakeReadRepository:
    return FakeReadRepository()
