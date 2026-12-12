"""Backtest worker loop, execution paths, and client ownership.

The alert-service models use PostgreSQL-only column types, so these tests run
against the throwaway Postgres that ``make test-alert`` provides.
"""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.infra import backtest_worker as worker_module
from app.infra.backtest_store import (
    STATUS_FAILED,
    STATUS_SUCCEEDED,
    claim_next_run,
    create_run,
    get_run,
)
from app.infra.backtest_worker import BacktestWorker
from app.infra.db import BacktestRunModel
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
        self.closed = False

    async def get(self, url, params=None, headers=None):
        self.requests.append(params)
        if self.error is not None:
            raise self.error
        return FakeResponse(self.payloads.get(params["symbol"], []))

    async def aclose(self) -> None:
        self.closed = True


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
        await conn.run_sync(BacktestRunModel.__table__.create, checkfirst=True)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await _clear(factory)
    try:
        yield factory
    finally:
        await _clear(factory)
        await engine.dispose()


async def _clear(factory) -> None:
    async with factory() as session:
        await session.execute(delete(BacktestRunModel))
        await session.commit()


def make_worker(factory, logger: FakeLogger, client: FakeClient | None = None) -> BacktestWorker:
    return BacktestWorker(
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
        "from_ms": 0,
        "to_ms": 10**15,
    }
    params.update(overrides)
    return await create_run(factory, **params)


async def test_process_once_returns_false_without_a_run(session_factory) -> None:
    worker = make_worker(session_factory, FakeLogger())

    assert await worker.process_once(FakeClient()) is False


async def test_process_once_executes_a_claimed_run_and_marks_it_succeeded(
    session_factory,
) -> None:
    run = await enqueue(session_factory)
    client = FakeClient({"BTCUSDT": candle_payload([100.0, 101.0, 102.0, 103.0, 104.0])})
    logger = FakeLogger()

    assert await make_worker(session_factory, logger).process_once(client) is True

    stored = await get_run(session_factory, tenant_id=TENANT, run_id=run.id)
    assert stored.status == STATUS_SUCCEEDED
    assert stored.bars == 5
    assert stored.result is not None
    assert logger.infos[0][0] == "backtest run succeeded"


async def test_execute_fetches_both_legs_for_a_spread_rule(session_factory) -> None:
    await enqueue(session_factory, comparator="spread_above", symbol_b="ETHUSDT", threshold=1.0)
    run = await claim_next_run(session_factory)
    client = FakeClient(
        {
            "BTCUSDT": candle_payload([100.0, 101.0, 102.0]),
            "ETHUSDT": candle_payload([99.0, 100.0, 101.0]),
        }
    )

    await make_worker(session_factory, FakeLogger())._execute(run, client)

    assert [request["symbol"] for request in client.requests] == ["BTCUSDT", "ETHUSDT"]


async def test_execute_fetches_every_expression_symbol(session_factory) -> None:
    expression = {
        "type": "and",
        "children": [
            {"type": "condition", "symbol": "BTCUSDT", "comparator": "above", "threshold": 1},
            {"type": "condition", "symbol": "ETHUSDT", "comparator": "below", "threshold": 2},
        ],
    }
    await enqueue(session_factory, expression=expression, comparator="above", threshold=1.0)
    run = await claim_next_run(session_factory)
    client = FakeClient(
        {
            "BTCUSDT": candle_payload([1.0, 2.0, 3.0]),
            "ETHUSDT": candle_payload([3.0, 2.0, 1.0]),
        }
    )

    await make_worker(session_factory, FakeLogger())._execute(run, client)

    assert [request["symbol"] for request in client.requests] == ["BTCUSDT", "ETHUSDT"]


async def test_execute_marks_the_run_failed_when_the_fetch_raises(
    session_factory,
) -> None:
    run = await enqueue(session_factory)
    await claim_next_run(session_factory)
    client = FakeClient(error=httpx.ConnectError("down"))

    await make_worker(session_factory, FakeLogger())._execute(run, client)

    stored = await get_run(session_factory, tenant_id=TENANT, run_id=run.id)
    assert stored.status == STATUS_FAILED
    assert "down" in stored.error


async def test_execute_logs_when_marking_failed_also_fails(
    session_factory, monkeypatch
) -> None:
    run = await enqueue(session_factory)
    await claim_next_run(session_factory)

    async def failing_mark_failed(*args, **kwargs):
        raise RuntimeError("database gone")

    monkeypatch.setattr(worker_module, "mark_failed", failing_mark_failed)
    logger = FakeLogger()

    await make_worker(session_factory, logger)._execute(
        run, FakeClient(error=httpx.ConnectError("down"))
    )

    assert [message for message, _ in logger.exceptions] == [
        "backtest run failed",
        "could not mark backtest run failed",
    ]


async def test_reconcile_stale_warns_about_failed_runs(
    session_factory,
) -> None:
    await enqueue(session_factory)
    run = await claim_next_run(session_factory)
    async with session_factory() as session:
        await session.execute(
            update(BacktestRunModel)
            .where(BacktestRunModel.id == run.id)
            .values(started_at=datetime.now(UTC) - timedelta(hours=1))
        )
        await session.commit()
    logger = FakeLogger()

    await make_worker(session_factory, logger)._reconcile_stale()

    assert logger.warnings[0][0] == "marked stale backtest runs as failed"
    stored = await get_run(session_factory, tenant_id=TENANT, run_id=run.id)
    assert stored.status == STATUS_FAILED


async def test_reconcile_stale_logs_instead_of_raising(
    session_factory, monkeypatch
) -> None:
    async def failing_fail_stale(*args, **kwargs):
        raise RuntimeError("database gone")

    monkeypatch.setattr(worker_module, "fail_stale_runs", failing_fail_stale)
    logger = FakeLogger()

    await make_worker(session_factory, logger)._reconcile_stale()

    assert logger.exceptions[0][0] == "could not reconcile stale backtest runs"


async def test_run_loop_closes_the_client_it_owns(
    session_factory, monkeypatch
) -> None:
    owned = FakeClient()
    monkeypatch.setattr(
        worker_module.httpx, "AsyncClient", lambda timeout=None: owned
    )
    worker = make_worker(session_factory, FakeLogger())

    task = asyncio.create_task(worker.run())
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert owned.closed is True


async def test_run_loop_leaves_an_injected_client_open(session_factory) -> None:
    injected = FakeClient()
    worker = make_worker(session_factory, FakeLogger(), client=injected)

    task = asyncio.create_task(worker.run())
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert injected.closed is False
