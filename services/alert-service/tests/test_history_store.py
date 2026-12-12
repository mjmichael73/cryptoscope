"""Tests for the price-history store (dedupe plus the read queries)."""

from __future__ import annotations

import os

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.infra.db import PriceHistoryModel
from app.infra.history_store import _dedupe_closes, load_recent, load_series, upsert_closes

DSN = os.getenv("TEST_POSTGRES_DSN") or os.getenv("POSTGRES_DSN")

TENANT = "11111111-1111-1111-1111-111111111111"


def test_dedupe_closes_keeps_the_last_value_and_sorts() -> None:
    assert _dedupe_closes([(2_000, 101.0), (1_000, 100.0), (1_000, 100.5)]) == [
        (1_000, 100.5),
        (2_000, 101.0),
    ]


def test_dedupe_closes_handles_empty_input() -> None:
    assert _dedupe_closes([]) == []


@pytest.fixture
async def session_factory():
    if not DSN:
        pytest.skip("no PostgreSQL DSN (set TEST_POSTGRES_DSN or POSTGRES_DSN)")
    engine = create_async_engine(DSN, pool_pre_ping=True)
    async with engine.begin() as conn:
        await conn.run_sync(PriceHistoryModel.__table__.create, checkfirst=True)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await _clear(factory)
    try:
        yield factory
    finally:
        await _clear(factory)
        await engine.dispose()


async def _clear(factory) -> None:
    async with factory() as session:
        await session.execute(delete(PriceHistoryModel))
        await session.commit()


async def test_upsert_closes_returns_zero_for_an_empty_batch(session_factory) -> None:
    assert (
        await upsert_closes(
            session_factory,
            tenant_id=TENANT,
            symbol="BTCUSDT",
            interval="1m",
            closes=[],
            maxlen=10,
        )
        == 0
    )


async def test_load_series_and_load_recent_return_the_newest_rows(
    session_factory,
) -> None:
    await upsert_closes(
        session_factory,
        tenant_id=TENANT,
        symbol="BTCUSDT",
        interval="1m",
        closes=[(1_000, 1.0), (2_000, 2.0), (3_000, 3.0)],
        maxlen=10,
    )

    assert await load_series(
        session_factory,
        tenant_id=TENANT,
        symbol="BTCUSDT",
        interval="1m",
        maxlen=2,
    ) == [(2_000, 2.0), (3_000, 3.0)]
    assert await load_recent(session_factory, 2) == [
        (TENANT, "BTCUSDT", "1m", 2_000, 2.0),
        (TENANT, "BTCUSDT", "1m", 3_000, 3.0),
    ]
