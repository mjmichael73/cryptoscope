"""ClickHouse row mapping and connection-pool behavior without a server.

The SQL itself is exercised against a real ClickHouse by
``test_screener_clickhouse.py`` (integration). These tests pin the Python
side: parameter names, row-to-model mapping, pool rotation, and cleanup.
"""

from __future__ import annotations

import asyncio
import threading
import time

from app.domain.models import Candle, LargePrint, SymbolSummary
from app.infra import clickhouse_repo
from app.infra.clickhouse_repo import (
    CHConfig,
    ClickHousePool,
    ClickHouseReadRepository,
)


class FakePool:
    def __init__(self, rows):
        self.rows = rows
        self.queries: list[tuple[str, dict[str, object]]] = []

    async def query(self, q, params):
        self.queries.append((q, params))
        return self.rows


# --- repository mapping -------------------------------------------------------


async def test_candles_maps_rows_and_params():
    pool = FakePool([(1000, 1.0, 2.0, 0.5, 1.5, 10.0, 4.0)])
    repo = ClickHouseReadRepository(pool)

    candles = await repo.candles("t1", "BTCUSDT", "1m", 1000, 2000)

    assert candles == [
        Candle(
            open_time_ms=1000,
            open=1.0,
            high=2.0,
            low=0.5,
            close=1.5,
            volume=10.0,
            buy_volume=4.0,
        )
    ]
    assert pool.queries[0][1] == {
        "tenant_id": "t1",
        "symbol": "BTCUSDT",
        "interval": "1m",
        "from_ms": 1000,
        "to_ms": 2000,
    }


async def test_screener_candles_groups_by_symbol_in_order():
    pool = FakePool(
        [
            ("BTCUSDT", 1000, 1.0, 1.0, 1.0, 1.0, 1.0, 0.5),
            ("ETHUSDT", 1000, 2.0, 2.0, 2.0, 2.0, 2.0, 1.0),
            ("BTCUSDT", 2000, 1.5, 1.5, 1.5, 1.5, 1.5, 0.7),
        ]
    )
    repo = ClickHouseReadRepository(pool)

    series = await repo.screener_candles("t1", "1m", 1000, 2000)

    assert list(series) == ["BTCUSDT", "ETHUSDT"]
    assert [c.open_time_ms for c in series["BTCUSDT"]] == [1000, 2000]
    assert series["ETHUSDT"][0].buy_volume == 1.0
    assert pool.queries[0][1] == {
        "tenant_id": "t1",
        "interval": "1m",
        "from_ms": 1000,
        "to_ms": 2000,
    }


async def test_large_prints_maps_rows():
    pool = FakePool([(1000, 2.0, 3.0, 1, 6.0), (2000, 4.0, 5.0, 0, 20.0)])
    repo = ClickHouseReadRepository(pool)

    prints = await repo.large_prints("t1", "BTCUSDT", 1000, 2000, 5.0, 10)

    assert prints == [
        LargePrint(ts_ms=1000, price=2.0, size=3.0, buy=True, notional=6.0),
        LargePrint(ts_ms=2000, price=4.0, size=5.0, buy=False, notional=20.0),
    ]
    assert pool.queries[0][1]["min_notional"] == 5.0
    assert pool.queries[0][1]["limit"] == 10


async def test_symbols_maps_rows():
    repo = ClickHouseReadRepository(FakePool([("BTCUSDT",), ("ETHUSDT",)]))

    assert await repo.symbols("t1") == ["BTCUSDT", "ETHUSDT"]


async def test_search_symbols_maps_summaries():
    pool = FakePool([("BTCUSDT", 1000, 2000, 3, ["5m", "1m"])])
    repo = ClickHouseReadRepository(pool)

    summaries = await repo.search_symbols("t1", "btc", 50)

    assert summaries == [
        SymbolSummary(
            symbol="BTCUSDT",
            first_open_time_ms=1000,
            last_open_time_ms=2000,
            candle_count=3,
            intervals=["1m", "5m"],
        )
    ]
    assert pool.queries[0][1] == {
        "tenant_id": "t1",
        "pattern": "%btc%",
        "limit": 50,
    }


async def test_search_symbols_escapes_like_wildcards():
    pool = FakePool([])
    repo = ClickHouseReadRepository(pool)

    await repo.search_symbols("t1", "a%b_c\\d", 10)

    assert pool.queries[0][1]["pattern"] == "%a\\%b\\_c\\\\d%"


# --- connection pool ---------------------------------------------------------


class FakeResult:
    def __init__(self, rows):
        self.result_rows = rows


class FakeClient:
    def __init__(self, rows=None):
        self.rows = rows or []
        self.calls: list[tuple[str, dict[str, object] | None]] = []
        self.closed = False
        self._lock = threading.Lock()
        self._active = 0
        self.max_active = 0

    def query(self, q, parameters=None):
        with self._lock:
            self._active += 1
            self.max_active = max(self.max_active, self._active)
        time.sleep(0.02)
        with self._lock:
            self._active -= 1
        self.calls.append((q, parameters))
        return FakeResult(self.rows)

    def close(self):
        self.closed = True


def make_pool(monkeypatch, clients: list[FakeClient]) -> ClickHousePool:
    created = iter(clients)
    monkeypatch.setattr(
        clickhouse_repo.clickhouse_connect,
        "get_client",
        lambda **kwargs: next(created),
    )
    return ClickHousePool(
        CHConfig(host="h", port=1, database="d", user="u", password="p"),
        size=len(clients),
    )


async def test_pool_query_returns_result_rows(monkeypatch):
    client = FakeClient(rows=[(1, "a")])
    pool = make_pool(monkeypatch, [client])

    rows = await pool.query("SELECT 1", {"x": 1})

    assert rows == [(1, "a")]
    assert client.calls == [("SELECT 1", {"x": 1})]


async def test_pool_round_robins_clients(monkeypatch):
    clients = [FakeClient(), FakeClient()]
    pool = make_pool(monkeypatch, clients)

    await pool.query("q1", {})
    await pool.query("q2", {})

    assert [len(client.calls) for client in clients] == [1, 1]


async def test_pool_serializes_queries_on_one_client(monkeypatch):
    client = FakeClient()
    pool = make_pool(monkeypatch, [client])

    await asyncio.gather(pool.query("q1", {}), pool.query("q2", {}))

    assert client.max_active == 1


async def test_pool_close_closes_every_client(monkeypatch):
    clients = [FakeClient(), FakeClient()]
    pool = make_pool(monkeypatch, clients)

    pool.close()

    assert all(client.closed for client in clients)


async def test_depth_maps_rows_oldest_first_and_collapses_duplicates():
    pool = FakePool(
        [
            (2000, "binance", [100.0], [1.0], [101.0], [2.0]),
            (2000, "binance", [100.0], [1.0], [101.0], [2.0]),
            (1000, "binance", [99.0, 98.0], [3.0, 4.0], [100.0], [5.0]),
        ]
    )
    repo = ClickHouseReadRepository(pool)

    snapshots = await repo.depth("t1", "BTCUSDT", 10)

    assert [snapshot.ts_ms for snapshot in snapshots] == [1000, 2000]
    assert [level.price for level in snapshots[0].bids] == [99.0, 98.0]
    assert snapshots[1].asks[0].size == 2.0
    assert pool.queries[0][1] == {"tenant_id": "t1", "symbol": "BTCUSDT", "limit": 10}
