"""Integration tests: the screener read against a real ClickHouse.

These cover what the unit tests cannot, because those replace the repository
with an in-memory fake: the SQL in ``ClickHouseReadRepository.screener_candles``
and the read window that ``QueryService.screener`` derives, together.

They are marked ``integration`` and deselected from the default run because they
need a live server. Run them with ``make test-query-integration``, which starts a
ClickHouse container and points these tests at it.
"""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import AsyncIterator, Iterator

import clickhouse_connect
import pytest
from clickhouse_connect.driver.client import Client

from app.domain.service import QueryService, ScreenerResult
from app.infra.clickhouse_repo import (
    CHConfig,
    ClickHousePool,
    ClickHouseReadRepository,
)

pytestmark = pytest.mark.integration

HOUR_MS = 3_600_000
DAY_MS = 86_400_000
# Seven days of hourly bars plus the one padding bar the service adds so the
# longest return has a base candle.
READ_WINDOW_MS = 7 * DAY_MS + HOUR_MS

HOST = os.environ.get("CLICKHOUSE_HOST", "localhost")
PORT = int(os.environ.get("CLICKHOUSE_HTTP_PORT", "8123"))
USER = os.environ.get("CLICKHOUSE_USER", "cryptoscope")
PASSWORD = os.environ.get("CLICKHOUSE_PASSWORD", "cryptoscope")
DATABASE = os.environ.get("CLICKHOUSE_DB", "cryptoscope_screener_test")

COLUMNS = [
    "tenant_id",
    "symbol",
    "interval",
    "open_time",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "buy_volume",
    "trade_count",
]

# The same shape the stream processor creates, so these tests fail if the
# reader and the writer ever disagree about the candle table.
CREATE_TABLE = """
    CREATE TABLE IF NOT EXISTS candles (
        tenant_id   String,
        symbol      String,
        interval    String,
        open_time   Int64,
        open        Float64,
        high        Float64,
        low         Float64,
        close       Float64,
        volume      Float64,
        buy_volume  Float64,
        trade_count Int32
    ) ENGINE = ReplacingMergeTree()
    ORDER BY (tenant_id, symbol, interval, open_time)
"""


@pytest.fixture(scope="module")
def client() -> Iterator[Client]:
    """A client on a database this suite owns, or a skip when nothing listens."""
    try:
        admin = clickhouse_connect.get_client(
            host=HOST, port=PORT, username=USER, password=PASSWORD
        )
    except Exception as exc:  # noqa: BLE001 - any connect failure means "no server"
        pytest.skip(f"ClickHouse not reachable at {HOST}:{PORT}: {exc}")
    admin.command(f"CREATE DATABASE IF NOT EXISTS `{DATABASE}`")
    admin.close()

    client = clickhouse_connect.get_client(
        host=HOST, port=PORT, database=DATABASE, username=USER, password=PASSWORD
    )
    client.command(CREATE_TABLE)
    try:
        yield client
    finally:
        client.close()


@pytest.fixture
async def repo() -> AsyncIterator[ClickHouseReadRepository]:
    """The real repository, per test so its pool belongs to that test's loop."""
    pool = ClickHousePool(CHConfig(HOST, PORT, DATABASE, USER, PASSWORD), size=1)
    try:
        yield ClickHouseReadRepository(pool)
    finally:
        pool.close()


def _aligned_hour() -> int:
    """The start of the current hour, so the window boundary is a bar boundary."""
    return int(time.time() * 1000) // HOUR_MS * HOUR_MS


def _insert(
    client: Client,
    tenant_id: str,
    symbol: str,
    interval: str,
    closes: list[float],
    end_ms: int,
    volumes: list[float] | None = None,
) -> None:
    """Insert bars one hour apart, the last one an hour before ``end_ms``."""
    volumes = volumes or [1.0] * len(closes)
    start_ms = end_ms - len(closes) * HOUR_MS
    rows = [
        [
            tenant_id,
            symbol,
            interval,
            start_ms + i * HOUR_MS,
            close,
            close,
            close,
            close,
            volumes[i],
            0.0,
            1,
        ]
        for i, close in enumerate(closes)
    ]
    client.insert("candles", rows, column_names=COLUMNS)


async def _screener(repo: ClickHouseReadRepository, tenant: str, end_ms: int) -> ScreenerResult:
    return await QueryService(repo).screener(tenant, "1h", 7, 2.0, to_ms=end_ms)


async def test_read_returns_every_tracked_symbol_ordered_by_time(
    client: Client, repo: ClickHouseReadRepository
) -> None:
    tenant = str(uuid.uuid4())
    other_tenant = str(uuid.uuid4())
    end_ms = _aligned_hour()
    rising = [100.0 + i for i in range(200)]

    _insert(client, tenant, "AAA", "1h", rising, end_ms)
    _insert(client, tenant, "BBB", "1h", [100.0 - i * 0.1 for i in range(200)], end_ms)
    # Decoys a query with a missing filter would leak into the result: the same
    # symbol at a finer interval, and another tenant's symbol.
    _insert(client, tenant, "AAA", "5m", [1.0] * 200, end_ms)
    _insert(client, other_tenant, "CCC", "1h", rising, end_ms)

    series = await repo.screener_candles(
        tenant, "1h", end_ms - READ_WINDOW_MS, end_ms
    )

    assert sorted(series) == ["AAA", "BBB"]
    for candles in series.values():
        assert [c.open_time_ms for c in candles] == sorted(
            c.open_time_ms for c in candles
        )
    # Only the padded window is read: 7 days of hourly bars plus the base bar.
    assert series["AAA"][0].open_time_ms == end_ms - READ_WINDOW_MS
    assert len(series["AAA"]) == READ_WINDOW_MS // HOUR_MS
    assert series["AAA"][0].close == 131.0
    assert series["AAA"][-1].close == 299.0


async def test_screener_ranks_and_measures_returns_over_the_read_window(
    client: Client, repo: ClickHouseReadRepository
) -> None:
    tenant = str(uuid.uuid4())
    end_ms = _aligned_hour()
    _insert(client, tenant, "AAA", "1h", [100.0 + i for i in range(200)], end_ms)
    _insert(
        client, tenant, "BBB", "1h", [100.0 - i * 0.1 for i in range(200)], end_ms
    )

    result = await _screener(repo, tenant, end_ms)

    assert [row.symbol for row in result.rows] == ["AAA", "BBB"]
    strong = result.rows[0]
    assert strong.close == 299.0
    # These numbers only hold if the padded base bar is in the read range: the
    # 7-day lookback needs the close of 131 that sits one bar outside 7 days.
    assert strong.return_1h_pct == pytest.approx((299.0 - 298.0) / 298.0 * 100.0)
    assert strong.return_24h_pct == pytest.approx((299.0 - 275.0) / 275.0 * 100.0)
    assert strong.return_7d_pct == pytest.approx((299.0 - 131.0) / 131.0 * 100.0)
    assert strong.rsi is not None and strong.rsi > 50
    assert strong.atr_pct is not None
    assert len(strong.sparkline) == 30
    assert strong.sparkline[-1] == 299.0

    weak = result.rows[1]
    assert weak.return_24h_pct is not None and weak.return_24h_pct < 0


async def test_screener_flags_a_volume_spike_from_stored_candles(
    client: Client, repo: ClickHouseReadRepository
) -> None:
    tenant = str(uuid.uuid4())
    end_ms = _aligned_hour()
    volumes = [1.0, 3.0] * 99 + [50.0]
    closes = [100.0 + i for i in range(len(volumes))]
    _insert(client, tenant, "AAA", "1h", closes, end_ms, volumes)

    result = await _screener(repo, tenant, end_ms)

    row = result.rows[0]
    assert "volume" in row.anomalies
    assert row.volume_zscore is not None and row.volume_zscore > 2


async def test_screener_is_empty_for_a_tenant_without_candles(
    client: Client, repo: ClickHouseReadRepository
) -> None:
    del client  # the schema comes from the module fixture
    result = await _screener(repo, str(uuid.uuid4()), _aligned_hour())

    assert result.rows == []

