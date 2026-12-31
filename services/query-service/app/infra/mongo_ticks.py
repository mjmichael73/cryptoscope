"""Raw-tick archive reader backed by MongoDB.

The stream processor writes one document per symbol per second to
``raw_ticks`` (indexed by tenant, symbol, and time). The driver is imported
lazily inside :func:`connect`, so a deployment without the archive - and unit
tests - never need it installed.

Footprint reads are bounded: one request never streams more than
``MAX_TICKS_PER_READ`` seconds of archive, which at the one-second cadence is
about a day of ticks.
"""

from __future__ import annotations

import logging
from typing import Any

from app.domain.footprint import RawTick, TickPrint

logger = logging.getLogger(__name__)

MAX_TICKS_PER_READ = 100_000

# Only the fields the footprint needs travel from MongoDB.
_PROJECTION = {
    "_id": 0,
    "ts_millis": 1,
    "price": 1,
    "volume": 1,
    "buy_volume": 1,
    "large_prints": 1,
}


class MongoTickRepository:
    """TickRepository over a MongoDB collection."""

    def __init__(self, collection: Any) -> None:
        self._collection = collection

    async def raw_ticks(
        self, tenant_id: str, symbol: str, from_ms: int, to_ms: int
    ) -> list[RawTick]:
        cursor = (
            self._collection.find(
                {
                    "tenant_id": tenant_id,
                    "symbol": symbol,
                    "ts_millis": {"$gte": from_ms, "$lte": to_ms},
                },
                _PROJECTION,
            )
            .sort("ts_millis", 1)
            .limit(MAX_TICKS_PER_READ)
        )
        ticks: list[RawTick] = []
        async for document in cursor:
            ticks.append(to_raw_tick(document))
        return ticks


def to_raw_tick(document: dict[str, Any]) -> RawTick:
    """Map one archived tick document into the domain type."""
    prints = [
        TickPrint(
            price=float(print_.get("price", 0.0)),
            size=float(print_.get("size", 0.0)),
            buy=bool(print_.get("buy", False)),
        )
        for print_ in document.get("large_prints") or []
    ]
    return RawTick(
        ts_ms=int(document.get("ts_millis", 0)),
        price=float(document.get("price", 0.0)),
        volume=float(document.get("volume", 0.0)),
        buy_volume=float(document.get("buy_volume", 0.0)),
        prints=prints,
    )


async def connect(uri: str, database: str) -> MongoTickRepository:
    """Open the archive collection, importing the async driver on demand."""
    from motor.motor_asyncio import AsyncIOMotorClient

    client: Any = AsyncIOMotorClient(uri)
    return MongoTickRepository(client[database]["raw_ticks"])
