"""Persisted liquidation feed behind the liquidation comparators.

The alert service keeps the same rows in memory for evaluation; this module is
the durable mirror so a restart does not empty the window and a queued
backtest can replay a range. Writes are idempotent on the forced order's
identity and each series is pruned to the retained bound.
"""

from __future__ import annotations

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.liquidations import LiquidationPoint
from app.infra.db import LiquidationHistoryModel

# tenant, symbol, ts, side, price, size
LiquidationRow = tuple[str, str, int, str, float, float]
SessionFactory = async_sessionmaker[AsyncSession]


async def record_liquidation(
    session_factory: SessionFactory,
    *,
    tenant_id: str,
    symbol: str,
    ts_ms: int,
    side: str,
    price: float,
    size: float,
    maxlen: int,
) -> None:
    """Persist one forced order, ignoring a redelivery, and prune the series."""
    async with session_factory() as session:
        statement = (
            insert(LiquidationHistoryModel)
            .values(
                tenant_id=tenant_id,
                symbol=symbol,
                ts_ms=ts_ms,
                side=side,
                price=price,
                size=size,
            )
            .on_conflict_do_nothing()
        )
        await session.execute(statement)
        await _prune(session, tenant_id, symbol, maxlen)
        await session.commit()


async def _prune(
    session: AsyncSession, tenant_id: str, symbol: str, maxlen: int
) -> None:
    series = (
        LiquidationHistoryModel.tenant_id == tenant_id,
        LiquidationHistoryModel.symbol == symbol,
    )
    cutoff = (
        select(LiquidationHistoryModel.ts_ms)
        .where(*series)
        .order_by(
            LiquidationHistoryModel.ts_ms.desc(),
            LiquidationHistoryModel.side.desc(),
            LiquidationHistoryModel.price.desc(),
            LiquidationHistoryModel.size.desc(),
        )
        .offset(maxlen)
        .limit(1)
        .scalar_subquery()
    )
    # With fewer than maxlen rows the subquery is NULL and nothing matches.
    # Rows sharing the cutoff timestamp are kept, so a burst of forced orders
    # in one millisecond can leave the series slightly above maxlen; the
    # in-memory deque and every read still enforce the bound exactly.
    await session.execute(
        delete(LiquidationHistoryModel).where(
            *series, LiquidationHistoryModel.ts_ms < cutoff
        )
    )


async def load_recent(
    session_factory: SessionFactory, maxlen: int
) -> list[LiquidationRow]:
    """Load the newest ``maxlen`` forced orders for every persisted series."""
    row_number = (
        func.row_number()
        .over(
            partition_by=(
                LiquidationHistoryModel.tenant_id,
                LiquidationHistoryModel.symbol,
            ),
            order_by=(
                LiquidationHistoryModel.ts_ms.desc(),
                LiquidationHistoryModel.side.desc(),
                LiquidationHistoryModel.price.desc(),
                LiquidationHistoryModel.size.desc(),
            ),
        )
        .label("rn")
    )
    ranked = select(
        LiquidationHistoryModel.tenant_id,
        LiquidationHistoryModel.symbol,
        LiquidationHistoryModel.ts_ms,
        LiquidationHistoryModel.side,
        LiquidationHistoryModel.price,
        LiquidationHistoryModel.size,
        row_number,
    ).subquery()

    statement = (
        select(
            ranked.c.tenant_id,
            ranked.c.symbol,
            ranked.c.ts_ms,
            ranked.c.side,
            ranked.c.price,
            ranked.c.size,
        )
        .where(ranked.c.rn <= maxlen)
        .order_by(
            ranked.c.tenant_id,
            ranked.c.symbol,
            ranked.c.ts_ms,
            ranked.c.side,
            ranked.c.price,
            ranked.c.size,
        )
    )

    async with session_factory() as session:
        result = await session.execute(statement)
        return [
            (str(row[0]), str(row[1]), int(row[2]), str(row[3]), float(row[4]), float(row[5]))
            for row in result.all()
        ]


async def load_range(
    session_factory: SessionFactory,
    *,
    tenant_id: str,
    symbol: str,
    from_ms: int,
    to_ms: int,
    limit: int,
) -> list[LiquidationPoint]:
    """Load one series' forced orders in ``[from_ms, to_ms]``, oldest first.

    The newest ``limit`` rows are kept when the range holds more, matching the
    live engine's bounded window: a backtest must not replay more history than
    the engine could ever hold.
    """
    statement = (
        select(
            LiquidationHistoryModel.ts_ms,
            LiquidationHistoryModel.side,
            LiquidationHistoryModel.price,
            LiquidationHistoryModel.size,
        )
        .where(
            LiquidationHistoryModel.tenant_id == tenant_id,
            LiquidationHistoryModel.symbol == symbol,
            LiquidationHistoryModel.ts_ms >= from_ms,
            LiquidationHistoryModel.ts_ms <= to_ms,
        )
        .order_by(
            LiquidationHistoryModel.ts_ms.desc(),
            LiquidationHistoryModel.side.desc(),
            LiquidationHistoryModel.price.desc(),
            LiquidationHistoryModel.size.desc(),
        )
        .limit(limit)
    )
    async with session_factory() as session:
        result = await session.execute(statement)
        return [
            (int(row[0]), str(row[1]), float(row[2]), float(row[3]))
            for row in reversed(result.all())
        ]
