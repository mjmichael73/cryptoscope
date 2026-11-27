"""PostgreSQL persistence for the alert engine's rolling close history.

Closes are keyed by (tenant, symbol, interval, open_time_ms) so the same candle
replayed by Kafka does not duplicate a sample. Each write prunes the series to
``maxlen`` rows, keeping the table bounded without a scheduled cleanup job.
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infra.db import PriceHistoryModel

HistoryRow = tuple[str, str, str, int, float]
Close = tuple[int, float]
SessionFactory = async_sessionmaker[AsyncSession]


async def record_close(
    session_factory: SessionFactory,
    *,
    tenant_id: str,
    symbol: str,
    interval: str,
    open_time_ms: int,
    close: float,
    maxlen: int,
) -> None:
    """Persist one close, replacing a replayed candle and pruning old rows."""
    await upsert_closes(
        session_factory,
        tenant_id=tenant_id,
        symbol=symbol,
        interval=interval,
        closes=[(open_time_ms, close)],
        maxlen=maxlen,
    )


async def upsert_closes(
    session_factory: SessionFactory,
    *,
    tenant_id: str,
    symbol: str,
    interval: str,
    closes: Sequence[Close],
    maxlen: int,
) -> int:
    """Insert or update closes for one series and prune beyond ``maxlen``."""
    deduped = _dedupe_closes(closes)
    if not deduped:
        return 0

    values = [
        {
            "tenant_id": tenant_id,
            "symbol": symbol,
            "interval": interval,
            "open_time_ms": open_time_ms,
            "close": close,
        }
        for open_time_ms, close in deduped
    ]

    async with session_factory() as session:
        statement = insert(PriceHistoryModel).values(values)
        statement = statement.on_conflict_do_update(
            index_elements=["tenant_id", "symbol", "interval", "open_time_ms"],
            set_={"close": statement.excluded.close},
        )
        await session.execute(statement)
        await _prune(session, tenant_id, symbol, interval, maxlen)
        await session.commit()
    return len(deduped)


def _dedupe_closes(closes: Sequence[Close]) -> list[Close]:
    """Collapse duplicate candle times before a multi-row upsert.

    PostgreSQL rejects an ON CONFLICT statement that touches the same row
    twice, so a batch containing a repeated candle must be deduplicated first.
    The last value wins, matching the replay semantics used in memory.
    """
    by_time: dict[int, float] = {}
    for open_time_ms, close in closes:
        by_time[open_time_ms] = close
    return sorted(by_time.items())


async def _prune(
    session: AsyncSession,
    tenant_id: str,
    symbol: str,
    interval: str,
    maxlen: int,
) -> None:
    series = (
        PriceHistoryModel.tenant_id == tenant_id,
        PriceHistoryModel.symbol == symbol,
        PriceHistoryModel.interval == interval,
    )
    cutoff = (
        select(PriceHistoryModel.open_time_ms)
        .where(*series)
        .order_by(PriceHistoryModel.open_time_ms.desc())
        .offset(maxlen)
        .limit(1)
        .scalar_subquery()
    )
    # With fewer than maxlen rows the subquery is NULL and nothing matches.
    await session.execute(
        delete(PriceHistoryModel).where(
            *series, PriceHistoryModel.open_time_ms <= cutoff
        )
    )


async def load_recent(
    session_factory: SessionFactory, maxlen: int
) -> list[HistoryRow]:
    """Load the newest ``maxlen`` closes for every persisted series."""
    row_number = (
        func.row_number()
        .over(
            partition_by=(
                PriceHistoryModel.tenant_id,
                PriceHistoryModel.symbol,
                PriceHistoryModel.interval,
            ),
            order_by=PriceHistoryModel.open_time_ms.desc(),
        )
        .label("rn")
    )
    ranked = select(
        PriceHistoryModel.tenant_id,
        PriceHistoryModel.symbol,
        PriceHistoryModel.interval,
        PriceHistoryModel.open_time_ms,
        PriceHistoryModel.close,
        row_number,
    ).subquery()

    statement = (
        select(
            ranked.c.tenant_id,
            ranked.c.symbol,
            ranked.c.interval,
            ranked.c.open_time_ms,
            ranked.c.close,
        )
        .where(ranked.c.rn <= maxlen)
        .order_by(
            ranked.c.tenant_id,
            ranked.c.symbol,
            ranked.c.interval,
            ranked.c.open_time_ms,
        )
    )

    async with session_factory() as session:
        result = await session.execute(statement)
        return [
            (str(row[0]), str(row[1]), str(row[2]), int(row[3]), float(row[4]))
            for row in result.all()
        ]


async def load_series(
    session_factory: SessionFactory,
    *,
    tenant_id: str,
    symbol: str,
    interval: str,
    maxlen: int,
) -> list[Close]:
    """Load one series' newest closes, oldest first."""
    statement = (
        select(PriceHistoryModel.open_time_ms, PriceHistoryModel.close)
        .where(
            PriceHistoryModel.tenant_id == tenant_id,
            PriceHistoryModel.symbol == symbol,
            PriceHistoryModel.interval == interval,
        )
        .order_by(PriceHistoryModel.open_time_ms.desc())
        .limit(maxlen)
    )
    async with session_factory() as session:
        result = await session.execute(statement)
        return [(int(row[0]), float(row[1])) for row in reversed(result.all())]
