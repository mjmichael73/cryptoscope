"""Persisted depth-imbalance feed behind the book-imbalance comparators.

The alert service keeps the same rows in memory for evaluation; this module is
the durable mirror so a restart does not empty the window and a queued
backtest can replay a range. Writes are idempotent on (symbol, time) and each
series is pruned to the retained bound.
"""

from __future__ import annotations

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.imbalance import ImbalancePoint
from app.infra.db import ImbalanceHistoryModel

# tenant, symbol, ts, imbalance
ImbalanceRow = tuple[str, str, int, float]
SessionFactory = async_sessionmaker[AsyncSession]


async def record_imbalance(
    session_factory: SessionFactory,
    *,
    tenant_id: str,
    symbol: str,
    ts_ms: int,
    imbalance: float,
    maxlen: int,
) -> None:
    """Persist one observation, ignoring a redelivery, and prune the series."""
    async with session_factory() as session:
        statement = (
            insert(ImbalanceHistoryModel)
            .values(
                tenant_id=tenant_id,
                symbol=symbol,
                ts_ms=ts_ms,
                imbalance=imbalance,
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
        ImbalanceHistoryModel.tenant_id == tenant_id,
        ImbalanceHistoryModel.symbol == symbol,
    )
    cutoff = (
        select(ImbalanceHistoryModel.ts_ms)
        .where(*series)
        .order_by(ImbalanceHistoryModel.ts_ms.desc())
        .offset(maxlen)
        .limit(1)
        .scalar_subquery()
    )
    # With fewer than maxlen rows the subquery is NULL and nothing matches.
    await session.execute(
        delete(ImbalanceHistoryModel).where(
            *series, ImbalanceHistoryModel.ts_ms < cutoff
        )
    )


async def load_recent(
    session_factory: SessionFactory, maxlen: int
) -> list[ImbalanceRow]:
    """Load the newest ``maxlen`` observations for every persisted series."""
    row_number = (
        func.row_number()
        .over(
            partition_by=(
                ImbalanceHistoryModel.tenant_id,
                ImbalanceHistoryModel.symbol,
            ),
            order_by=ImbalanceHistoryModel.ts_ms.desc(),
        )
        .label("rn")
    )
    ranked = select(
        ImbalanceHistoryModel.tenant_id,
        ImbalanceHistoryModel.symbol,
        ImbalanceHistoryModel.ts_ms,
        ImbalanceHistoryModel.imbalance,
        row_number,
    ).subquery()

    statement = (
        select(
            ranked.c.tenant_id,
            ranked.c.symbol,
            ranked.c.ts_ms,
            ranked.c.imbalance,
        )
        .where(ranked.c.rn <= maxlen)
        .order_by(
            ranked.c.tenant_id,
            ranked.c.symbol,
            ranked.c.ts_ms,
        )
    )

    async with session_factory() as session:
        result = await session.execute(statement)
        return [
            (str(row[0]), str(row[1]), int(row[2]), float(row[3]))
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
) -> list[ImbalancePoint]:
    """Load one series' observations in ``[from_ms, to_ms]``, oldest first.

    The newest ``limit`` rows are kept when the range holds more, matching the
    live engine's bounded window.
    """
    statement = (
        select(
            ImbalanceHistoryModel.ts_ms,
            ImbalanceHistoryModel.imbalance,
        )
        .where(
            ImbalanceHistoryModel.tenant_id == tenant_id,
            ImbalanceHistoryModel.symbol == symbol,
            ImbalanceHistoryModel.ts_ms >= from_ms,
            ImbalanceHistoryModel.ts_ms <= to_ms,
        )
        .order_by(ImbalanceHistoryModel.ts_ms.desc())
        .limit(limit)
    )
    async with session_factory() as session:
        result = await session.execute(statement)
        return [(int(row[0]), float(row[1])) for row in reversed(result.all())]
