"""gRPC servicer: proto mapping and INVALID_ARGUMENT translation."""

from __future__ import annotations

import grpc
import pytest
from cryptoscope_proto.cryptoscope.v1 import common_pb2, query_pb2

from app.api.grpc_server import QueryServicer, _interval_name, serve_grpc
from app.domain.models import DepthLevel, DepthSnapshot, SymbolSummary
from app.domain.service import QueryService
from tests.conftest import TENANT_ID, FakeReadRepository, make_candles


class Aborted(Exception):
    def __init__(self, code, details):
        super().__init__(details)
        self.code = code
        self.details = details


class FakeContext:
    async def abort(self, code, details):
        raise Aborted(code, details)


def _servicer(repo: FakeReadRepository | None = None) -> QueryServicer:
    return QueryServicer(QueryService(repo or FakeReadRepository()))


async def test_get_candles_maps_candles():
    repo = FakeReadRepository(candles=make_candles([100.0, 101.0]))
    request = query_pb2.GetCandlesRequest(
        tenant_id=TENANT_ID,
        symbol="btcusdt",
        interval=common_pb2.INTERVAL_1M,
        from_ms=0,
        to_ms=10**15,
    )

    response = await _servicer(repo).GetCandles(request, FakeContext())

    assert [c.close for c in response.candles] == [100.0, 101.0]
    assert response.candles[0].open_time == 0
    assert repo.calls[0][1] == "BTCUSDT"


async def test_get_candles_aborts_on_validation_error():
    request = query_pb2.GetCandlesRequest(
        tenant_id=TENANT_ID,
        symbol="BTCUSDT",
        interval=common_pb2.INTERVAL_1M,
        from_ms=10,
        to_ms=1,
    )
    context = FakeContext()

    with pytest.raises(Aborted) as aborted:
        await _servicer().GetCandles(request, context)

    assert aborted.value.code == grpc.StatusCode.INVALID_ARGUMENT
    assert "from_ms" in aborted.value.details


async def test_get_indicator_maps_points():
    repo = FakeReadRepository(candles=make_candles([1.0, 2.0, 3.0]))
    request = query_pb2.GetIndicatorRequest(
        tenant_id=TENANT_ID,
        symbol="BTCUSDT",
        interval=common_pb2.INTERVAL_1M,
        type="sma",
        period=2,
    )

    response = await _servicer(repo).GetIndicator(request, FakeContext())

    assert [p.value for p in response.points] == [1.5, 2.5]
    assert [p.time for p in response.points] == [60_000, 120_000]


async def test_get_indicator_aborts_on_unknown_type():
    request = query_pb2.GetIndicatorRequest(
        tenant_id=TENANT_ID,
        symbol="BTCUSDT",
        interval=common_pb2.INTERVAL_1M,
        type="nope",
        period=14,
    )

    with pytest.raises(Aborted) as aborted:
        await _servicer().GetIndicator(request, FakeContext())

    assert aborted.value.code == grpc.StatusCode.INVALID_ARGUMENT
    assert "nope" in aborted.value.details


async def test_list_symbols_returns_symbols():
    repo = FakeReadRepository(symbols=["BTCUSDT", "ETHUSDT"])
    request = query_pb2.ListSymbolsRequest(tenant_id=TENANT_ID)

    response = await _servicer(repo).ListSymbols(request, FakeContext())

    assert list(response.symbols) == ["BTCUSDT", "ETHUSDT"]


async def test_search_symbols_maps_summaries():
    summary = SymbolSummary(
        symbol="BTCUSDT",
        first_open_time_ms=1000,
        last_open_time_ms=2000,
        candle_count=3,
        intervals=["1m", "5m"],
    )
    repo = FakeReadRepository(summaries=[summary])
    request = query_pb2.SearchSymbolsRequest(
        tenant_id=TENANT_ID, query=" btc ", limit=10
    )

    response = await _servicer(repo).SearchSymbols(request, FakeContext())

    assert response.symbols[0].symbol == "BTCUSDT"
    assert response.symbols[0].candle_count == 3
    assert list(response.symbols[0].intervals) == ["1m", "5m"]
    assert repo.search_calls == [(TENANT_ID, "BTC", 10)]


async def test_search_symbols_aborts_on_bad_limit():
    request = query_pb2.SearchSymbolsRequest(tenant_id=TENANT_ID, query="btc", limit=0)

    with pytest.raises(Aborted) as aborted:
        await _servicer().SearchSymbols(request, FakeContext())

    assert aborted.value.code == grpc.StatusCode.INVALID_ARGUMENT


async def test_get_depth_maps_snapshots():
    snapshot = DepthSnapshot(
        ts_ms=1000,
        source="binance",
        bids=[DepthLevel(price=100.0, size=2.0)],
        asks=[DepthLevel(price=101.0, size=1.0)],
    )
    repo = FakeReadRepository(depth=[snapshot])
    request = query_pb2.GetDepthRequest(tenant_id=TENANT_ID, symbol="btcusdt", limit=10)

    response = await _servicer(repo).GetDepth(request, FakeContext())

    assert response.symbol == "BTCUSDT"
    assert response.snapshots[0].ts_ms == 1000
    assert response.snapshots[0].source == "binance"
    assert response.snapshots[0].bids[0].price == 100.0
    assert response.snapshots[0].asks[0].size == 1.0
    assert response.snapshots[0].imbalance == pytest.approx(1.0 / 3.0)
    assert repo.depth_calls == [(TENANT_ID, "BTCUSDT", 10)]


async def test_get_depth_defaults_limit_and_aborts_on_empty_symbol():
    request = query_pb2.GetDepthRequest(tenant_id=TENANT_ID, symbol=" ", limit=0)

    with pytest.raises(Aborted) as aborted:
        await _servicer().GetDepth(request, FakeContext())

    assert aborted.value.code == grpc.StatusCode.INVALID_ARGUMENT


def test_interval_name_maps_known_values_and_defaults_to_1m():
    assert _interval_name(common_pb2.INTERVAL_1M) == "1m"
    assert _interval_name(common_pb2.INTERVAL_5M) == "5m"
    assert _interval_name(common_pb2.INTERVAL_1H) == "1h"
    assert _interval_name(common_pb2.INTERVAL_1D) == "1d"
    assert _interval_name(999) == "1m"


async def test_serve_grpc_starts_and_stops():
    server = await serve_grpc(
        QueryService(FakeReadRepository()), port=0, internal_auth_token="token"
    )

    assert server is not None
    await server.stop(0)
