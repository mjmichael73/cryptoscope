"""Tests for the asynchronous backfill worker and query-service client."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.infra.backfill import BackfillWorker, compute_window, fetch_closes
from app.infra.history import PriceHistory

TENANT = "11111111-1111-1111-1111-111111111111"


class FakeLogger:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def info(self, *args: Any, **kwargs: Any) -> None:
        self.calls.append(("info", args, kwargs))

    def warning(self, *args: Any, **kwargs: Any) -> None:
        self.calls.append(("warning", args, kwargs))

    def exception(self, *args: Any, **kwargs: Any) -> None:
        self.calls.append(("exception", args, kwargs))


def _job(**overrides: Any) -> SimpleNamespace:
    defaults: dict[str, Any] = {
        "id": "job-1",
        "tenant_id": TENANT,
        "symbol": "BTCUSDT",
        "interval": "1m",
        "from_ms": 1_000,
        "to_ms": 9_000,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _worker(history: PriceHistory | None = None) -> BackfillWorker:
    return BackfillWorker(
        session_factory=None,  # type: ignore[arg-type]
        history=history or PriceHistory(),
        settings=SimpleNamespace(  # type: ignore[arg-type]
            backfill_poll_interval_seconds=0.01,
            query_service_url="http://query-service:8001",
            internal_auth_token="secret",
        ),
        logger=FakeLogger(),
    )


def test_compute_window_respects_days_when_smaller_than_history() -> None:
    from_ms, to_ms = compute_window(
        to_ms=10_000_000_000, days=7, interval="1h", maxlen=480
    )
    assert to_ms - from_ms == 7 * 86_400_000


def test_compute_window_caps_at_the_history_size() -> None:
    from_ms, to_ms = compute_window(
        to_ms=10_000_000_000, days=90, interval="1m", maxlen=480
    )
    assert to_ms - from_ms == (480 + 1) * 60_000


async def test_fetch_closes_sends_tenant_and_internal_token() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["params"] = dict(request.url.params)
        seen["tenant"] = request.headers.get("X-Tenant-Id")
        seen["internal"] = request.headers.get("X-Internal-Auth")
        return httpx.Response(
            200,
            json=[
                {"open_time_ms": 2_000, "close": 101.0},
                {"open_time_ms": 1_000, "close": 100.0},
                {"open_time_ms": 1_000, "close": 100.5},
            ],
        )

    settings = SimpleNamespace(
        query_service_url="http://query-service:8001/",
        internal_auth_token="secret",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        closes = await fetch_closes(
            client,
            settings,  # type: ignore[arg-type]
            tenant_id=TENANT,
            symbol="BTCUSDT",
            interval="1m",
            from_ms=1_000,
            to_ms=2_000,
        )

    assert closes == [(1_000, 100.5), (2_000, 101.0)]
    assert seen["path"] == "/v1/candles"
    assert seen["params"] == {
        "symbol": "BTCUSDT",
        "interval": "1m",
        "from_ms": "1000",
        "to_ms": "2000",
    }
    assert seen["tenant"] == TENANT
    assert seen["internal"] == "secret"


async def test_fetch_closes_raises_on_query_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "clickhouse unavailable"})

    settings = SimpleNamespace(
        query_service_url="http://query-service:8001", internal_auth_token=""
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await fetch_closes(
                client,
                settings,  # type: ignore[arg-type]
                tenant_id=TENANT,
                symbol="BTCUSDT",
                interval="1m",
                from_ms=1_000,
                to_ms=2_000,
            )


async def test_worker_stores_closes_and_refreshes_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}
    history = PriceHistory(maxlen=3)

    async def fake_fetch(*args: Any, **kwargs: Any) -> list[tuple[int, float]]:
        return [(1_000, 1.0), (2_000, 2.0), (3_000, 3.0), (4_000, 4.0)]

    async def fake_upsert(session_factory: Any, **kwargs: Any) -> int:
        calls["upsert"] = kwargs
        return len(kwargs["closes"])

    async def fake_load(session_factory: Any, **kwargs: Any) -> list[tuple[int, float]]:
        return [(2_000, 2.0), (3_000, 3.0), (4_000, 4.0)]

    async def fake_succeeded(session_factory: Any, **kwargs: Any) -> None:
        calls["succeeded"] = kwargs

    monkeypatch.setattr("app.infra.backfill.fetch_closes", fake_fetch)
    monkeypatch.setattr("app.infra.backfill.upsert_closes", fake_upsert)
    monkeypatch.setattr("app.infra.backfill.load_series", fake_load)
    monkeypatch.setattr("app.infra.backfill.mark_succeeded", fake_succeeded)

    worker = _worker(history)
    await worker._execute(_job(), client=None)  # type: ignore[arg-type]

    # Only the newest maxlen closes are persisted.
    assert calls["upsert"]["closes"] == [(2_000, 2.0), (3_000, 3.0), (4_000, 4.0)]
    assert calls["upsert"]["maxlen"] == 3
    assert calls["succeeded"] == {"job_id": "job-1", "imported": 3, "stored": 3}
    assert history.closes(TENANT, "BTCUSDT", "1m") == [
        (2_000, 2.0),
        (3_000, 3.0),
        (4_000, 4.0),
    ]


async def test_worker_marks_the_job_failed_when_the_query_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}

    async def failing_fetch(*args: Any, **kwargs: Any) -> list[tuple[int, float]]:
        raise RuntimeError("query service unavailable")

    async def fake_failed(session_factory: Any, **kwargs: Any) -> None:
        calls["failed"] = kwargs

    monkeypatch.setattr("app.infra.backfill.fetch_closes", failing_fetch)
    monkeypatch.setattr("app.infra.backfill.mark_failed", fake_failed)

    worker = _worker()
    await worker._execute(_job(), client=None)  # type: ignore[arg-type]

    assert calls["failed"]["job_id"] == "job-1"
    assert "query service unavailable" in calls["failed"]["error"]
    assert any(call[0] == "exception" for call in worker._logger.calls)  # type: ignore[attr-defined]


async def test_worker_skips_the_write_when_cancelled_before_fetch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def cancelled(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        return SimpleNamespace(status="cancelled")

    async def unexpected_fetch(*args: Any, **kwargs: Any) -> list[tuple[int, float]]:
        raise AssertionError("a cancelled job must not fetch candles")

    async def unexpected_write(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a cancelled job must not write closes")

    monkeypatch.setattr("app.infra.backfill.get_job", cancelled)
    monkeypatch.setattr("app.infra.backfill.fetch_closes", unexpected_fetch)
    monkeypatch.setattr("app.infra.backfill.upsert_closes", unexpected_write)

    await _worker()._execute(_job(), client=None)  # type: ignore[arg-type]


async def test_worker_stops_when_cancelled_during_the_fetch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    statuses = iter(["running", "cancelled"])

    async def status_check(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        return SimpleNamespace(status=next(statuses))

    async def fake_fetch(*args: Any, **kwargs: Any) -> list[tuple[int, float]]:
        return [(1_000, 1.0)]

    async def unexpected_write(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a cancellation during the fetch must stop the write")

    monkeypatch.setattr("app.infra.backfill.get_job", status_check)
    monkeypatch.setattr("app.infra.backfill.fetch_closes", fake_fetch)
    monkeypatch.setattr("app.infra.backfill.upsert_closes", unexpected_write)

    await _worker()._execute(_job(), client=None)  # type: ignore[arg-type]


async def test_process_once_returns_false_without_a_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def no_job(session_factory: Any) -> None:
        return None

    monkeypatch.setattr("app.infra.backfill.claim_next_job", no_job)

    assert await _worker().process_once(client=None) is False  # type: ignore[arg-type]


async def test_process_once_executes_a_claimed_job(monkeypatch: pytest.MonkeyPatch) -> None:
    worker = _worker()
    executed: list[str] = []

    async def execute(job: Any, client: Any) -> None:
        executed.append(job.id)

    monkeypatch.setattr("app.infra.backfill.claim_next_job", _async(_job()))
    monkeypatch.setattr(worker, "_execute", execute)

    assert await worker.process_once(client=object()) is True
    assert executed == ["job-1"]


async def test_reconcile_stale_warns_about_failed_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    worker = _worker()
    monkeypatch.setattr("app.infra.backfill.fail_stale_jobs", _async(2))

    await worker._reconcile_stale()

    assert ("warning", ("marked stale backfill jobs as failed",), {"count": 2}) in (
        worker._logger.calls
    )


async def test_reconcile_stale_logs_instead_of_raising(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker = _worker()

    async def failing(*args: Any, **kwargs: Any) -> int:
        raise RuntimeError("db down")

    monkeypatch.setattr("app.infra.backfill.fail_stale_jobs", failing)

    await worker._reconcile_stale()

    assert worker._logger.calls[0][0] == "exception"


async def test_worker_logs_when_marking_failed_also_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker = _worker()

    async def failing_fetch(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("query down")

    async def failing_mark_failed(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("db down")

    monkeypatch.setattr("app.infra.backfill.fetch_closes", failing_fetch)
    monkeypatch.setattr("app.infra.backfill.mark_failed", failing_mark_failed)
    monkeypatch.setattr("app.infra.backfill.get_job", _async(None))

    await worker._execute(_job(), client=None)

    messages = [
        call[1][0] for call in worker._logger.calls if call[0] == "exception"
    ]
    assert messages == ["backfill job failed", "could not mark backfill job failed"]


class _FakeClient:
    def __init__(self) -> None:
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


async def test_run_loop_closes_the_client_it_owns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owned = _FakeClient()
    monkeypatch.setattr(
        "app.infra.backfill.httpx.AsyncClient", lambda timeout=None: owned
    )
    monkeypatch.setattr("app.infra.backfill.claim_next_job", _async(None))
    worker = _worker()

    task = asyncio.create_task(worker.run())
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert owned.closed is True


def _async(value: Any) -> Any:
    async def call(*args: Any, **kwargs: Any) -> Any:
        return value

    return call
