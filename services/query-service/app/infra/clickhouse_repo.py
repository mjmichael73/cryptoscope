from __future__ import annotations

import asyncio
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import clickhouse_connect
from clickhouse_connect.driver.client import Client

from app.domain.models import (
    Candle,
    DepthLevel,
    DepthSnapshot,
    LargePrint,
    Liquidation,
    SymbolSummary,
)


@dataclass
class CHConfig:
    host: str
    port: int
    database: str
    user: str
    password: str


class _ClientSlot:
    def __init__(self, client: Client) -> None:
        self.client = client
        self.lock = threading.Lock()


class ClickHousePool:
    def __init__(self, config: CHConfig, size: int = 4) -> None:
        self._slots = [
            _ClientSlot(
                clickhouse_connect.get_client(
                    host=config.host,
                    port=config.port,
                    database=config.database,
                    username=config.user,
                    password=config.password,
                )
            )
            for _ in range(size)
        ]
        self._sem = asyncio.Semaphore(size)
        self._next = 0

    async def query(
        self, q: str, params: dict[str, object]
    ) -> Sequence[Sequence[Any]]:
        async with self._sem:
            slot = self._acquire()
            try:
                return await asyncio.to_thread(self._run, slot, q, params)
            finally:
                slot.lock.release()

    def _acquire(self) -> _ClientSlot:
        for _ in range(len(self._slots)):
            slot = self._slots[self._next]
            self._next = (self._next + 1) % len(self._slots)
            if slot.lock.acquire(blocking=False):
                return slot
        slot = self._slots[self._next]
        self._next = (self._next + 1) % len(self._slots)
        slot.lock.acquire(blocking=True)
        return slot

    @staticmethod
    def _run(
        slot: _ClientSlot, q: str, params: dict[str, object]
    ) -> Sequence[Sequence[Any]]:
        return slot.client.query(q, parameters=params).result_rows

    def close(self) -> None:
        for slot in self._slots:
            slot.client.close()


class ClickHouseReadRepository:
    def __init__(self, pool: ClickHousePool) -> None:
        self._pool = pool

    async def candles(
        self, tenant_id: str, symbol: str, interval: str, from_ms: int, to_ms: int
    ) -> list[Candle]:
        query = """
            SELECT open_time, open, high, low, close, volume, buy_volume
            FROM candles
            WHERE tenant_id = %(tenant_id)s
              AND symbol = %(symbol)s
              AND interval = %(interval)s
              AND open_time BETWEEN %(from_ms)s AND %(to_ms)s
            ORDER BY open_time
        """
        params = {
            "tenant_id": tenant_id,
            "symbol": symbol,
            "interval": interval,
            "from_ms": from_ms,
            "to_ms": to_ms,
        }
        rows = await self._pool.query(query, params)
        return [
            Candle(
                open_time_ms=int(row[0]),
                open=float(row[1]),
                high=float(row[2]),
                low=float(row[3]),
                close=float(row[4]),
                volume=float(row[5]),
                buy_volume=float(row[6]),
            )
            for row in rows
        ]

    async def latest_candles(
        self, tenant_id: str, symbols: list[str], interval: str
    ) -> dict[str, Candle]:
        """The newest candle per symbol in one query.

        ``LIMIT 1 BY symbol`` takes the first row of each symbol after the
        descending sort, so a portfolio valuation costs one read instead of
        one per holding.
        """
        if not symbols:
            return {}
        query = """
            SELECT symbol, open_time, open, high, low, close, volume, buy_volume
            FROM candles
            WHERE tenant_id = %(tenant_id)s
              AND interval = %(interval)s
              AND symbol IN %(symbols)s
            ORDER BY symbol, open_time DESC
            LIMIT 1 BY symbol
        """
        params: dict[str, object] = {
            "tenant_id": tenant_id,
            "interval": interval,
            "symbols": symbols,
        }
        rows = await self._pool.query(query, params)
        return {
            str(row[0]): Candle(
                open_time_ms=int(row[1]),
                open=float(row[2]),
                high=float(row[3]),
                low=float(row[4]),
                close=float(row[5]),
                volume=float(row[6]),
                buy_volume=float(row[7]),
            )
            for row in rows
        }

    async def screener_candles(
        self, tenant_id: str, interval: str, from_ms: int, to_ms: int
    ) -> dict[str, list[Candle]]:
        """Every tracked symbol's candles for one interval, in a single query.

        The screener needs all symbols at once, so the range is read with one
        scan grouped by symbol rather than one query per symbol.
        """
        query = """
            SELECT symbol, open_time, open, high, low, close, volume, buy_volume
            FROM candles
            WHERE tenant_id = %(tenant_id)s
              AND interval = %(interval)s
              AND open_time BETWEEN %(from_ms)s AND %(to_ms)s
            ORDER BY symbol, open_time
        """
        params = {
            "tenant_id": tenant_id,
            "interval": interval,
            "from_ms": from_ms,
            "to_ms": to_ms,
        }
        rows = await self._pool.query(query, params)
        series: dict[str, list[Candle]] = {}
        for row in rows:
            series.setdefault(str(row[0]), []).append(
                Candle(
                    open_time_ms=int(row[1]),
                    open=float(row[2]),
                    high=float(row[3]),
                    low=float(row[4]),
                    close=float(row[5]),
                    volume=float(row[6]),
                    buy_volume=float(row[7]),
                )
            )
        return series

    async def depth(
        self, tenant_id: str, symbol: str, limit: int
    ) -> list[DepthSnapshot]:
        """The newest ``limit`` book snapshots for one symbol, oldest first.

        ReplacingMergeTree can still hold duplicate rows for a key until a
        merge runs, so duplicates are collapsed by timestamp here instead of
        paying for FINAL on every read.
        """
        query = """
            SELECT ts_millis, source, bid_prices, bid_sizes, ask_prices, ask_sizes
            FROM order_book_snapshots
            WHERE tenant_id = %(tenant_id)s
              AND symbol = %(symbol)s
            ORDER BY ts_millis DESC
            LIMIT %(limit)s
        """
        params = {"tenant_id": tenant_id, "symbol": symbol, "limit": limit}
        rows = await self._pool.query(query, params)
        snapshots: dict[int, DepthSnapshot] = {}
        for row in rows:
            ts_ms = int(row[0])
            if ts_ms in snapshots:
                continue
            snapshots[ts_ms] = DepthSnapshot(
                ts_ms=ts_ms,
                source=str(row[1]),
                bids=[
                    DepthLevel(price=float(price), size=float(size))
                    for price, size in zip(row[2], row[3], strict=True)
                ],
                asks=[
                    DepthLevel(price=float(price), size=float(size))
                    for price, size in zip(row[4], row[5], strict=True)
                ],
            )
        return [snapshots[ts] for ts in sorted(snapshots)]

    async def liquidations(
        self, tenant_id: str, symbol: str, limit: int
    ) -> list[Liquidation]:
        """The newest ``limit`` forced orders for one symbol, oldest first.

        ReplacingMergeTree can still hold duplicate rows for a key until a
        merge runs, so duplicates are collapsed here instead of paying for
        FINAL on every read.
        """
        query = """
            SELECT ts_millis, source, side, price, size
            FROM liquidations
            WHERE tenant_id = %(tenant_id)s
              AND symbol = %(symbol)s
            ORDER BY ts_millis DESC
            LIMIT %(limit)s
        """
        params = {"tenant_id": tenant_id, "symbol": symbol, "limit": limit}
        rows = await self._pool.query(query, params)
        seen: set[tuple] = set()
        liquidations: list[Liquidation] = []
        for row in rows:
            identity = (int(row[0]), str(row[1]), str(row[2]), float(row[3]), float(row[4]))
            if identity in seen:
                continue
            seen.add(identity)
            liquidations.append(
                Liquidation(
                    symbol=symbol,
                    ts_ms=identity[0],
                    source=identity[1],
                    side=identity[2],
                    price=identity[3],
                    size=identity[4],
                )
            )
        return sorted(liquidations, key=lambda row: row.ts_ms)

    async def large_prints(
        self,
        tenant_id: str,
        symbol: str,
        from_ms: int,
        to_ms: int,
        min_notional: float,
        limit: int,
    ) -> list[LargePrint]:
        query = """
            SELECT ts_millis, price, size, buy, notional
            FROM large_prints
            WHERE tenant_id = %(tenant_id)s
              AND symbol = %(symbol)s
              AND ts_millis BETWEEN %(from_ms)s AND %(to_ms)s
              AND notional >= %(min_notional)s
            ORDER BY ts_millis
            LIMIT %(limit)s
        """
        params = {
            "tenant_id": tenant_id,
            "symbol": symbol,
            "from_ms": from_ms,
            "to_ms": to_ms,
            "min_notional": min_notional,
            "limit": limit,
        }
        rows = await self._pool.query(query, params)
        return [
            LargePrint(
                ts_ms=int(row[0]),
                price=float(row[1]),
                size=float(row[2]),
                buy=bool(row[3]),
                notional=float(row[4]),
            )
            for row in rows
        ]

    async def symbols(self, tenant_id: str) -> list[str]:
        query = """
            SELECT DISTINCT symbol
            FROM candles
            WHERE tenant_id = %(tenant_id)s
            ORDER BY symbol
        """
        rows = await self._pool.query(query, {"tenant_id": tenant_id})
        return [str(row[0]) for row in rows]

    async def search_symbols(
        self, tenant_id: str, query: str, limit: int
    ) -> list[SymbolSummary]:
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        query_sql = """
            SELECT
                symbol,
                min(open_time) AS first_open_time,
                max(open_time) AS last_open_time,
                count() AS candle_count,
                groupUniqArray(interval) AS intervals
            FROM candles
            WHERE tenant_id = %(tenant_id)s
              AND symbol ILIKE %(pattern)s
            GROUP BY symbol
            ORDER BY symbol
            LIMIT %(limit)s
        """
        rows = await self._pool.query(
            query_sql,
            {"tenant_id": tenant_id, "pattern": pattern, "limit": limit},
        )
        return [
            SymbolSummary(
                symbol=str(row[0]),
                first_open_time_ms=int(row[1]),
                last_open_time_ms=int(row[2]),
                candle_count=int(row[3]),
                intervals=sorted(str(i) for i in row[4]),
            )
            for row in rows
        ]
