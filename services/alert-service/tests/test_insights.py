"""Tests for trigger-history insights and the alert-insights route."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, Self

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.sql import operators
from sqlalchemy.sql.elements import BinaryExpression, BindParameter, BooleanClauseList

from app.api.routes import router
from app.domain import insights

TENANT_A = "11111111-1111-1111-1111-111111111111"
TENANT_B = "22222222-2222-2222-2222-222222222222"


def _ms(hour: int, minute: int = 0) -> int:
    return int(datetime(2026, 1, 5, hour, minute, tzinfo=UTC).timestamp() * 1000)


# ---------------------------------------------------------------------------
# Pure aggregation
# ---------------------------------------------------------------------------


def test_empty_history_has_no_rules_or_busiest() -> None:
    report = insights.aggregate([])

    assert report.total == 0
    assert report.rules == ()
    assert report.symbols == ()
    assert report.hours == (0,) * 24
    assert report.busiest_rule_id is None


def test_rules_rank_by_count_with_shares() -> None:
    rows = [
        ("rule-a", "BTCUSDT", _ms(1)),
        ("rule-a", "BTCUSDT", _ms(2)),
        ("rule-a", "BTCUSDT", _ms(3)),
        ("rule-b", "ETHUSDT", _ms(4)),
    ]

    report = insights.aggregate(rows)

    assert report.total == 4
    assert report.busiest_rule_id == "rule-a"
    first, second = report.rules
    assert first.rule_id == "rule-a"
    assert first.triggers == 3
    assert first.share_pct == pytest.approx(75.0)
    assert first.last_trigger_ms == _ms(3)
    assert second.share_pct == pytest.approx(25.0)


def test_median_gap_uses_seconds_and_handles_even_counts() -> None:
    odd = insights.aggregate(
        [
            ("rule-a", "BTCUSDT", 0),
            ("rule-a", "BTCUSDT", 10_000),
            ("rule-a", "BTCUSDT", 30_000),
        ]
    )
    even = insights.aggregate(
        [
            ("rule-a", "BTCUSDT", 0),
            ("rule-a", "BTCUSDT", 10_000),
            ("rule-a", "BTCUSDT", 30_000),
            ("rule-a", "BTCUSDT", 60_000),
        ]
    )

    assert odd.rules[0].median_gap_seconds == pytest.approx(15.0)
    assert even.rules[0].median_gap_seconds == pytest.approx(20.0)


def test_a_single_fire_has_no_median_gap() -> None:
    report = insights.aggregate([("rule-a", "BTCUSDT", _ms(1))])

    assert report.rules[0].median_gap_seconds is None


def test_hours_are_a_utc_histogram() -> None:
    report = insights.aggregate(
        [
            ("rule-a", "BTCUSDT", _ms(5, 30)),
            ("rule-b", "ETHUSDT", _ms(5, 45)),
            ("rule-a", "BTCUSDT", _ms(23, 1)),
        ]
    )

    assert report.hours[5] == 2
    assert report.hours[23] == 1
    assert sum(report.hours) == report.total


def test_symbol_totals_rank_by_count() -> None:
    report = insights.aggregate(
        [
            ("rule-a", "ETHUSDT", _ms(1)),
            ("rule-a", "BTCUSDT", _ms(2)),
            ("rule-b", "BTCUSDT", _ms(3)),
        ]
    )

    assert [(row.symbol, row.triggers) for row in report.symbols] == [
        ("BTCUSDT", 2),
        ("ETHUSDT", 1),
    ]


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------


def _trigger(
    rule_id: str, symbol: str, at_ms: int, tenant_id: str = TENANT_A
) -> SimpleNamespace:
    return SimpleNamespace(
        rule_id=rule_id,
        symbol=symbol,
        tenant_id=tenant_id,
        triggered_at=datetime.fromtimestamp(at_ms / 1000, tz=UTC),
    )


class _Result:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> Self:
        return self

    def all(self) -> list[Any]:
        return self._rows


def _matches(row: Any, clause: Any) -> bool:
    """Evaluate the route's WHERE clause (tenant equality and a time bound)."""
    if isinstance(clause, BooleanClauseList):
        return all(_matches(row, part) for part in clause.clauses)
    if isinstance(clause, BinaryExpression):
        name = getattr(clause.left, "name", None)
        value = clause.right.value if isinstance(clause.right, BindParameter) else None
        actual = getattr(row, name, None)
        if clause.operator is operators.eq:
            return actual == value
        if clause.operator is operators.ge:
            return actual >= value
        raise AssertionError(f"unsupported operator: {clause.operator}")
    return True


class _Session:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    async def execute(self, query: Any) -> _Result:
        return _Result([row for row in self._rows if _matches(row, query.whereclause)])

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        pass


def _app(rows: list[Any]) -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    app.state.session_factory = lambda: _Session(rows)
    return app


async def _get(params: dict[str, Any], rows: list[Any], tenant: str = TENANT_A) -> Any:
    async with AsyncClient(
        transport=ASGITransport(app=_app(rows)),
        base_url="http://test",
        headers={"X-Tenant-Id": tenant},
    ) as client:
        return await client.get("/v1/alert-insights", params=params)


async def test_route_aggregates_only_the_callers_window() -> None:
    now_ms = int(datetime.now(UTC).timestamp() * 1000)
    rows = [
        _trigger("rule-a", "BTCUSDT", now_ms - 3_600_000),
        _trigger("rule-a", "BTCUSDT", now_ms - 20 * 86_400_000),
        _trigger("rule-b", "ETHUSDT", now_ms - 3_600_000, tenant_id=TENANT_B),
    ]

    response = await _get({"days": 7}, rows)

    assert response.status_code == 200
    body = response.json()
    assert body["days"] == 7
    assert body["total"] == 1
    assert body["busiest_rule_id"] == "rule-a"
    assert body["rules"][0]["triggers"] == 1
    assert body["symbols"] == [{"symbol": "BTCUSDT", "triggers": 1}]
    assert len(body["hours"]) == 24
    assert body["from_ms"] < body["to_ms"]


async def test_route_reports_the_full_rollup() -> None:
    now_ms = int(datetime.now(UTC).timestamp() * 1000)
    rows = [
        _trigger("rule-a", "BTCUSDT", now_ms - 3 * 3_600_000),
        _trigger("rule-a", "BTCUSDT", now_ms - 2 * 3_600_000),
        _trigger("rule-b", "ETHUSDT", now_ms - 3_600_000),
    ]

    response = await _get({"days": 30}, rows)

    body = response.json()
    assert body["total"] == 3
    assert [rule["rule_id"] for rule in body["rules"]] == ["rule-a", "rule-b"]
    assert body["rules"][0]["share_pct"] == pytest.approx(200 / 3)
    assert body["rules"][0]["median_gap_seconds"] == pytest.approx(3600.0)
    assert sum(body["hours"]) == 3


@pytest.mark.parametrize("days", [0, 91])
async def test_route_rejects_an_out_of_range_window(days: int) -> None:
    response = await _get({"days": days}, [])

    assert response.status_code == 422


async def test_route_requires_a_tenant() -> None:
    async with AsyncClient(
        transport=ASGITransport(app=_app([])), base_url="http://test"
    ) as client:
        response = await client.get("/v1/alert-insights")

    assert response.status_code == 401


async def test_trigger_summary_route_rolls_up_days_and_symbols() -> None:
    now = datetime.now(UTC)
    now_ms = int(now.timestamp() * 1000)
    rows = [
        _trigger("rule-a", "BTCUSDT", now_ms - 3600_000),
        _trigger("rule-a", "BTCUSDT", now_ms - 3600_000),
        _trigger("rule-b", "ETHUSDT", now_ms - 2 * 86_400_000),
        _trigger("rule-x", "BTCUSDT", now_ms - 3600_000, tenant_id=TENANT_B),
    ]
    async with AsyncClient(
        transport=ASGITransport(app=_app(rows)),
        base_url="http://test",
        headers={"X-Tenant-Id": TENANT_A},
    ) as client:
        response = await client.get("/v1/triggers/summary", params={"days": 7})

    assert response.status_code == 200
    body = response.json()
    assert body["days"] == 7
    assert body["total"] == 3
    assert len(body["by_day"]) >= 7
    totals = sum(d["triggers"] for d in body["by_day"])
    assert totals == 3
    assert body["symbols"][0]["symbol"] == "BTCUSDT"
    assert body["symbols"][0]["triggers"] == 2


async def test_trigger_summary_route_filters_symbol() -> None:
    now_ms = int(datetime.now(UTC).timestamp() * 1000)
    rows = [
        _trigger("rule-a", "BTCUSDT", now_ms - 3600_000),
        _trigger("rule-b", "ETHUSDT", now_ms - 3600_000),
    ]
    async with AsyncClient(
        transport=ASGITransport(app=_app(rows)),
        base_url="http://test",
        headers={"X-Tenant-Id": TENANT_A},
    ) as client:
        response = await client.get("/v1/triggers/summary", params={"days": 7, "symbol": "ethusdt"})

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["symbols"] == [{"symbol": "ETHUSDT", "triggers": 1}]


async def test_trigger_stats_route_groups_by_rule() -> None:
    now = datetime.now(UTC)
    now_ms = int(now.timestamp() * 1000)
    rows = [
        _trigger("rule-a", "BTCUSDT", now_ms - 3600_000),
        _trigger("rule-a", "ETHUSDT", now_ms - 1800_000),
        _trigger("rule-b", "BTCUSDT", now_ms - 2 * 3600_000),
        _trigger("rule-x", "BTCUSDT", now_ms - 3600_000, tenant_id=TENANT_B),
    ]
    async with AsyncClient(
        transport=ASGITransport(app=_app(rows)),
        base_url="http://test",
        headers={"X-Tenant-Id": TENANT_A},
    ) as client:
        response = await client.get("/v1/triggers/stats", params={"days": 7})

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    assert body["rules"][0]["rule_id"] == "rule-a"
    assert body["rules"][0]["triggers"] == 2
    assert sorted(body["rules"][0]["symbols"]) == ["BTCUSDT", "ETHUSDT"]
    assert body["rules"][1]["rule_id"] == "rule-b"


async def test_trigger_summary_route_rolls_up_days_and_symbols() -> None:
    now = datetime.now(UTC)
    now_ms = int(now.timestamp() * 1000)
    rows = [
        _trigger("rule-a", "BTCUSDT", now_ms - 3600_000),
        _trigger("rule-a", "BTCUSDT", now_ms - 3600_000),
        _trigger("rule-b", "ETHUSDT", now_ms - 2 * 86_400_000),
        _trigger("rule-x", "BTCUSDT", now_ms - 3600_000, tenant_id=TENANT_B),
    ]
    async with AsyncClient(
        transport=ASGITransport(app=_app(rows)),
        base_url="http://test",
        headers={"X-Tenant-Id": TENANT_A},
    ) as client:
        response = await client.get("/v1/triggers/summary", params={"days": 7})

    assert response.status_code == 200
    body = response.json()
    assert body["days"] == 7
    assert body["total"] == 3
    assert len(body["by_day"]) >= 7
    totals = sum(d["triggers"] for d in body["by_day"])
    assert totals == 3
    assert body["symbols"][0]["symbol"] == "BTCUSDT"
    assert body["symbols"][0]["triggers"] == 2


async def test_trigger_summary_route_filters_symbol() -> None:
    now_ms = int(datetime.now(UTC).timestamp() * 1000)
    rows = [
        _trigger("rule-a", "BTCUSDT", now_ms - 3600_000),
        _trigger("rule-b", "ETHUSDT", now_ms - 3600_000),
    ]
    async with AsyncClient(
        transport=ASGITransport(app=_app(rows)),
        base_url="http://test",
        headers={"X-Tenant-Id": TENANT_A},
    ) as client:
        response = await client.get("/v1/triggers/summary", params={"days": 7, "symbol": "ethusdt"})

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["symbols"] == [{"symbol": "ETHUSDT", "triggers": 1}]
