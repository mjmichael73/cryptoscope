"""Routes for the walk-forward optimizer.

The session fake evaluates the WHERE clause of the rule lookup, so a route that
forgot the tenant predicate would really return another tenant's rule here.
Queued-run writes are monkeypatched: the store's SQL is covered against a real
PostgreSQL in ``test_optimization_store_integration``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, Self

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Select
from sqlalchemy.sql.elements import BinaryExpression, BindParameter, BooleanClauseList

from app.api.routes import router

TENANT_A = "11111111-1111-1111-1111-111111111111"
TENANT_B = "22222222-2222-2222-2222-222222222222"
RULE_ID = "55555555-5555-5555-5555-555555555555"
RUN_ID = "66666666-6666-6666-6666-666666666666"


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


def _optimization(**overrides: Any) -> SimpleNamespace:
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
        "expression": None,
        "grid": {"thresholds": [105.0, 110.0], "windows": []},
        "train_fraction": 0.7,
        "from_ms": 0,
        "to_ms": 60_000,
        "status": "pending",
        "combinations": 0,
        "completed": 0,
        "best": None,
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


async def test_create_requires_tenant() -> None:
    resp = await _request(
        _app([_rule()]), "POST", f"/v1/alert-rules/{RULE_ID}/optimizations",
        headers={}, json={},
    )
    assert resp.status_code == 401


async def test_create_snapshots_the_rule_grid_and_split(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}

    async def fake_create(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        calls.update(kwargs)
        return _optimization(**kwargs)

    monkeypatch.setattr("app.infra.optimization_store.create_run", fake_create)

    resp = await _request(
        _app([_rule(window_seconds=300)]),
        "POST",
        f"/v1/alert-rules/{RULE_ID}/optimizations",
        json={
            "days": 2,
            "train_fraction": 0.6,
            "grid": {"thresholds": [110.0], "windows": [600]},
        },
    )

    assert resp.status_code == 202
    body = resp.json()
    assert body["status"] == "pending"
    assert body["rule_id"] == RULE_ID
    assert calls["tenant_id"] == TENANT_A
    assert calls["comparator"] == "above"
    assert calls["threshold"] == 105.0
    assert calls["window_seconds"] == 300
    assert calls["grid"] == {"thresholds": [110.0], "windows": [600]}
    assert calls["train_fraction"] == pytest.approx(0.6)
    assert calls["to_ms"] - calls["from_ms"] == 2 * 86_400_000


async def test_create_rejects_another_tenants_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def unexpected(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("another tenant's rule must not be queued")

    monkeypatch.setattr("app.infra.optimization_store.create_run", unexpected)

    resp = await _request(
        _app([_rule(tenant_id=TENANT_B)]),
        "POST",
        f"/v1/alert-rules/{RULE_ID}/optimizations",
        json={},
    )

    assert resp.status_code == 404


async def test_create_rejects_an_over_cap_grid_before_queueing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def unexpected(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("an oversized grid must not be queued")

    monkeypatch.setattr("app.infra.optimization_store.create_run", unexpected)

    resp = await _request(
        _app([_rule()]),
        "POST",
        f"/v1/alert-rules/{RULE_ID}/optimizations",
        json={"days": 1, "grid": {"thresholds": list(range(20)), "windows": [60, 120, 180, 240, 300, 360]}},
    )

    assert resp.status_code == 422
    assert "combinations" in resp.json()["detail"]


@pytest.mark.parametrize(
    "payload",
    [
        {"days": 0},
        {"days": 91},
        {"train_fraction": 0.4},
        {"grid": {"thresholds": [1.0] * 21}},
    ],
)
async def test_create_rejects_invalid_payload(
    monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any]
) -> None:
    async def unexpected(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("invalid input must not be queued")

    monkeypatch.setattr("app.infra.optimization_store.create_run", unexpected)

    resp = await _request(
        _app([_rule()]),
        "POST",
        f"/v1/alert-rules/{RULE_ID}/optimizations",
        json=payload,
    )

    assert resp.status_code == 422


async def test_get_serializes_the_ranked_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    best = {
        "threshold": 110.0,
        "window_seconds": None,
        "in_sample_triggers": 4,
        "out_sample_triggers": 2,
        "in_sample_score": 2.0,
        "out_sample_score": 1.0,
        "overfit_delta": 1.0,
    }
    result = {
        "train_fraction": 0.7,
        "split_ms": 42_000,
        "combinations": 2,
        "completed": 2,
        "best": best,
        "rows": [best],
    }

    async def fake_get(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        assert kwargs == {"tenant_id": TENANT_A, "run_id": RUN_ID}
        return _optimization(status="succeeded", combinations=2, completed=2, best=best, result=result)

    monkeypatch.setattr("app.infra.optimization_store.get_run", fake_get)

    resp = await _request(_app(), "GET", f"/v1/optimizations/{RUN_ID}")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "succeeded"
    assert body["best"]["threshold"] == 110.0
    assert body["result"]["split_ms"] == 42_000
    assert body["result"]["rows"][0]["out_sample_score"] == 1.0


async def test_get_rejects_invalid_id() -> None:
    resp = await _request(_app(), "GET", "/v1/optimizations/not-a-uuid")
    assert resp.status_code == 404


async def test_get_another_tenants_run_returns_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_get(session_factory: Any, **kwargs: Any) -> None:
        assert kwargs["tenant_id"] == TENANT_A
        return None

    monkeypatch.setattr("app.infra.optimization_store.get_run", fake_get)

    resp = await _request(_app(), "GET", f"/v1/optimizations/{RUN_ID}")
    assert resp.status_code == 404

async def test_delete_optimization_run_is_tenant_scoped(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, Any] = {}

    async def fake_delete(session_factory: Any, **kwargs: Any) -> bool:
        calls.update(kwargs)
        return True

    monkeypatch.setattr("app.infra.optimization_store.delete_run", fake_delete)

    resp = await _request(_app(), "DELETE", f"/v1/optimizations/{RUN_ID}")

    assert resp.status_code == 200
    assert resp.json() == {"deleted": True}
    assert calls == {"tenant_id": TENANT_A, "run_id": RUN_ID, "kind": "rule"}


async def test_delete_optimization_run_missing_returns_404(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_delete(session_factory: Any, **kwargs: Any) -> bool:
        return False

    monkeypatch.setattr("app.infra.optimization_store.delete_run", fake_delete)

    resp = await _request(_app(), "DELETE", f"/v1/optimizations/{RUN_ID}")
    assert resp.status_code == 404


async def test_delete_optimization_run_rejects_invalid_id() -> None:
    resp = await _request(_app(), "DELETE", "/v1/optimizations/not-a-uuid")
    assert resp.status_code == 404

async def test_delete_strategy_optimization_run_is_tenant_scoped(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, Any] = {}

    async def fake_delete(session_factory: Any, **kwargs: Any) -> bool:
        calls.update(kwargs)
        return True

    monkeypatch.setattr("app.infra.optimization_store.delete_run", fake_delete)

    resp = await _request(_app(), "DELETE", f"/v1/strategy-optimizations/{RUN_ID}")

    assert resp.status_code == 200
    assert resp.json() == {"deleted": True}
    assert calls == {"tenant_id": TENANT_A, "run_id": RUN_ID, "kind": "strategy"}


async def test_delete_strategy_optimization_run_missing_returns_404(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_delete(session_factory: Any, **kwargs: Any) -> bool:
        return False

    monkeypatch.setattr("app.infra.optimization_store.delete_run", fake_delete)

    resp = await _request(_app(), "DELETE", f"/v1/strategy-optimizations/{RUN_ID}")
    assert resp.status_code == 404


async def test_cancel_a_finished_run_returns_409(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def no_cancel(session_factory: Any, **kwargs: Any) -> None:
        return None

    async def finished(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        return _optimization(status="succeeded")

    monkeypatch.setattr("app.infra.optimization_store.cancel_run", no_cancel)
    monkeypatch.setattr("app.infra.optimization_store.get_run", finished)

    resp = await _request(_app(), "POST", f"/v1/optimizations/{RUN_ID}/cancel")
    assert resp.status_code == 409
    assert "succeeded" in resp.json()["detail"]


async def test_retry_rejects_a_run_that_never_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def no_retry(session_factory: Any, **kwargs: Any) -> None:
        return None

    async def running(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        return _optimization(status="running")

    monkeypatch.setattr("app.infra.optimization_store.retry_run", no_retry)
    monkeypatch.setattr("app.infra.optimization_store.get_run", running)

    resp = await _request(_app(), "POST", f"/v1/optimizations/{RUN_ID}/retry")
    assert resp.status_code == 409
    assert "running" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# Strategy sweeps (the same queue, their own routes)
# ---------------------------------------------------------------------------

STRATEGY_ID = "77777777-7777-7777-7777-777777777777"


def _strategy(**overrides: Any) -> SimpleNamespace:
    defaults: dict[str, Any] = {
        "id": STRATEGY_ID,
        "tenant_id": TENANT_A,
        "name": "Momentum",
        "symbol": "BTCUSDT",
        "interval": "1m",
        "entry_expression": {
            "type": "condition",
            "symbol": "BTCUSDT",
            "comparator": "above",
            "threshold": 100.0,
        },
        "exit_expression": {
            "type": "condition",
            "symbol": "BTCUSDT",
            "comparator": "below",
            "threshold": 90.0,
        },
        "position_size": 0.5,
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


async def test_strategy_create_snapshots_the_grid_and_split(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}

    async def fake_create(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        calls.update(kwargs)
        return _optimization(**{"rule_id": None, "kind": "strategy", **kwargs})

    monkeypatch.setattr(
        "app.infra.optimization_store.create_strategy_run", fake_create
    )

    resp = await _request(
        _app([_strategy()]),
        "POST",
        f"/v1/strategies/{STRATEGY_ID}/optimizations",
        json={
            "days": 2,
            "train_fraction": 0.6,
            "grid": {"entry_thresholds": [110.0], "exit_thresholds": [95.0]},
        },
    )

    assert resp.status_code == 202
    assert resp.json()["status"] == "pending"
    assert calls["tenant_id"] == TENANT_A
    assert calls["strategy_id"] == STRATEGY_ID
    assert calls["grid"] == {
        "entry_thresholds": [110.0],
        "exit_thresholds": [95.0],
    }
    assert calls["train_fraction"] == pytest.approx(0.6)
    assert calls["snapshot"]["entry_expression"]["threshold"] == 100.0
    assert calls["snapshot"]["exit_expression"]["threshold"] == 90.0
    assert calls["snapshot"]["position_size"] == 0.5
    assert calls["to_ms"] - calls["from_ms"] == 2 * 86_400_000


async def test_strategy_create_rejects_another_tenants_strategy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def unexpected(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("another tenant's strategy must not be queued")

    monkeypatch.setattr(
        "app.infra.optimization_store.create_strategy_run", unexpected
    )

    resp = await _request(
        _app([_strategy(tenant_id=TENANT_B)]),
        "POST",
        f"/v1/strategies/{STRATEGY_ID}/optimizations",
        json={},
    )

    assert resp.status_code == 404


async def test_strategy_create_rejects_an_over_cap_grid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def unexpected(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("an oversized grid must not be queued")

    monkeypatch.setattr(
        "app.infra.optimization_store.create_strategy_run", unexpected
    )

    resp = await _request(
        _app([_strategy()]),
        "POST",
        f"/v1/strategies/{STRATEGY_ID}/optimizations",
        json={
            "days": 1,
            "grid": {
                "entry_thresholds": list(range(10)),
                "exit_thresholds": list(range(10)),
            },
        },
    )

    assert resp.status_code == 422
    assert "combinations" in resp.json()["detail"]


async def test_strategy_run_read_is_tenant_scoped() -> None:
    run = _optimization(
        id=RUN_ID, kind="strategy", strategy_id=STRATEGY_ID, rule_id=None
    )

    resp = await _request(_app([run]), "GET", f"/v1/strategy-optimizations/{RUN_ID}")
    assert resp.status_code == 200
    assert resp.json()["strategy_id"] == STRATEGY_ID

    resp = await _request(
        _app([run]),
        "GET",
        f"/v1/strategy-optimizations/{RUN_ID}",
        headers={"X-Tenant-Id": TENANT_B},
    )
    assert resp.status_code == 404
