"""Optimization worker loop and execution paths.

The alert-service models use PostgreSQL-only column types, so these tests run
against the throwaway Postgres that ``make test-alert`` provides.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.infra.db import OptimizationRunModel
from app.infra.optimization_store import (
    STATUS_FAILED,
    STATUS_SUCCEEDED,
    create_run,
    get_run,
)
from app.infra.optimization_worker import OptimizationWorker
from app.settings import Settings

DSN = os.getenv("TEST_POSTGRES_DSN") or os.getenv("POSTGRES_DSN")

TENANT = "11111111-1111-1111-1111-111111111111"
RULE = "55555555-5555-5555-5555-555555555555"


class FakeLogger:
    def __init__(self) -> None:
        self.warnings: list[tuple] = []
        self.exceptions: list[tuple] = []
        self.infos: list[tuple] = []

    def warning(self, message, **kwargs) -> None:
        self.warnings.append((message, kwargs))

    def exception(self, message, **kwargs) -> None:
        self.exceptions.append((message, kwargs))

    def info(self, message, **kwargs) -> None:
        self.infos.append((message, kwargs))


class FakeResponse:
    def __init__(self, payload) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        pass

    def json(self):
        return self._payload


class FakeClient:
    def __init__(self, payloads=None, error: Exception | None = None) -> None:
        self.payloads = payloads or {}
        self.error = error
        self.requests: list[dict] = []

    async def get(self, url, params=None, headers=None):
        self.requests.append(params)
        if self.error is not None:
            raise self.error
        return FakeResponse(self.payloads.get(params["symbol"], []))


def candle_payload(closes: list[float]) -> list[dict]:
    return [
        {"open_time_ms": index * 60_000, "close": close}
        for index, close in enumerate(closes)
    ]


@pytest.fixture
async def session_factory():
    if not DSN:
        pytest.skip("no PostgreSQL DSN (set TEST_POSTGRES_DSN or POSTGRES_DSN)")
    engine = create_async_engine(DSN, pool_pre_ping=True)
    async with engine.begin() as conn:
        await conn.run_sync(OptimizationRunModel.__table__.create, checkfirst=True)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await _clear(factory)
    try:
        yield factory
    finally:
        await _clear(factory)
        await engine.dispose()


async def _clear(factory) -> None:
    async with factory() as session:
        await session.execute(delete(OptimizationRunModel))
        await session.commit()


def make_worker(factory, logger: FakeLogger, client=None) -> OptimizationWorker:
    return OptimizationWorker(
        session_factory=factory,
        settings=Settings(backtest_poll_interval_seconds=0.01),
        logger=logger,
        client=client,
    )


async def enqueue(factory, **overrides):
    params = {
        "tenant_id": TENANT,
        "rule_id": RULE,
        "symbol": "BTCUSDT",
        "interval": "1m",
        "comparator": "above",
        "threshold": 100.0,
        "window_seconds": None,
        "cooldown_seconds": 0,
        "grid": {"thresholds": [100.0, 110.0], "windows": []},
        "train_fraction": 0.7,
        "from_ms": 0,
        "to_ms": 9 * 60_000,
    }
    params.update(overrides)
    return await create_run(factory, **params)


async def test_process_once_returns_false_without_a_run(session_factory) -> None:
    worker = make_worker(session_factory, FakeLogger())

    assert await worker.process_once(FakeClient()) is False


async def test_process_once_sweeps_the_grid_and_records_the_ranking(
    session_factory,
) -> None:
    run = await enqueue(session_factory)
    client = FakeClient(
        {"BTCUSDT": candle_payload([100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 106.0, 107.0])}
    )
    logger = FakeLogger()

    assert await make_worker(session_factory, logger).process_once(client) is True

    stored = await get_run(session_factory, tenant_id=TENANT, run_id=run.id)
    assert stored is not None
    assert stored.status == STATUS_SUCCEEDED
    # The base threshold and the swept one, with no windows.
    assert stored.combinations == 2
    assert stored.completed == 2
    assert stored.best is not None
    rows = stored.result["rows"]
    assert len(rows) == 2
    assert {row["threshold"] for row in rows} == {100.0, 110.0}
    # The stored best is the first ranked row, whatever the tiebreaks chose.
    assert stored.best["threshold"] == rows[0]["threshold"]
    assert all("in_sample_score" in row and "out_sample_score" in row for row in rows)
    # 70% of the 9-minute window, split by time.
    assert stored.result["split_ms"] == int(9 * 60_000 * 0.7)
    # One read for the rule's series, not one per combination.
    assert len(client.requests) == 1
    assert logger.infos


async def test_execute_marks_the_run_failed_when_the_fetch_raises(
    session_factory,
) -> None:
    run = await enqueue(session_factory)
    client = FakeClient(error=RuntimeError("query-service unavailable"))
    logger = FakeLogger()

    assert await make_worker(session_factory, logger).process_once(client) is True

    stored = await get_run(session_factory, tenant_id=TENANT, run_id=run.id)
    assert stored is not None
    assert stored.status == STATUS_FAILED
    assert "query-service unavailable" in (stored.error or "")
    assert logger.exceptions


async def test_an_over_cap_grid_fails_before_any_fetch(session_factory) -> None:
    run = await enqueue(
        session_factory, grid={"thresholds": list(range(200)), "windows": []}
    )
    client = FakeClient({"BTCUSDT": candle_payload([100.0, 101.0, 102.0])})

    assert await make_worker(session_factory, FakeLogger()).process_once(client) is True

    stored = await get_run(session_factory, tenant_id=TENANT, run_id=run.id)
    assert stored is not None
    assert stored.status == STATUS_FAILED
    assert "combinations" in (stored.error or "")
    assert client.requests == []
