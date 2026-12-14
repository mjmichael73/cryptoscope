"""gRPC surface for the query service.

The servicer is a thin adapter over the same QueryService the REST routes use.
It runs the async use cases on the service event loop from the grpc.aio server
so both surfaces share one code path.
"""

from __future__ import annotations

import grpc
from cryptoscope_proto.cryptoscope.v1 import common_pb2, query_pb2, query_pb2_grpc

from app.api.grpc_auth import InternalAuthInterceptor
from app.domain.errors import ValidationError
from app.domain.service import QueryService

_INTERVAL_NAMES = {
    common_pb2.INTERVAL_1M: "1m",
    common_pb2.INTERVAL_5M: "5m",
    common_pb2.INTERVAL_1H: "1h",
    common_pb2.INTERVAL_1D: "1d",
}


def _interval_name(value: int) -> str:
    return _INTERVAL_NAMES.get(value, "1m")


class QueryServicer(query_pb2_grpc.QueryServiceServicer):
    def __init__(self, service: QueryService) -> None:
        self._service = service

    async def GetCandles(self, request, context):
        try:
            candles = await self._service.get_candles(
                request.tenant_id,
                request.symbol,
                _interval_name(request.interval),
                request.from_ms,
                request.to_ms,
            )
        except ValidationError as exc:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))
        return query_pb2.GetCandlesResponse(
            candles=[
                query_pb2.Candle(
                    open_time=c.open_time_ms,
                    open=c.open,
                    high=c.high,
                    low=c.low,
                    close=c.close,
                    volume=c.volume,
                    buy_volume=c.buy_volume,
                )
                for c in candles
            ]
        )

    async def GetIndicator(self, request, context):
        try:
            points = await self._service.get_indicator(
                request.tenant_id,
                request.symbol,
                _interval_name(request.interval),
                request.type,
                request.period,
                0,
                2**63 - 1,
            )
        except ValidationError as exc:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))
        return query_pb2.GetIndicatorResponse(
            points=[
                query_pb2.IndicatorPoint(time=p.time_ms, value=p.value) for p in points
            ]
        )

    async def ListSymbols(self, request, context):
        symbols = await self._service.list_symbols(request.tenant_id)
        return query_pb2.ListSymbolsResponse(symbols=symbols)

    async def SearchSymbols(self, request, context):
        try:
            summaries = await self._service.search_symbols(
                request.tenant_id, request.query, request.limit
            )
        except ValidationError as exc:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))
        return query_pb2.SearchSymbolsResponse(
            symbols=[
                query_pb2.SymbolSummary(
                    symbol=s.symbol,
                    first_open_time_ms=s.first_open_time_ms,
                    last_open_time_ms=s.last_open_time_ms,
                    candle_count=s.candle_count,
                    intervals=s.intervals,
                )
                for s in summaries
            ]
        )

    async def GetDepth(self, request, context):
        try:
            snapshots = await self._service.get_depth(
                request.tenant_id, request.symbol, request.limit or 60
            )
        except ValidationError as exc:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))
        return query_pb2.GetDepthResponse(
            symbol=request.symbol.strip().upper(),
            snapshots=[
                query_pb2.DepthSnapshot(
                    ts_ms=snapshot.ts_ms,
                    source=snapshot.source,
                    bids=[
                        query_pb2.DepthLevel(price=level.price, size=level.size)
                        for level in snapshot.bids
                    ],
                    asks=[
                        query_pb2.DepthLevel(price=level.price, size=level.size)
                        for level in snapshot.asks
                    ],
                    imbalance=snapshot.imbalance,
                )
                for snapshot in snapshots
            ],
        )


async def serve_grpc(
    service: QueryService, port: int, internal_auth_token: str = ""
) -> grpc.aio.Server:
    interceptors = (
        [InternalAuthInterceptor(internal_auth_token)] if internal_auth_token else []
    )
    server = grpc.aio.server(interceptors=interceptors)
    query_pb2_grpc.add_QueryServiceServicer_to_server(QueryServicer(service), server)
    server.add_insecure_port(f"[::]:{port}")
    await server.start()
    return server
