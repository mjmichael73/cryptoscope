"""Read repository port.

The query use cases depend on this interface, so they can be tested against an
in-memory fake without a running ClickHouse.
"""

from __future__ import annotations

from typing import Protocol

from app.domain.footprint import RawTick
from app.domain.models import Candle, DepthSnapshot, LargePrint, Liquidation, SymbolSummary


class ReadRepository(Protocol):
    async def candles(
        self, tenant_id: str, symbol: str, interval: str, from_ms: int, to_ms: int
    ) -> list[Candle]: ...

    async def latest_candles(
        self, tenant_id: str, symbols: list[str], interval: str
    ) -> dict[str, Candle]:
        """The newest candle per requested symbol, keyed by symbol."""
        ...

    async def depth(
        self, tenant_id: str, symbol: str, limit: int
    ) -> list[DepthSnapshot]: ...

    async def screener_candles(
        self, tenant_id: str, interval: str, from_ms: int, to_ms: int
    ) -> dict[str, list[Candle]]: ...

    async def large_prints(
        self,
        tenant_id: str,
        symbol: str,
        from_ms: int,
        to_ms: int,
        min_notional: float,
        limit: int,
    ) -> list[LargePrint]: ...

    async def liquidations(
        self, tenant_id: str, symbol: str, limit: int
    ) -> list[Liquidation]: ...

    async def symbols(self, tenant_id: str) -> list[str]: ...

    async def search_symbols(
        self, tenant_id: str, query: str, limit: int
    ) -> list[SymbolSummary]: ...


class TickRepository(Protocol):
    """Port over the raw-tick archive (MongoDB in production).

    Kept separate from :class:`ReadRepository` because the candle store and the
    tick archive are different databases, and a deployment may run without the
    latter.
    """

    async def raw_ticks(
        self, tenant_id: str, symbol: str, from_ms: int, to_ms: int
    ) -> list[RawTick]: ...
