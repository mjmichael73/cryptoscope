from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, Self

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Delete
from sqlalchemy.sql.elements import (
    BinaryExpression,
    BindParameter,
    BooleanClauseList,
    False_,
    Null,
    True_,
)

from app.api.routes import router
from app.infra.db import AlertRuleModel, AlertTriggerModel

TENANT_A = "11111111-1111-1111-1111-111111111111"
TENANT_B = "22222222-2222-2222-2222-222222222222"


# ---------------------------------------------------------------------------
# Fakes
#
# These evaluate the WHERE clause and DELETE target of the statement the route
# builds, so a route that forgets a tenant predicate really does leak another
# tenant's rows in these tests.
# ---------------------------------------------------------------------------


def _operand_value(operand: Any) -> Any:
    if isinstance(operand, BindParameter):
        return operand.value
    if isinstance(operand, True_):
        return True
    if isinstance(operand, False_):
        return False
    if isinstance(operand, Null):
        return None
    return operand


def _criteria(clause: Any) -> list[tuple[str, str, Any]]:
    found: list[tuple[str, str, Any]] = []
    if clause is None:
        return found
    if isinstance(clause, BooleanClauseList):
        for part in clause.clauses:
            found.extend(_criteria(part))
        return found
    if isinstance(clause, BinaryExpression):
        name = getattr(clause.left, "name", None)
        if isinstance(name, str):
            op = getattr(clause.operator, "__name__", "eq")
            found.append((name, op, _operand_value(clause.right)))
    return found


def _matches(row: Any, criteria: list[tuple[str, str, Any]]) -> bool:
    for name, op, value in criteria:
        actual = getattr(row, name, None)
        if op == "eq":
            if actual != value:
                return False
        elif op == "lt":
            if actual is None or not (actual < value):
                return False
        elif op == "le":
            if actual is None or not (actual <= value):
                return False
        elif op == "gt":
            if actual is None or not (actual > value):
                return False
        elif op == "ge":
            if actual is None or not (actual >= value):
                return False
        elif op == "is_":
            if actual is not value:
                return False
        elif op == "is_not":
            if actual is value:
                return False
        else:
            if actual != value:
                return False
    return True


class FakeResult:
    def __init__(self, rows: list[Any], rowcount: int | None = None) -> None:
        self._rows = rows
        self.rowcount = len(rows) if rowcount is None else rowcount

    def scalars(self) -> Self:
        return self

    def all(self) -> list[Any]:
        return self._rows

    def scalar_one_or_none(self) -> Any | None:
        return self._rows[0] if self._rows else None


class FakeSession:
    def __init__(self, rules: list[Any], triggers: list[Any]) -> None:
        self._rules = rules
        self._triggers = triggers

    async def execute(self, query: Any) -> FakeResult:
        if isinstance(query, Delete):
            criteria = _criteria(query.whereclause)
            if query.table.name == AlertTriggerModel.__tablename__:
                rows = self._triggers
                matched = [row for row in rows if _matches(row, criteria)]
                rows[:] = [row for row in rows if not _matches(row, criteria)]
                return FakeResult(matched, rowcount=len(matched))
            raise AssertionError(f"unexpected delete target: {query.table.name}")

        entity = query.column_descriptions[0]["entity"]
        rows = self._rules if entity is AlertRuleModel else self._triggers
        criteria = _criteria(query.whereclause)
        return FakeResult([row for row in rows if _matches(row, criteria)])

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


class FakeSessionFactory:
    def __init__(
        self,
        rules: list[Any] | None = None,
        triggers: list[Any] | None = None,
    ) -> None:
        self.rules = rules if rules is not None else []
        self.triggers = triggers if triggers is not None else []

    def __call__(self) -> FakeSession:
        return FakeSession(rules=self.rules, triggers=self.triggers)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def app() -> FastAPI:
    application = FastAPI()
    application.include_router(router)
    application.state.session_factory = FakeSessionFactory()
    return application


@pytest.fixture
async def client(app: FastAPI) -> AsyncClient:
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"X-Tenant-Id": TENANT_A},
    ) as ac:
        yield ac


@pytest.fixture
def store(app: FastAPI) -> Any:
    """Seed the fake tables and return the factory holding them."""

    def seed(
        rules: list[Any] | None = None, triggers: list[Any] | None = None
    ) -> FakeSessionFactory:
        factory = FakeSessionFactory(rules=list(rules or []), triggers=list(triggers or []))
        app.state.session_factory = factory
        return factory

    return seed


def _rule(**overrides: Any) -> SimpleNamespace:
    defaults: dict[str, Any] = {
        "id": "rule-1",
        "tenant_id": TENANT_A,
        "symbol": "BTCUSDT",
        "comparator": "above",
        "threshold": 50000.0,
        "status": "active",
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
        "interval": "1m",
        "window_seconds": None,
        "cooldown_seconds": 300,
        "symbol_b": None,
        "expression": None,
        "schema_version": 1,
        "paper_action": None,
        "paper_portfolio_id": None,
        "snoozed_until": None,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _trigger(**overrides: Any) -> SimpleNamespace:
    defaults: dict[str, Any] = {
        "id": "trg-1",
        "tenant_id": TENANT_A,
        "rule_id": "rule-1",
        "symbol": "BTCUSDT",
        "comparator": "above",
        "threshold": 50000.0,
        "current_value": 51000.0,
        "triggered_at": datetime.now(UTC),
        "acknowledged": False,
        "interval": "1m",
        "window_seconds": None,
        "symbol_b": None,
        "expression": None,
        "matched_symbol": None,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


async def _client(app: FastAPI, headers: dict[str, str] | None = None) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers=headers or {}
    )


# ---------------------------------------------------------------------------
# Health and tenant identity
# ---------------------------------------------------------------------------


async def test_healthz(client: AsyncClient) -> None:
    resp = await client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


async def test_healthz_does_not_require_tenant(app: FastAPI) -> None:
    async with await _client(app) as ac:
        resp = await ac.get("/healthz")
    assert resp.status_code == 200


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/v1/alert-rules"),
        ("GET", "/v1/alert-rules/rule-1"),
        ("GET", "/v1/triggers"),
        ("POST", "/v1/triggers/trg-1/ack"),
        ("DELETE", "/v1/triggers"),
    ],
)
async def test_routes_reject_missing_tenant(
    app: FastAPI, method: str, path: str
) -> None:
    async with await _client(app) as ac:
        resp = await ac.request(method, path)
    assert resp.status_code == 401


async def test_routes_reject_unusable_tenant(app: FastAPI) -> None:
    async with await _client(app, {"X-Tenant-Id": "demo-tenant"}) as ac:
        resp = await ac.get("/v1/alert-rules")
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Alert rules
# ---------------------------------------------------------------------------


async def test_list_alert_rules_empty(client: AsyncClient) -> None:
    resp = await client.get("/v1/alert-rules")
    assert resp.status_code == 200
    assert resp.json() == []


async def test_list_alert_rules_returns_only_own_tenant(store: Any, client: AsyncClient) -> None:
    store(rules=[_rule(id="rule-a"), _rule(id="rule-b", tenant_id=TENANT_B)])
    resp = await client.get("/v1/alert-rules")
    assert resp.status_code == 200
    assert [rule["id"] for rule in resp.json()] == ["rule-a"]


async def test_list_alert_rules_ignores_tenant_filter_param(
    store: Any, client: AsyncClient
) -> None:
    store(rules=[_rule(id="rule-a"), _rule(id="rule-b", tenant_id=TENANT_B)])
    resp = await client.get(f"/v1/alert-rules?tenant_id={TENANT_B}")
    assert resp.status_code == 200
    assert [rule["id"] for rule in resp.json()] == ["rule-a"]


async def test_get_own_alert_rule(store: Any, client: AsyncClient) -> None:
    store(rules=[_rule(id="rule-a")])
    resp = await client.get("/v1/alert-rules/rule-a")
    assert resp.status_code == 200
    assert resp.json()["id"] == "rule-a"


async def test_get_other_tenant_rule_returns_404(store: Any, client: AsyncClient) -> None:
    store(rules=[_rule(id="rule-b", tenant_id=TENANT_B)])
    resp = await client.get("/v1/alert-rules/rule-b")
    assert resp.status_code == 404


async def test_get_alert_rule_not_found(client: AsyncClient) -> None:
    resp = await client.get("/v1/alert-rules/non-existent")
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Triggers
# ---------------------------------------------------------------------------


async def test_list_triggers_empty(client: AsyncClient) -> None:
    resp = await client.get("/v1/triggers")
    assert resp.status_code == 200
    assert resp.json() == []


async def test_list_triggers_returns_only_own_tenant(store: Any, client: AsyncClient) -> None:
    store(triggers=[_trigger(id="trg-a"), _trigger(id="trg-b", tenant_id=TENANT_B)])
    resp = await client.get("/v1/triggers")
    assert resp.status_code == 200
    assert [trigger["id"] for trigger in resp.json()] == ["trg-a"]


async def test_list_triggers_ignores_tenant_filter_param(
    store: Any, client: AsyncClient
) -> None:
    store(triggers=[_trigger(id="trg-a"), _trigger(id="trg-b", tenant_id=TENANT_B)])
    resp = await client.get(f"/v1/triggers?tenant_id={TENANT_B}")
    assert resp.status_code == 200
    assert [trigger["id"] for trigger in resp.json()] == ["trg-a"]


async def test_ack_trigger_marks_acknowledged(store: Any, client: AsyncClient) -> None:
    store(triggers=[_trigger(id="trg-1")])
    resp = await client.post("/v1/triggers/trg-1/ack")
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == "trg-1"
    assert data["acknowledged"] is True


async def test_ack_other_tenant_trigger_returns_404(
    store: Any, client: AsyncClient
) -> None:
    factory = store(triggers=[_trigger(id="trg-b", tenant_id=TENANT_B)])
    resp = await client.post("/v1/triggers/trg-b/ack")
    assert resp.status_code == 404
    assert factory.triggers[0].acknowledged is False


async def test_ack_unknown_trigger_returns_404(client: AsyncClient) -> None:
    resp = await client.post("/v1/triggers/no-such-trigger/ack")
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Trigger history clearing
# ---------------------------------------------------------------------------


async def test_clear_all_triggers(store: Any, client: AsyncClient) -> None:
    store(triggers=[_trigger(id="trg-1"), _trigger(id="trg-2", acknowledged=True)])
    resp = await client.delete("/v1/triggers")
    assert resp.status_code == 200
    assert resp.json() == {"deleted": 2}


async def test_clear_acknowledged_only(store: Any, client: AsyncClient) -> None:
    store(triggers=[_trigger(id="trg-1"), _trigger(id="trg-2", acknowledged=True)])
    resp = await client.delete("/v1/triggers?acknowledged_only=true")
    assert resp.status_code == 200
    assert resp.json() == {"deleted": 1}


async def test_clear_empty_history(client: AsyncClient) -> None:
    resp = await client.delete("/v1/triggers")
    assert resp.status_code == 200
    assert resp.json() == {"deleted": 0}


async def test_clear_triggers_leaves_other_tenant_history(
    store: Any, client: AsyncClient
) -> None:
    factory = store(
        triggers=[
            _trigger(id="trg-a-1"),
            _trigger(id="trg-b-1", tenant_id=TENANT_B),
            _trigger(id="trg-a-2", acknowledged=True),
        ]
    )
    resp = await client.delete("/v1/triggers")
    assert resp.status_code == 200
    assert resp.json() == {"deleted": 2}
    assert [trigger.id for trigger in factory.triggers] == ["trg-b-1"]


async def test_clear_acknowledged_only_leaves_other_tenant_history(
    store: Any, client: AsyncClient
) -> None:
    factory = store(
        triggers=[
            _trigger(id="trg-a-1", acknowledged=True),
            _trigger(id="trg-b-1", tenant_id=TENANT_B, acknowledged=True),
        ]
    )
    resp = await client.delete("/v1/triggers?acknowledged_only=true")
    assert resp.status_code == 200
    assert resp.json() == {"deleted": 1}
    assert [trigger.id for trigger in factory.triggers] == ["trg-b-1"]

async def test_prune_triggers_deletes_only_old_rows_for_tenant(
    store: Any, client: AsyncClient
) -> None:
    old = datetime.now(UTC) - timedelta(days=40)
    recent = datetime.now(UTC) - timedelta(days=2)
    factory = store(
        triggers=[
            _trigger(id="trg-old", triggered_at=old),
            _trigger(id="trg-recent", triggered_at=recent),
            _trigger(id="trg-other", tenant_id=TENANT_B, triggered_at=old),
        ]
    )
    resp = await client.post("/v1/triggers/prune", json={"older_than_days": 30})
    assert resp.status_code == 200
    assert resp.json() == {"deleted": 1}
    assert sorted(t.id for t in factory.triggers) == ["trg-other", "trg-recent"]


async def test_prune_triggers_validates_days(client: AsyncClient) -> None:
    resp = await client.post("/v1/triggers/prune", json={"older_than_days": 0})
    assert resp.status_code == 422



# ---------------------------------------------------------------------------
# Admin price-history backfill jobs
# ---------------------------------------------------------------------------

BACKFILL_BODY = {
    "symbol": "btcusdt",
    "interval": "5m",
    "days": 2,
    "to_ms": 1_700_000_000_000,
}

JOB_ID = "33333333-3333-3333-3333-333333333333"


def _job(**overrides: Any) -> SimpleNamespace:
    defaults: dict[str, Any] = {
        "id": JOB_ID,
        "tenant_id": TENANT_A,
        "symbol": "BTCUSDT",
        "interval": "5m",
        "from_ms": 1_699_855_700_000,
        "to_ms": 1_700_000_000_000,
        "status": "pending",
        "imported": 0,
        "stored": 0,
        "error": None,
        "created_at": datetime.now(UTC),
        "started_at": None,
        "finished_at": None,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


async def test_backfill_requires_tenant(app: FastAPI) -> None:
    async with await _client(app) as ac:
        resp = await ac.post("/v1/admin/price-history/backfill", json=BACKFILL_BODY)
    assert resp.status_code == 401


async def test_create_backfill_enqueues_a_job(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: dict[str, Any] = {}

    async def fake_create(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        calls.update(kwargs)
        return _job(**kwargs)

    monkeypatch.setattr("app.api.routes.create_job", fake_create)
    app.state.settings = SimpleNamespace(price_history_maxlen=480)

    resp = await client.post("/v1/admin/price-history/backfill", json=BACKFILL_BODY)

    assert resp.status_code == 202
    body = resp.json()
    assert body["id"] == JOB_ID
    assert body["status"] == "pending"
    assert body["symbol"] == "BTCUSDT"
    assert body["interval"] == "5m"

    assert calls["tenant_id"] == TENANT_A
    assert calls["symbol"] == "BTCUSDT"
    assert calls["interval"] == "5m"
    # The window is capped at enough candles to fill the 480-close history:
    # (480 + 1) * 5m = 144,300,000 ms, not the full two days.
    assert calls["to_ms"] - calls["from_ms"] == 144_300_000


@pytest.mark.parametrize(
    "payload",
    [
        {**BACKFILL_BODY, "symbol": "BTC-USDT"},
        {**BACKFILL_BODY, "interval": "2h"},
        {**BACKFILL_BODY, "days": 0},
        {**BACKFILL_BODY, "to_ms": 4_000_000_000_000},
    ],
)
async def test_create_backfill_rejects_invalid_input(
    app: FastAPI,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    payload: dict[str, Any],
) -> None:
    async def unexpected(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("invalid input must not be enqueued")

    monkeypatch.setattr("app.api.routes.create_job", unexpected)

    resp = await client.post("/v1/admin/price-history/backfill", json=payload)

    assert resp.status_code == 422


async def test_list_backfill_jobs_is_tenant_scoped(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: dict[str, Any] = {}

    async def fake_list(
        session_factory: Any, **kwargs: Any
    ) -> list[SimpleNamespace]:
        calls.update(kwargs)
        return [_job(), _job(id="44444444-4444-4444-4444-444444444444", status="failed")]

    monkeypatch.setattr("app.api.routes.list_jobs", fake_list)

    resp = await client.get("/v1/admin/price-history/backfill?limit=5")

    assert resp.status_code == 200
    assert [job["status"] for job in resp.json()] == ["pending", "failed"]
    assert calls == {"tenant_id": TENANT_A, "limit": 5}


async def test_get_backfill_job_is_tenant_scoped(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: dict[str, Any] = {}

    async def fake_get(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        calls.update(kwargs)
        return _job(status="succeeded", imported=480, stored=480)

    monkeypatch.setattr("app.api.routes.get_job", fake_get)

    resp = await client.get(f"/v1/admin/price-history/backfill/{JOB_ID}")

    assert resp.status_code == 200
    assert resp.json()["status"] == "succeeded"
    assert resp.json()["stored"] == 480
    assert calls == {"tenant_id": TENANT_A, "job_id": JOB_ID}


async def test_get_other_tenants_backfill_job_returns_404(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_get(session_factory: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr("app.api.routes.get_job", fake_get)

    resp = await client.get(f"/v1/admin/price-history/backfill/{JOB_ID}")

    assert resp.status_code == 404


async def test_get_backfill_job_rejects_invalid_id(client: AsyncClient) -> None:
    resp = await client.get("/v1/admin/price-history/backfill/not-a-uuid")
    assert resp.status_code == 404


async def test_cancel_backfill_job(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: dict[str, Any] = {}

    async def fake_cancel(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        calls.update(kwargs)
        return _job(status="cancelled", error="cancelled by administrator")

    monkeypatch.setattr("app.api.routes.cancel_job", fake_cancel)

    resp = await client.post(f"/v1/admin/price-history/backfill/{JOB_ID}/cancel")

    assert resp.status_code == 200
    assert resp.json()["status"] == "cancelled"
    assert calls == {"tenant_id": TENANT_A, "job_id": JOB_ID}


async def test_cancel_terminal_backfill_job_returns_409(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def nothing_to_cancel(session_factory: Any, **kwargs: Any) -> None:
        return None

    async def fake_get(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        return _job(status="succeeded")

    monkeypatch.setattr("app.api.routes.cancel_job", nothing_to_cancel)
    monkeypatch.setattr("app.api.routes.get_job", fake_get)

    resp = await client.post(f"/v1/admin/price-history/backfill/{JOB_ID}/cancel")

    assert resp.status_code == 409
    assert "already succeeded" in resp.json()["detail"]


async def test_cancel_missing_backfill_job_returns_404(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def nothing_to_cancel(session_factory: Any, **kwargs: Any) -> None:
        return None

    async def fake_get(session_factory: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr("app.api.routes.cancel_job", nothing_to_cancel)
    monkeypatch.setattr("app.api.routes.get_job", fake_get)

    resp = await client.post(f"/v1/admin/price-history/backfill/{JOB_ID}/cancel")

    assert resp.status_code == 404


async def test_cancel_backfill_job_rejects_invalid_id(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def unexpected(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("an invalid id must not reach storage")

    monkeypatch.setattr("app.api.routes.cancel_job", unexpected)

    resp = await client.post("/v1/admin/price-history/backfill/not-a-uuid/cancel")

    assert resp.status_code == 404


async def test_retry_backfill_job(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: dict[str, Any] = {}

    async def fake_retry(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        calls.update(kwargs)
        return _job(status="pending", imported=0, stored=0, error=None)

    monkeypatch.setattr("app.api.routes.retry_job", fake_retry)

    resp = await client.post(f"/v1/admin/price-history/backfill/{JOB_ID}/retry")

    assert resp.status_code == 202
    assert resp.json()["status"] == "pending"
    assert calls == {"tenant_id": TENANT_A, "job_id": JOB_ID}


async def test_retry_non_failed_backfill_job_returns_409(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def nothing_to_retry(session_factory: Any, **kwargs: Any) -> None:
        return None

    async def fake_get(session_factory: Any, **kwargs: Any) -> SimpleNamespace:
        return _job(status="succeeded")

    monkeypatch.setattr("app.api.routes.retry_job", nothing_to_retry)
    monkeypatch.setattr("app.api.routes.get_job", fake_get)

    resp = await client.post(f"/v1/admin/price-history/backfill/{JOB_ID}/retry")

    assert resp.status_code == 409
    assert "only failed" in resp.json()["detail"]


async def test_retry_missing_backfill_job_returns_404(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def nothing_to_retry(session_factory: Any, **kwargs: Any) -> None:
        return None

    async def fake_get(session_factory: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr("app.api.routes.retry_job", nothing_to_retry)
    monkeypatch.setattr("app.api.routes.get_job", fake_get)

    resp = await client.post(f"/v1/admin/price-history/backfill/{JOB_ID}/retry")

    assert resp.status_code == 404


async def test_cancel_backfill_job_requires_tenant(app: FastAPI) -> None:
    async with await _client(app) as ac:
        resp = await ac.post(f"/v1/admin/price-history/backfill/{JOB_ID}/cancel")
    assert resp.status_code == 401


async def test_alert_rule_response_includes_the_composite_expression(
    store: Any, client: AsyncClient
) -> None:
    expression = {
        "type": "and",
        "children": [
            {"type": "condition", "symbol": "BTCUSDT", "comparator": "above", "threshold": 1.0},
            {"type": "condition", "symbol": "ETHUSDT", "comparator": "below", "threshold": 2.0},
        ],
    }
    store(rules=[_rule(expression=expression, schema_version=1)])

    resp = await client.get("/v1/alert-rules")

    assert resp.status_code == 200
    body = resp.json()[0]
    assert body["expression"] == expression
    assert body["schema_version"] == 1


class TestReplayTriggers:
    """Synchronous rule evaluation that feeds the replay timeline."""

    def _settings(self) -> SimpleNamespace:
        return SimpleNamespace(
            query_service_url="http://query-service:8000",
            internal_auth_token="shared",
            price_history_maxlen=480,
            price_history_retention_maxlen=10_080,
        )

    @staticmethod
    def _window() -> tuple[int, int]:
        now_ms = int(datetime.now(UTC).timestamp() * 1000)
        return now_ms - 3 * 60_000, now_ms

    async def test_returns_trigger_markers(
        self, app: FastAPI, store: Any, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from_ms, to_ms = self._window()
        store(rules=[_rule(threshold=50_000.0, cooldown_seconds=300)])
        app.state.settings = self._settings()
        calls: dict[str, Any] = {}

        async def fake_fetch(cl: Any, settings: Any, **kwargs: Any) -> list[tuple[int, float]]:
            calls.update(kwargs)
            return [
                (from_ms, 49_000.0),
                (from_ms + 60_000, 51_000.0),
                (from_ms + 120_000, 52_000.0),
            ]

        monkeypatch.setattr("app.infra.backtest_worker.fetch_closes", fake_fetch)
        resp = await client.post(
            "/v1/alert-rules/rule-1/replay-triggers",
            json={"from_ms": from_ms, "to_ms": to_ms},
        )

        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["rule_id"] == "rule-1"
        assert body["symbol"] == "BTCUSDT"
        assert body["bars"] == 3
        # The cooldown suppresses the third bar, matching live evaluation.
        assert body["trigger_count"] == 1
        assert body["triggers"][0]["open_time_ms"] == from_ms + 60_000
        assert body["triggers"][0]["close"] == 51_000.0
        assert calls["tenant_id"] == TENANT_A
        assert calls["symbol"] == "BTCUSDT"

    async def test_is_tenant_scoped(
        self, app: FastAPI, store: Any, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from_ms, to_ms = self._window()
        store(rules=[_rule(tenant_id=TENANT_B)])
        app.state.settings = self._settings()
        monkeypatch.setattr(
            "app.infra.backtest_worker.fetch_closes",
            lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not fetch")),
        )

        resp = await client.post(
            "/v1/alert-rules/rule-1/replay-triggers",
            json={"from_ms": from_ms, "to_ms": to_ms},
        )

        assert resp.status_code == 404

    async def test_rejects_a_reversed_window(
        self, app: FastAPI, store: Any, client: AsyncClient
    ) -> None:
        store(rules=[_rule()])
        app.state.settings = self._settings()

        resp = await client.post(
            "/v1/alert-rules/rule-1/replay-triggers",
            json={"from_ms": 2_000, "to_ms": 1_000},
        )

        assert resp.status_code == 422


class TestDerivativeRoutes:
    async def test_lists_samples_for_a_symbol(self, client: AsyncClient, monkeypatch) -> None:
        from app.infra import derivatives_store

        async def fake_list(session, symbol, limit, since_ms=None):
            assert symbol == "BTCUSDT"
            assert limit == 2
            return [
                SimpleNamespace(
                    symbol="BTCUSDT",
                    ts_millis=1,
                    funding_rate=0.0001,
                    mark_price=100.0,
                    open_interest=5.0,
                    long_short_ratio=1.5,
                    source="binance",
                ),
                SimpleNamespace(
                    symbol="BTCUSDT",
                    ts_millis=2,
                    funding_rate=0.0002,
                    mark_price=101.0,
                    open_interest=6.0,
                    long_short_ratio=1.6,
                    source="binance",
                ),
            ]

        monkeypatch.setattr(derivatives_store, "list_samples", fake_list)
        resp = await client.get(
            "/v1/derivatives", params={"symbol": " btcusdt ", "limit": 2}
        )

        assert resp.status_code == 200
        body = resp.json()
        assert [row["ts_ms"] for row in body] == [1, 2]
        assert body[0]["annualized_funding_pct"] == pytest.approx(10.95)

    async def test_requires_symbol(self, client: AsyncClient) -> None:
        assert (await client.get("/v1/derivatives")).status_code == 422

    async def test_requires_tenant_header(self, app: FastAPI) -> None:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            resp = await ac.get("/v1/derivatives", params={"symbol": "BTCUSDT"})
        assert resp.status_code == 401


class TestMarketDigestRoutes:
    async def test_settings_round_trip(self, client: AsyncClient, monkeypatch) -> None:
        from app.infra import market_digest_store

        state = {"enabled": False, "hour": 8}

        async def fake_get(session_factory, tenant_id):
            return SimpleNamespace(**state)

        async def fake_save(session_factory, tenant_id, *, enabled, hour):
            state.update(enabled=enabled, hour=hour)
            return SimpleNamespace(**state)

        monkeypatch.setattr(market_digest_store, "get_settings", fake_get)
        monkeypatch.setattr(market_digest_store, "save_settings", fake_save)

        current = await client.get("/v1/market-digest-settings")
        assert current.json() == {"enabled": False, "hour": 8}

        saved = await client.put(
            "/v1/market-digest-settings", json={"enabled": True, "hour": 21}
        )
        assert saved.json() == {"enabled": True, "hour": 21}

    async def test_invalid_hour_is_rejected(self, client: AsyncClient) -> None:
        response = await client.put(
            "/v1/market-digest-settings", json={"enabled": True, "hour": 24}
        )
        assert response.status_code == 422

    async def test_lists_and_reads_reports(
        self, client: AsyncClient, monkeypatch
    ) -> None:
        from datetime import UTC, datetime, timedelta

        from app.infra import market_digest_store

        row = SimpleNamespace(
            id="d-1",
            digest_date="2026-12-19",
            status="sent",
            created_at=datetime.now(UTC),
            content="Market digest",
        )

        async def fake_list(session_factory, tenant_id, limit):
            assert tenant_id == TENANT_A
            return [row]

        async def fake_get(session_factory, tenant_id, report_id):
            return row if report_id == "d-1" else None

        monkeypatch.setattr(market_digest_store, "list_reports", fake_list)
        monkeypatch.setattr(market_digest_store, "get_report", fake_get)

        listed = await client.get("/v1/market-digests")
        assert [report["id"] for report in listed.json()] == ["d-1"]

        detail = await client.get("/v1/market-digests/d-1")
        assert detail.json()["content"] == "Market digest"
        assert (await client.get("/v1/market-digests/missing")).status_code == 404


class TestAlertRulePreview:
    """The unsaved-rule dry run reuses the replay engine without persisting."""

    def _settings(self) -> SimpleNamespace:
        return SimpleNamespace(
            query_service_url="http://query-service:8000",
            internal_auth_token="shared",
            price_history_maxlen=480,
            price_history_retention_maxlen=10_080,
        )

    async def test_previews_an_unsaved_flat_rule(
        self, app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app.state.settings = self._settings()
        calls: dict[str, Any] = {}

        async def fake_fetch(cl: Any, settings: Any, **kwargs: Any) -> list[tuple[int, float]]:
            calls.update(kwargs)
            base = kwargs["to_ms"] - 3 * 60_000
            return [
                (base, 49_000.0),
                (base + 60_000, 51_000.0),
                (base + 120_000, 52_000.0),
            ]

        monkeypatch.setattr("app.infra.backtest_worker.fetch_closes", fake_fetch)
        resp = await client.post(
            "/v1/alert-rules/preview",
            json={
                "symbol": "BTCUSDT",
                "comparator": "above",
                "threshold": 50_000.0,
                "interval": "1m",
                "bars": 3,
            },
        )

        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["symbol"] == "BTCUSDT"
        assert body["bars"] == 3
        assert body["trigger_count"] == 1
        assert body["triggers"][0]["close"] == 51_000.0
        assert calls["tenant_id"] == TENANT_A
        assert calls["to_ms"] - calls["from_ms"] == 3 * 60_000

    async def test_rejects_an_unknown_comparator(
        self, app: FastAPI, client: AsyncClient
    ) -> None:
        resp = await client.post(
            "/v1/alert-rules/preview",
            json={"symbol": "BTCUSDT", "comparator": "sideways", "threshold": 1.0},
        )

        assert resp.status_code == 422

    async def test_rejects_a_feed_comparator_without_a_window(
        self, app: FastAPI, client: AsyncClient
    ) -> None:
        resp = await client.post(
            "/v1/alert-rules/preview",
            json={
                "symbol": "BTCUSDT",
                "comparator": "large_print_above",
                "threshold": 1.0,
            },
        )

        assert resp.status_code == 422

    async def test_bounds_the_requested_bars(
        self, app: FastAPI, client: AsyncClient
    ) -> None:
        resp = await client.post(
            "/v1/alert-rules/preview",
            json={
                "symbol": "BTCUSDT",
                "comparator": "above",
                "threshold": 1.0,
                "bars": 100_000,
            },
        )

        assert resp.status_code == 422

    async def test_previews_an_expression(
        self, app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        app.state.settings = self._settings()

        async def fake_fetch(cl: Any, settings: Any, **kwargs: Any) -> list[tuple[int, float]]:
            base = kwargs["to_ms"] - 2 * 60_000
            return [(base, 100.0), (base + 60_000, 200.0)]

        monkeypatch.setattr("app.infra.backtest_worker.fetch_closes", fake_fetch)
        resp = await client.post(
            "/v1/alert-rules/preview",
            json={
                "expression": {
                    "type": "condition",
                    "symbol": "BTCUSDT",
                    "comparator": "above",
                    "threshold": 150.0,
                },
                "bars": 2,
            },
        )

        assert resp.status_code == 200, resp.text
        assert resp.json()["trigger_count"] == 1
