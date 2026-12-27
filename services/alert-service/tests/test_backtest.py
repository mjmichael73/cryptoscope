"""Tests for rule backtesting: replay metrics, the worker, and the routes."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, Self

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Select
from sqlalchemy.sql.elements import BinaryExpression, BindParameter, BooleanClauseList

from app.api.routes import router
from app.domain.backtest import (
    MAX_BARS,
    bar_count,
    required_bars,
    required_bars_for_expression,
    run_backtest,
)
from app.infra.backtest_worker import BacktestWorker

TENANT_A = "11111111-1111-1111-1111-111111111111"
TENANT_B = "22222222-2222-2222-2222-222222222222"
RULE_ID = "55555555-5555-5555-5555-555555555555"
RUN_ID = "66666666-6666-6666-6666-666666666666"
MINUTE = 60_000
HOUR = 3_600_000


class FakeLogger:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def info(self, *args: Any, **kwargs: Any) -> None:
        self.calls.append(("info", args, kwargs))

    def warning(self, *args: Any, **kwargs: Any) -> None:
        self.calls.append(("warning", args, kwargs))

    def exception(self, *args: Any, **kwargs: Any) -> None:
        self.calls.append(("exception", args, kwargs))


def _series(prices: list[float], step_ms: int = MINUTE) -> list[tuple[int, float]]:
    return [(index * step_ms, float(price)) for index, price in enumerate(prices)]


def _backtest(**overrides: Any) -> dict[str, Any]:
    params: dict[str, Any] = {
        "comparator": "above",
        "threshold": 105.0,
        "window_seconds": None,
        "cooldown_seconds": 300,
        "closes": _series([100, 110, 120, 130]),
        "interval": "1m",
    }
    params.update(overrides)
    return run_backtest(**params)


# ---------------------------------------------------------------------------
# Replay and metrics
# ---------------------------------------------------------------------------


def test_cooldown_counts_a_sustained_condition_once() -> None:
    result = _backtest()

    assert result["trigger_count"] == 1
    assert result["triggers"][0] == {
        "open_time_ms": MINUTE,
        "close": 110.0,
        "value": 110.0,
    }


def test_cooldown_allows_a_later_trigger() -> None:
    result = _backtest(cooldown_seconds=60, closes=_series([100, 110, 100, 110]))

    assert result["trigger_count"] == 2
    assert [trigger["open_time_ms"] for trigger in result["triggers"]] == [
        MINUTE,
        3 * MINUTE,
    ]


def test_crossing_compares_the_previous_close() -> None:
    result = _backtest(
        comparator="crosses_above",
        threshold=100.0,
        cooldown_seconds=0,
        closes=_series([100, 99, 101]),
    )

    assert result["trigger_count"] == 1
    assert result["triggers"][0]["open_time_ms"] == 2 * MINUTE


def test_percent_change_uses_the_window_baseline() -> None:
    closes = [(index * MINUTE, 100.0) for index in range(60)]
    closes.append((60 * MINUTE, 110.0))

    result = _backtest(
        comparator="pct_change_above",
        threshold=5.0,
        window_seconds=3600,
        cooldown_seconds=0,
        closes=closes,
    )

    assert result["trigger_count"] == 1
    assert result["triggers"][0]["value"] == pytest.approx(10.0)


def test_forward_returns_are_measured_at_the_horizon() -> None:
    result = _backtest(
        cooldown_seconds=0,
        closes=_series([100, 110, 121], step_ms=HOUR),
        interval="1h",
    )

    hourly = result["forward_returns"]["1h"]
    # The 110 bar triggers and the 121 bar triggers, but only the 110 bar has a
    # close an hour later, so the mean is 121 vs 110.
    assert result["trigger_count"] == 2
    assert hourly["samples"] == 1
    assert hourly["mean_pct"] == pytest.approx(10.0)
    assert hourly["win_rate_pct"] == pytest.approx(100.0)
    assert result["forward_returns"]["1d"]["samples"] == 0


def test_max_adverse_excursion_reports_the_worst_close() -> None:
    result = _backtest(
        cooldown_seconds=0,
        closes=_series([100, 110, 90], step_ms=HOUR),
        interval="1h",
    )

    # 110 triggers, and the close an hour later is 90: -18.18%.
    assert result["max_adverse_excursion_pct"] == pytest.approx(-18.1818, abs=1e-4)


def test_longest_quiet_period_includes_the_range_edges() -> None:
    result = _backtest(
        cooldown_seconds=0,
        closes=_series([100, 110, 90, 90], step_ms=HOUR),
        interval="1h",
    )

    # Trigger at 1h; the trailing edge to 3h is the longest gap.
    assert result["trigger_count"] == 1
    assert result["longest_quiet_seconds"] == 7200


def test_a_rule_that_never_fires_reports_the_whole_range_as_quiet() -> None:
    result = _backtest(threshold=1_000.0)

    assert result["trigger_count"] == 0
    assert result["triggers"] == []
    assert result["longest_quiet_seconds"] == 180


def test_empty_range_produces_zeroed_metrics() -> None:
    result = _backtest(closes=[])

    assert result["bars"] == 0
    assert result["trigger_count"] == 0
    assert result["longest_quiet_seconds"] is None
    assert result["max_adverse_excursion_pct"] is None
    assert result["forward_returns"]["1h"]["samples"] == 0


def test_evaluates_on_closes_and_says_so() -> None:
    result = _backtest()

    assert result["evaluation"] == "close_based"
    assert "intrabar path" in result["note"]


def test_warmup_reports_a_window_the_engine_cannot_hold() -> None:
    fits = _backtest()
    assert fits["warmup_bars"] == 2
    assert fits["window_fits_history"] is True

    hourly_window = required_bars("pct_change_above", 86_400, "1m")
    assert hourly_window == 1_442

    result = _backtest(
        comparator="pct_change_above",
        threshold=1.0,
        window_seconds=86_400,
        closes=_series([100, 100, 100]),
    )
    assert result["warmup_bars"] == hourly_window
    assert result["window_fits_history"] is False


def test_required_bars_matches_each_comparator() -> None:
    assert required_bars("rsi_above", None, "1m") == 15
    assert required_bars("crosses_above", None, "1m") == 2
    assert required_bars("pct_change_below", 3600, "5m") == 14
    assert required_bars("pct_change_below", 3600, "1d") == 2
    assert required_bars("spread_above", None, "1m") == 2
    assert required_bars("spread_zscore_above", None, "1m") == 3
    assert required_bars("spread_percentile_above", None, "1m") == 5
    assert required_bars("spread_percentile_below", None, "1m") == 5


def test_bar_count_matches_the_interval() -> None:
    assert bar_count(7, "1m") == 10_080
    assert bar_count(7, "1d") == 7
    assert bar_count(90, "1m") > MAX_BARS


def test_trigger_recording_is_capped_but_the_count_is_not() -> None:
    closes = [(index * MINUTE, 100.0 + index) for index in range(300)]

    result = _backtest(
        threshold=100.5,
        cooldown_seconds=0,
        closes=closes,
    )

    assert result["trigger_count"] == 299
    assert len(result["triggers"]) == 200
    assert result["triggers_truncated"] is True
    assert result["triggers"][-1]["open_time_ms"] == 299 * MINUTE


def test_spread_replay_triggers_on_aligned_crossings() -> None:
    # The quote leg is flat at 100; the primary crosses +50 bps at bar 3 and
    # stays there inside a 25-minute cooldown.
    result = _backtest(
        comparator="spread_above",
        threshold=50.0,
        window_seconds=None,
        cooldown_seconds=1500,
        closes=_series([100.0, 100.0, 100.0, 101.0, 101.0]),
        closes_b=_series([100.0] * 5),
        symbol_b="BTCUSD",
    )

    assert result["trigger_count"] == 1
    assert result["triggers"][0]["value"] == pytest.approx(100.0)
    assert result["symbol_b"] == "BTCUSD"
    assert result["aligned_bars"] == 5
    assert result["warmup_bars"] == 2


def test_spread_replay_never_evaluates_a_bar_without_its_quote_leg() -> None:
    # The quote leg is missing the bar where the primary prints 101, so the
    # wide spread on that bar must not fire; the next aligned bar is flat.
    quote = [(0, 100.0), (MINUTE, 100.0), (3 * MINUTE, 100.0)]

    result = _backtest(
        comparator="spread_above",
        threshold=50.0,
        window_seconds=None,
        cooldown_seconds=0,
        closes=_series([100.0, 100.0, 101.0, 100.0]),
        closes_b=quote,
    )

    assert result["trigger_count"] == 0
    assert result["aligned_bars"] == 3


def test_spread_percentile_replay_needs_the_minimum_baseline() -> None:
    result = _backtest(
        comparator="spread_percentile_above",
        threshold=95.0,
        window_seconds=None,
        cooldown_seconds=0,
        closes=_series([100.0, 100.0, 100.0, 101.0]),
        closes_b=_series([100.0] * 4),
    )

    assert result["trigger_count"] == 0
    assert result["warmup_bars"] == 5


def test_spread_replay_baseline_is_capped_by_retention() -> None:
    # With a baseline cap of 3 pairs, the flat early pairs leave the window
    # and the final wide pair is compared against two flat pairs only.
    result = _backtest(
        comparator="spread_zscore_above",
        threshold=1.0,
        window_seconds=None,
        cooldown_seconds=0,
        closes=_series([100.0, 100.0, 100.0, 100.0, 101.0]),
        closes_b=_series([100.0] * 5),
        baseline_maxlen=3,
    )

    assert result["trigger_count"] == 1


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------


def _run(**overrides: Any) -> SimpleNamespace:
    defaults: dict[str, Any] = {
        "id": RUN_ID,
        "tenant_id": TENANT_A,
        "rule_id": RULE_ID,
        "symbol": "BTCUSDT",
        "interval": "1m",
        "comparator": "above",
        "threshold": 105.0,
        "window_seconds": None,
        "cooldown_seconds": 300,
        "from_ms": 0,
        "to_ms": 4 * MINUTE,
        "status": "running",
        "expression": None,
        "symbol_b": None,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _worker() -> BacktestWorker:
    return BacktestWorker(
        session_factory=None,  # type: ignore[arg-type]
        settings=SimpleNamespace(  # type: ignore[arg-type]
            backtest_poll_interval_seconds=0.01,
            price_history_maxlen=480,
            price_history_retention_maxlen=10080,
            query_service_url="http://query-service:8001",
            internal_auth_token="secret",
        ),
        logger=FakeLogger(),
    )


async def test_worker_replays_and_records_the_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}

    async def fake_fetch(*args: Any, **kwargs: Any) -> list[tuple[int, float]]:
        calls["fetch"] = kwargs
        return _series([100, 110, 120, 130])

    async def fake_succeeded(session_factory: Any, **kwargs: Any) -> None:
        calls["succeeded"] = kwargs

    monkeypatch.setattr("app.infra.backtest_worker.fetch_closes", fake_fetch)
    monkeypatch.setattr("app.infra.backtest_worker.mark_succeeded", fake_succeeded)

    await _worker()._execute(_run(), client=None)  # type: ignore[arg-type]

    assert calls["fetch"] == {
        "tenant_id": TENANT_A,
        "symbol": "BTCUSDT",
        "interval": "1m",
        "from_ms": 0,
        "to_ms": 4 * MINUTE,
    }
    assert calls["succeeded"]["run_id"] == RUN_ID
    assert calls["succeeded"]["bars"] == 4
    assert calls["succeeded"]["trigger_count"] == 1
    assert calls["succeeded"]["result"]["evaluation"] == "close_based"


async def test_worker_fetches_both_legs_for_a_spread_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fetched: list[str] = []
    calls: dict[str, Any] = {}

    async def fake_fetch(*args: Any, **kwargs: Any) -> list[tuple[int, float]]:
        fetched.append(kwargs["symbol"])
        if kwargs["symbol"] == "BTCUSD":
            return _series([100.0] * 5)
        return _series([100.0, 100.0, 100.0, 101.0, 101.0])

    async def fake_succeeded(session_factory: Any, **kwargs: Any) -> None:
        calls["succeeded"] = kwargs

    monkeypatch.setattr("app.infra.backtest_worker.fetch_closes", fake_fetch)
    monkeypatch.setattr("app.infra.backtest_worker.mark_succeeded", fake_succeeded)

    run = _run(comparator="spread_above", threshold=50.0, symbol_b="BTCUSD")
    await _worker()._execute(run, client=None)  # type: ignore[arg-type]

    assert fetched == ["BTCUSDT", "BTCUSD"]
    assert calls["succeeded"]["trigger_count"] == 1
    assert calls["succeeded"]["result"]["symbol_b"] == "BTCUSD"


async def test_worker_marks_the_run_failed_when_the_query_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}

    async def failing_fetch(*args: Any, **kwargs: Any) -> list[tuple[int, float]]:
        raise RuntimeError("query service unavailable")

    async def fake_failed(session_factory: Any, **kwargs: Any) -> None:
        calls["failed"] = kwargs

    monkeypatch.setattr("app.infra.backtest_worker.fetch_closes", failing_fetch)
    monkeypatch.setattr("app.infra.backtest_worker.mark_failed", fake_failed)

    worker = _worker()
    await worker._execute(_run(), client=None)  # type: ignore[arg-type]

    assert calls["failed"]["run_id"] == RUN_ID
    assert "query service unavailable" in calls["failed"]["error"]
    assert any(call[0] == "exception" for call in worker._logger.calls)  # type: ignore[attr-defined]


async def test_process_once_returns_false_without_a_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def no_run(session_factory: Any) -> None:
        return None

    monkeypatch.setattr("app.infra.backtest_worker.claim_next_run", no_run)

    assert await _worker().process_once(client=None) is False  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


def _criteria(clause: Any) -> dict[str, Any]:
    found: dict[str, Any] = {}
    if isinstance(clause, BooleanClauseList):
        for part in clause.clauses:
            found.update(_criteria(part))
        return found
    if isinstance(clause, BinaryExpression) and isinstance(
        getattr(clause.left, "name", None), str
    ):
        right = clause.right
        found[clause.left.name] = right.value if isinstance(right, BindParameter) else right
    return found


def _matches(row: Any, criteria: dict[str, Any]) -> bool:
    return all(getattr(row, key, None) == value for key, value in criteria.items())


class FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> Self:
        return self

    def all(self) -> list[Any]:
        return self._rows

    def scalar_one_or_none(self) -> Any | None:
        return self._rows[0] if self._rows else None


class FakeSession:
    def __init__(self, rules: list[Any]) -> None:
        self._rules = rules

    async def execute(self, query: Any) -> FakeResult:
        assert isinstance(query, Select)
        criteria = _criteria(query.whereclause)
        return FakeResult([row for row in self._rules if _matches(row, criteria)])

    async def commit(self) -> None:
        pass

    async def close(self) -> None:
        pass

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        pass

    def add(self, obj: Any) -> None:
        pass


def _app(rules: list[Any] | None = None) -> FastAPI:
    application = FastAPI()
    application.include_router(router)
    application.state.session_factory = lambda: FakeSession(list(rules or []))
    return application


def _rule(**overrides: Any) -> SimpleNamespace:
    defaults: dict[str, Any] = {
        "id": RULE_ID,
        "tenant_id": TENANT_A,
        "symbol": "BTCUSDT",
        "comparator": "above",
        "threshold": 105.0,
        "status": "active",
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
        "interval": "1m",
        "window_seconds": None,
        "cooldown_seconds": 300,
        "symbol_b": None,
        "expression": None,
        "schema_version": 1,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _run_model(**overrides: Any) -> SimpleNamespace:
    defaults: dict[str, Any] = {
        "id": RUN_ID,
        "tenant_id": TENANT_A,
        "rule_id": RULE_ID,
        "symbol": "BTCUSDT",
        "symbol_b": None,
        "interval": "1m",
        "comparator": "above",
        "threshold": 105.0,
        "window_seconds": None,
        "cooldown_seconds": 300,
        "from_ms": 0,
        "to_ms": MINUTE,
        "status": "pending",
        "expression": None,
        "bars": 0,
        "trigger_count": 0,
        "result": None,
        "error": None,
        "created_at": datetime.now(UTC),
        "started_at": None,
        "finished_at": None,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


async def _request(
    app: FastAPI,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    json: dict[str, Any] | None = None,
) -> Any:
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-Tenant-Id": TENANT_A} if headers is None else headers,
    ) as client:
        return await client.request(method, path, json=json)


async def test_create_backtest_requires_tenant() -> None:
    resp = await _request(
        _app([_rule()]),
        "POST",
        f"/v1/alert-rules/{RULE_ID}/backtests",
        headers={},
        json={"days": 7},
    )
    assert resp.status_code == 401


async def test_create_backtest_queues_a_spread_rule_with_both_legs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}

    async def fake_create(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        calls.update(kwargs)
        return _run_model(**kwargs)

    monkeypatch.setattr("app.api.routes.create_run", fake_create)

    resp = await _request(
        _app([_rule(comparator="spread_above", symbol_b="BTCUSD")]),
        "POST",
        f"/v1/alert-rules/{RULE_ID}/backtests",
        json={"days": 1},
    )

    assert resp.status_code == 202
    assert calls["symbol"] == "BTCUSDT"
    assert calls["symbol_b"] == "BTCUSD"
    assert resp.json()["symbol_b"] == "BTCUSD"


async def test_create_backtest_snapshots_the_rule_and_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}

    async def fake_create(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        calls.update(kwargs)
        return _run_model(**kwargs)

    monkeypatch.setattr("app.api.routes.create_run", fake_create)

    resp = await _request(
        _app([_rule()]),
        "POST",
        f"/v1/alert-rules/{RULE_ID}/backtests",
        json={"days": 2},
    )

    assert resp.status_code == 202
    body = resp.json()
    assert body["status"] == "pending"
    assert body["rule_id"] == RULE_ID
    assert body["symbol"] == "BTCUSDT"
    assert calls["tenant_id"] == TENANT_A
    assert calls["comparator"] == "above"
    assert calls["threshold"] == 105.0
    assert calls["cooldown_seconds"] == 300
    assert calls["to_ms"] - calls["from_ms"] == 2 * 86_400_000


async def test_create_backtest_rejects_another_tenants_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def unexpected(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("another tenant's rule must not be queued")

    monkeypatch.setattr("app.api.routes.create_run", unexpected)

    resp = await _request(
        _app([_rule(tenant_id=TENANT_B)]),
        "POST",
        f"/v1/alert-rules/{RULE_ID}/backtests",
        json={"days": 7},
    )

    assert resp.status_code == 404


async def test_create_backtest_rejects_a_range_above_the_bar_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def unexpected(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("an oversized range must not be queued")

    monkeypatch.setattr("app.api.routes.create_run", unexpected)

    resp = await _request(
        _app([_rule()]),
        "POST",
        f"/v1/alert-rules/{RULE_ID}/backtests",
        json={"days": 90},
    )

    assert resp.status_code == 422
    assert str(MAX_BARS) in resp.json()["detail"]


@pytest.mark.parametrize("payload", [{"days": 0}, {"days": 91}, {"days": 7, "to_ms": -1}])
async def test_create_backtest_rejects_invalid_payload(
    monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any]
) -> None:
    async def unexpected(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("invalid input must not be queued")

    monkeypatch.setattr("app.api.routes.create_run", unexpected)

    resp = await _request(
        _app([_rule()]),
        "POST",
        f"/v1/alert-rules/{RULE_ID}/backtests",
        json=payload,
    )

    assert resp.status_code == 422


async def test_create_backtest_rejects_a_future_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def unexpected(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a future range must not be queued")

    monkeypatch.setattr("app.api.routes.create_run", unexpected)

    future = int(time.time() * 1000) + 10 * MINUTE
    resp = await _request(
        _app([_rule()]),
        "POST",
        f"/v1/alert-rules/{RULE_ID}/backtests",
        json={"days": 1, "to_ms": future},
    )

    assert resp.status_code == 422


async def test_list_backtests_is_tenant_and_rule_scoped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}

    async def fake_list(session_factory: Any, **kwargs: Any) -> list[Any]:
        calls.update(kwargs)
        return [_run_model(), _run_model(status="succeeded")]

    monkeypatch.setattr("app.api.routes.list_runs", fake_list)

    resp = await _request(
        _app(), "GET", f"/v1/backtests?rule_id={RULE_ID}&limit=5"
    )

    assert resp.status_code == 200
    assert [run["status"] for run in resp.json()] == ["pending", "succeeded"]
    assert calls == {"tenant_id": TENANT_A, "rule_id": RULE_ID, "limit": 5}


async def test_get_backtest_is_tenant_scoped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}

    async def fake_get(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        calls.update(kwargs)
        return _run_model(status="succeeded", bars=12, trigger_count=2)

    monkeypatch.setattr("app.api.routes.get_run", fake_get)

    resp = await _request(_app(), "GET", f"/v1/backtests/{RUN_ID}")

    assert resp.status_code == 200
    assert resp.json()["bars"] == 12
    assert calls == {"tenant_id": TENANT_A, "run_id": RUN_ID}


async def test_get_other_tenants_backtest_returns_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_get(session_factory: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr("app.api.routes.get_run", fake_get)

    resp = await _request(_app(), "GET", f"/v1/backtests/{RUN_ID}")

    assert resp.status_code == 404


async def test_get_backtest_rejects_invalid_id() -> None:
    resp = await _request(_app(), "GET", "/v1/backtests/not-a-uuid")

    assert resp.status_code == 404

async def test_delete_backtest_is_tenant_scoped(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, Any] = {}

    async def fake_delete(session_factory: Any, **kwargs: Any) -> bool:
        calls.update(kwargs)
        return True

    monkeypatch.setattr("app.api.routes.delete_run", fake_delete)

    resp = await _request(_app(), "DELETE", f"/v1/backtests/{RUN_ID}")

    assert resp.status_code == 200
    assert resp.json() == {"deleted": True}
    assert calls == {"tenant_id": TENANT_A, "run_id": RUN_ID}


async def test_delete_other_tenants_backtest_returns_404(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_delete(session_factory: Any, **kwargs: Any) -> bool:
        return False

    monkeypatch.setattr("app.api.routes.delete_run", fake_delete)

    resp = await _request(_app(), "DELETE", f"/v1/backtests/{RUN_ID}")

    assert resp.status_code == 404


async def test_delete_backtest_rejects_invalid_id() -> None:
    resp = await _request(_app(), "DELETE", "/v1/backtests/not-a-uuid")

    assert resp.status_code == 404


async def test_cancel_backtest_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}

    async def fake_cancel(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        calls.update(kwargs)
        return _run_model(
            status="cancelled", error="cancelled by tenant", finished_at=datetime.now(UTC)
        )

    monkeypatch.setattr("app.api.routes.cancel_run", fake_cancel)

    resp = await _request(_app(), "POST", f"/v1/backtests/{RUN_ID}/cancel")

    assert resp.status_code == 200
    assert resp.json()["status"] == "cancelled"
    assert calls == {"tenant_id": TENANT_A, "run_id": RUN_ID}

async def test_export_backtest_run_json(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_get(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        return _run_model(status="succeeded", bars=12, trigger_count=1, result={
            "bars": 12,
            "trigger_count": 1,
            "triggers": [{"open_time_ms": 1000, "close": 10.0, "value": 11.0, "matched_symbol": None}],
            "triggers_truncated": False,
            "warmup_bars": 1,
            "window_fits_history": True,
            "forward_returns": {},
            "max_adverse_excursion_pct": None,
            "longest_quiet_seconds": None,
            "evaluation": "close_based",
            "note": "ok",
        })

    monkeypatch.setattr("app.api.routes.get_run", fake_get)

    resp = await _request(_app(), "GET", f"/v1/backtests/{RUN_ID}/export?format=json")

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
    body = resp.json()
    assert body["id"] == RUN_ID
    assert body["triggers"][0]["close"] == 10.0
    assert "attachment;" in resp.headers["content-disposition"]


async def test_export_backtest_run_csv(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_get(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        return _run_model(status="succeeded", bars=12, trigger_count=0, result=None)

    monkeypatch.setattr("app.api.routes.get_run", fake_get)

    resp = await _request(_app(), "GET", f"/v1/backtests/{RUN_ID}/export?format=csv")

    assert resp.status_code == 200
    assert "text/csv" in resp.headers["content-type"]
    assert "run_id" in resp.text
    assert RUN_ID in resp.text


async def test_export_backtest_run_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_get(session_factory: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr("app.api.routes.get_run", fake_get)

    resp = await _request(_app(), "GET", f"/v1/backtests/{RUN_ID}/export?format=json")

    assert resp.status_code == 404


async def test_cancel_a_finished_run_returns_409(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def nothing_to_cancel(session_factory: Any, **kwargs: Any) -> None:
        return None

    async def finished(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        return _run_model(status="succeeded")

    monkeypatch.setattr("app.api.routes.cancel_run", nothing_to_cancel)
    monkeypatch.setattr("app.api.routes.get_run", finished)

    resp = await _request(_app(), "POST", f"/v1/backtests/{RUN_ID}/cancel")

    assert resp.status_code == 409
    assert "already succeeded" in resp.json()["detail"]


async def test_cancel_another_tenants_run_returns_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def nothing_to_cancel(session_factory: Any, **kwargs: Any) -> None:
        return None

    async def missing(session_factory: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr("app.api.routes.cancel_run", nothing_to_cancel)
    monkeypatch.setattr("app.api.routes.get_run", missing)

    resp = await _request(_app(), "POST", f"/v1/backtests/{RUN_ID}/cancel")

    assert resp.status_code == 404


async def test_cancel_backtest_rejects_invalid_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def unexpected(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("an invalid id must not reach storage")

    monkeypatch.setattr("app.api.routes.cancel_run", unexpected)

    resp = await _request(_app(), "POST", "/v1/backtests/not-a-uuid/cancel")

    assert resp.status_code == 404


async def test_retry_backtest_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}

    async def fake_retry(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        calls.update(kwargs)
        return _run_model(status="pending", bars=0, trigger_count=0, result=None)

    monkeypatch.setattr("app.api.routes.retry_run", fake_retry)

    resp = await _request(_app(), "POST", f"/v1/backtests/{RUN_ID}/retry")

    assert resp.status_code == 202
    assert resp.json()["status"] == "pending"
    assert calls == {"tenant_id": TENANT_A, "run_id": RUN_ID}


async def test_retry_a_run_that_never_failed_returns_409(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def nothing_to_retry(session_factory: Any, **kwargs: Any) -> None:
        return None

    async def succeeded(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        return _run_model(status="succeeded")

    monkeypatch.setattr("app.api.routes.retry_run", nothing_to_retry)
    monkeypatch.setattr("app.api.routes.get_run", succeeded)

    resp = await _request(_app(), "POST", f"/v1/backtests/{RUN_ID}/retry")

    assert resp.status_code == 409
    assert "only failed" in resp.json()["detail"]


async def test_retry_missing_backtest_run_returns_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def nothing_to_retry(session_factory: Any, **kwargs: Any) -> None:
        return None

    async def missing(session_factory: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr("app.api.routes.retry_run", nothing_to_retry)
    monkeypatch.setattr("app.api.routes.get_run", missing)

    resp = await _request(_app(), "POST", f"/v1/backtests/{RUN_ID}/retry")

    assert resp.status_code == 404


async def test_get_backtest_serializes_metrics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = run_backtest(
        comparator="above",
        threshold=105.0,
        window_seconds=None,
        cooldown_seconds=300,
        closes=_series([100, 110, 120, 130]),
        interval="1m",
    )

    async def fake_get(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        return _run_model(status="succeeded", bars=4, trigger_count=1, result=result)

    monkeypatch.setattr("app.api.routes.get_run", fake_get)

    resp = await _request(_app(), "GET", f"/v1/backtests/{RUN_ID}")

    assert resp.status_code == 200
    body = resp.json()
    assert body["result"]["trigger_count"] == 1
    assert body["result"]["triggers"][0]["open_time_ms"] == MINUTE
    assert body["result"]["evaluation"] == "close_based"


# ---------------------------------------------------------------------------
# HP-6: composite backtests
# ---------------------------------------------------------------------------

AND_TREE = {
    "type": "and",
    "children": [
        {
            "type": "condition",
            "symbol": "BTCUSDT",
            "comparator": "above",
            "threshold": 105.0,
            "window_seconds": None,
        },
        {
            "type": "condition",
            "symbol": "ETHUSDT",
            "comparator": "below",
            "threshold": 50.0,
            "window_seconds": None,
        },
    ],
}


def test_composite_backtest_replays_the_tree_over_each_series() -> None:
    btc = _series([100, 110, 120, 110])
    eth = _series([60, 60, 40, 40])

    result = run_backtest(
        comparator="above",
        threshold=105.0,
        window_seconds=None,
        cooldown_seconds=0,
        closes=btc,
        interval="1m",
        expression=AND_TREE,
        series={"BTCUSDT": btc, "ETHUSDT": eth},
    )

    # Fires at 120 when ETH has also crossed below 50, then again at 110,
    # because the cooldown is disabled.
    assert result["trigger_count"] == 2
    assert [t["open_time_ms"] // MINUTE for t in result["triggers"]] == [2, 3]
    assert result["triggers"][0]["matched_symbol"] == "ETHUSDT"


def test_composite_backtest_uses_only_closes_up_to_the_bar() -> None:
    """A later ETH drop must not make an earlier BTC bar trigger."""
    btc = _series([110, 110])
    eth = _series([60, 60, 40])

    result = run_backtest(
        comparator="above",
        threshold=105.0,
        window_seconds=None,
        cooldown_seconds=0,
        closes=btc,
        interval="1m",
        expression=AND_TREE,
        series={"BTCUSDT": btc, "ETHUSDT": eth},
    )

    assert result["trigger_count"] == 0


def test_composite_backtest_requires_every_referenced_series() -> None:
    btc = _series([110, 110])

    result = run_backtest(
        comparator="above",
        threshold=105.0,
        window_seconds=None,
        cooldown_seconds=0,
        closes=btc,
        interval="1m",
        expression=AND_TREE,
        series={"BTCUSDT": btc},
    )

    assert result["trigger_count"] == 0


def test_expression_warmup_and_history_fit_cover_every_leaf() -> None:
    tree = {
        "type": "or",
        "children": [
            {
                "type": "condition",
                "symbol": "BTCUSDT",
                "comparator": "pct_change_above",
                "threshold": 1.0,
                "window_seconds": 86_400,
            },
            {
                "type": "condition",
                "symbol": "BTCUSDT",
                "comparator": "spread_zscore_above",
                "threshold": 2.0,
                "symbol_b": "BTCUSD",
                "window_seconds": None,
            },
        ],
    }

    assert required_bars_for_expression(tree, "1m") == 1442

    result = run_backtest(
        comparator="pct_change_above",
        threshold=1.0,
        window_seconds=86_400,
        cooldown_seconds=0,
        closes=_series([100, 101]),
        interval="1m",
        expression=tree,
        series={"BTCUSDT": _series([100, 101]), "BTCUSD": _series([100, 101])},
    )

    assert result["window_fits_history"] is False
    assert result["warmup_bars"] == 1442


async def test_create_backtest_accepts_a_composite_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}

    async def fake_create(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        calls.update(kwargs)
        return _run_model(**kwargs)

    monkeypatch.setattr("app.api.routes.create_run", fake_create)
    expression = {
        "type": "and",
        "children": [
            {"type": "condition", "symbol": "BTCUSDT", "comparator": "above", "threshold": 1.0},
            {"type": "condition", "symbol": "ETHUSDT", "comparator": "below", "threshold": 2.0},
        ],
    }

    resp = await _request(
        _app([_rule(expression=expression)]),
        "POST",
        f"/v1/alert-rules/{RULE_ID}/backtests",
        json={"days": 1},
    )

    assert resp.status_code == 202
    assert calls["expression"] == expression


async def test_composite_worker_fetches_every_referenced_series(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []

    async def fake_fetch(*args: Any, **kwargs: Any) -> list[tuple[int, float]]:
        calls.append(kwargs)
        return _series([100, 110, 120, 130])

    async def fake_succeeded(session_factory: Any, **kwargs: Any) -> None:
        pass

    monkeypatch.setattr("app.infra.backtest_worker.fetch_closes", fake_fetch)
    monkeypatch.setattr("app.infra.backtest_worker.mark_succeeded", fake_succeeded)
    expression = {
        "type": "and",
        "children": [
            {"type": "condition", "symbol": "BTCUSDT", "comparator": "above", "threshold": 1.0},
            {"type": "condition", "symbol": "ETHUSDT", "comparator": "below", "threshold": 2.0},
        ],
    }

    await _worker()._execute(_run(expression=expression), client=None)  # type: ignore[arg-type]

    assert [call["symbol"] for call in calls] == ["BTCUSDT", "ETHUSDT"]


async def test_composite_worker_marks_a_run_failed_when_a_series_fetch_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_fetch(*args: Any, **kwargs: Any) -> list[tuple[int, float]]:
        if kwargs["symbol"] == "ETHUSDT":
            raise RuntimeError("query-service unavailable")
        return _series([100, 110])

    recorded: dict[str, Any] = {}

    async def fake_failed(session_factory: Any, **kwargs: Any) -> None:
        recorded.update(kwargs)

    monkeypatch.setattr("app.infra.backtest_worker.fetch_closes", fake_fetch)
    monkeypatch.setattr("app.infra.backtest_worker.mark_failed", fake_failed)
    expression = {
        "type": "and",
        "children": [
            {"type": "condition", "symbol": "BTCUSDT", "comparator": "above", "threshold": 1.0},
            {"type": "condition", "symbol": "ETHUSDT", "comparator": "below", "threshold": 2.0},
        ],
    }

    await _worker()._execute(_run(expression=expression), client=None)  # type: ignore[arg-type]

    assert "query-service unavailable" in recorded["error"]


# ---------------------------------------------------------------------------
# Liquidation replay
# ---------------------------------------------------------------------------


def test_liquidation_rule_replays_the_forced_order_window() -> None:
    result = run_backtest(
        comparator="liquidation_below",
        threshold=-500.0,
        window_seconds=300,
        cooldown_seconds=300,
        closes=_series([100, 101, 102, 103]),
        interval="1m",
        liquidations=[
            (0, "long", 100.0, 2.0),  # -200 at bar 0
            (MINUTE, "long", 100.0, 4.0),  # -600 total at bar 1
        ],
    )

    assert result["trigger_count"] == 1
    assert result["triggers"][0]["open_time_ms"] == MINUTE
    assert result["triggers"][0]["value"] == -600.0
    assert result["evaluation"] == "liquidation_based"


def test_liquidation_rule_without_feed_data_never_triggers() -> None:
    result = run_backtest(
        comparator="liquidation_above",
        threshold=0.0,
        window_seconds=300,
        cooldown_seconds=300,
        closes=_series([100, 101, 102]),
        interval="1m",
    )

    assert result["trigger_count"] == 0


def test_liquidation_window_expires_old_orders() -> None:
    # One big order at t=0; six minutes later it has left the 5 minute window,
    # so the small fresh order alone no longer crosses the threshold.
    result = run_backtest(
        comparator="liquidation_below",
        threshold=-500.0,
        window_seconds=300,
        cooldown_seconds=0,
        closes=_series([100, 101, 102, 103, 104, 105, 106, 107]),
        interval="1m",
        liquidations=[
            (0, "long", 100.0, 10.0),
            (6 * MINUTE, "long", 100.0, 1.0),
        ],
    )

    values = [trigger["value"] for trigger in result["triggers"]]
    assert values[0] == -1000.0
    assert result["triggers"][-1]["open_time_ms"] == 5 * MINUTE
    assert all(value <= -500.0 for value in values)


def test_imbalance_rule_reads_the_newest_stored_snapshot() -> None:
    result = run_backtest(
        comparator="book_imbalance_above",
        threshold=0.5,
        window_seconds=None,
        cooldown_seconds=300,
        closes=_series([100, 101, 102, 103]),
        interval="1m",
        imbalances=[(0, 0.1), (MINUTE + 1_000, 0.7), (3 * MINUTE, 0.2)],
    )

    # Bar 1 still sees 0.1 (0.7 arrives a second later); bar 2 sees 0.7.
    assert result["trigger_count"] == 1
    assert result["triggers"][0]["open_time_ms"] == 2 * MINUTE
    assert result["triggers"][0]["value"] == 0.7
    assert result["evaluation"] == "imbalance_based"


def test_imbalance_rule_without_feed_data_never_triggers() -> None:
    result = run_backtest(
        comparator="book_imbalance_below",
        threshold=0.0,
        window_seconds=None,
        cooldown_seconds=300,
        closes=_series([100, 101, 102]),
        interval="1m",
    )

    assert result["trigger_count"] == 0
