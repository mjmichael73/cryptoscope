"""Alert coverage matrix: rollup math, tenant scoping, and the route."""

from __future__ import annotations

from typing import Any, Self

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.routes import router
from app.domain.alert_coverage import CoverageRule, CoverageTrigger, build

TENANT = "11111111-1111-1111-1111-111111111111"
NOW = 1_700_000_000_000


def test_build_counts_active_snoozed_paused_and_last_trigger() -> None:
    rules = [
        CoverageRule(("BTCUSDT",), "active"),
        CoverageRule(("BTCUSDT", "ETHUSDT"), "active", NOW + 60_000),
        CoverageRule(("BTCUSDT",), "paused"),
        CoverageRule(("BTCUSDT",), "active", NOW - 60_000),  # expired snooze
        CoverageRule(("BTCUSDT",), "deleted"),
    ]
    triggers = [
        CoverageTrigger("BTCUSDT", NOW - 10_000),
        CoverageTrigger("BTCUSDT", NOW - 5_000),
        CoverageTrigger("ETHUSDT", NOW - 20_000),
    ]
    rows = build(["btcusdt", "BTCUSDT", "SOLUSDT"], rules, triggers, NOW)
    assert [r.symbol for r in rows] == ["BTCUSDT", "SOLUSDT"]
    btc = rows[0]
    assert btc.active_rules == 2
    assert btc.snoozed_rules == 1
    assert btc.paused_rules == 1
    assert btc.total_rules == 4
    assert btc.covered is True
    assert btc.last_trigger_ms == NOW - 5_000
    assert btc.next_snooze_ms == NOW + 60_000
    assert rows[1].covered is False
    assert rows[1].total_rules == 0


class StubSession:
    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        pass


def _app(
    monkeypatch: pytest.MonkeyPatch,
    rules: list[CoverageRule],
    triggers: list[CoverageTrigger],
    seen: list[str],
) -> FastAPI:
    application = FastAPI()
    application.include_router(router)
    application.state.session_factory = lambda: StubSession()

    async def fake_load(session: Any, tenant_id: str) -> tuple[list[CoverageRule], list[CoverageTrigger]]:
        seen.append(tenant_id)
        return rules, triggers

    monkeypatch.setattr("app.infra.coverage_store.load_coverage_data", fake_load)
    return application


async def test_route_returns_coverage_for_requested_symbols(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    app = _app(
        monkeypatch,
        [CoverageRule(("BTCUSDT",), "active"), CoverageRule(("BTCUSDT",), "paused")],
        [CoverageTrigger("BTCUSDT", NOW - 1_000)],
        seen,
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get(
            "/v1/alert-coverage",
            params={"symbols": "btcusdt,ETHUSDT"},
            headers={"X-Tenant-Id": TENANT},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert seen == [TENANT]
    rows = {r["symbol"]: r for r in body["rows"]}
    assert rows["BTCUSDT"]["covered"] is True
    assert rows["BTCUSDT"]["paused_rules"] == 1
    assert rows["BTCUSDT"]["last_trigger_ms"] == NOW - 1_000
    assert rows["ETHUSDT"]["covered"] is False


async def test_route_requires_tenant_and_bounds_symbols(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _app(monkeypatch, [], [], [])
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/v1/alert-coverage", params={"symbols": "BTCUSDT"})).status_code == 401
        many = await client.get(
            "/v1/alert-coverage",
            params={"symbols": ",".join(f"S{i}" for i in range(51))},
            headers={"X-Tenant-Id": TENANT},
        )
        assert many.status_code == 422
