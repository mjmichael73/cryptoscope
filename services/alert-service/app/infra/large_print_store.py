"""Persisted large-print feed behind the large-print comparators.

The alert service keeps the same rows in memory for evaluation; this module is
the durable mirror so a restart does not empty the window and a queued
backtest can replay a range. Writes are idempotent on the print's identity
and each series is pruned to the retained bound.
"""

from __future__ import annotations

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.large_prints import LargePrintPoint
from app.infra.db import LargePrintHistoryModel

# tenant, symbol, ts, buy, price, size
LargePrintRow = tuple[str, str, int, bool, float, float]
SessionFactory = async_sessionmaker[AsyncSession]


async def record_large_print(
    session_factory: SessionFactory,
    *,
    tenant_id: str,
    symbol: str,
    ts_ms: int,
    buy: bool,
    price: float,
    size: float,
    maxlen: int,
) -> None:
    """Persist one print, ignoring a redelivery, and prune the series."""
    async with session_factory() as session:
        statement = (
            insert(LargePrintHistoryModel)
            .values(
                tenant_id=tenant_id,
                symbol=symbol,
                ts_ms=ts_ms,
                buy=buy,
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
        LargePrintHistoryModel.tenant_id == tenant_id,
        LargePrintHistoryModel.symbol == symbol,
    )
    cutoff = (
        select(LargePrintHistoryModel.ts_ms)
        .where(*series)
        .order_by(
            LargePrintHistoryModel.ts_ms.desc(),
            LargePrintHistoryModel.buy.desc(),
            LargePrintHistoryModel.price.desc(),
            LargePrintHistoryModel.size.desc(),
        )
        .offset(maxlen)
        .limit(1)
        .scalar_subquery()
    )
    # With fewer than maxlen rows the subquery is NULL and nothing matches.
    # Rows sharing the cutoff timestamp are kept, so a burst of prints in one
    # millisecond can leave the series slightly above maxlen; the in-memory
    # deque and every read still enforce the bound exactly.
    await session.execute(
        delete(LargePrintHistoryModel).where(
            *series, LargePrintHistoryModel.ts_ms < cutoff
        )
    )


async def load_recent(
    session_factory: SessionFactory, maxlen: int
) -> list[LargePrintRow]:
    """Load the newest ``maxlen`` prints for every persisted series."""
    row_number = (
        func.row_number()
        .over(
            partition_by=(
                LargePrintHistoryModel.tenant_id,
                LargePrintHistoryModel.symbol,
            ),
            order_by=(
                LargePrintHistoryModel.ts_ms.desc(),
                LargePrintHistoryModel.buy.desc(),
                LargePrintHistoryModel.price.desc(),
                LargePrintHistoryModel.size.desc(),
            ),
        )
        .label("rn")
    )
    ranked = select(
        LargePrintHistoryModel.tenant_id,
        LargePrintHistoryModel.symbol,
        LargePrintHistoryModel.ts_ms,
        LargePrintHistoryModel.buy,
        LargePrintHistoryModel.price,
        LargePrintHistoryModel.size,
        row_number,
    ).subquery()

    statement = (
        select(
            ranked.c.tenant_id,
            ranked.c.symbol,
            ranked.c.ts_ms,
            ranked.c.buy,
            ranked.c.price,
            ranked.c.size,
        )
        .where(ranked.c.rn <= maxlen)
        .order_by(
            ranked.c.tenant_id,
            ranked.c.symbol,
            ranked.c.ts_ms,
            ranked.c.buy,
            ranked.c.price,
            ranked.c.size,
        )
    )

    async with session_factory() as session:
        result = await session.execute(statement)
        return [
            (
                str(row[0]),
                str(row[1]),
                int(row[2]),
                bool(row[3]),
                float(row[4]),
                float(row[5]),
            )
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
) -> list[LargePrintPoint]:
    """Load one series' prints in ``[from_ms, to_ms]``, oldest first.

    The newest ``limit`` rows are kept when the range holds more, matching the
    live engine's bounded window: a backtest must not replay more history than
    the engine could ever hold.
    """
    statement = (
        select(
            LargePrintHistoryModel.ts_ms,
            LargePrintHistoryModel.buy,
            LargePrintHistoryModel.price,
            LargePrintHistoryModel.size,
        )
        .where(
            LargePrintHistoryModel.tenant_id == tenant_id,
            LargePrintHistoryModel.symbol == symbol,
            LargePrintHistoryModel.ts_ms >= from_ms,
            LargePrintHistoryModel.ts_ms <= to_ms,
        )
        .order_by(
            LargePrintHistoryModel.ts_ms.desc(),
            LargePrintHistoryModel.buy.desc(),
            LargePrintHistoryModel.price.desc(),
            LargePrintHistoryModel.size.desc(),
        )
        .limit(limit)
    )
    async with session_factory() as session:
        result = await session.execute(statement)
        return [
            (int(row[0]), bool(row[1]), float(row[2]), float(row[3]))
            for row in reversed(result.all())
        ]
