"""Alert rules export: tenant-scoped CSV/JSON download."""

from __future__ import annotations

import os
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.routes import router
from app.infra.db import AlertRuleModel

DSN = os.getenv("TEST_POSTGRES_DSN") or os.getenv("POSTGRES_DSN")
TENANT = "11111111-1111-1111-1111-111111111111"
OTHER = "22222222-2222-2222-2222-222222222222"
RULE1 = "00000000-0000-0000-0000-000000000011"
RULE2 = "00000000-0000-0000-0000-000000000022"
RULE_CSV = "00000000-0000-0000-0000-000000000033"


@pytest.fixture
async def app_ctx():
    if not DSN:
        pytest.skip("no PostgreSQL DSN (set TEST_POSTGRES_DSN or POSTGRES_DSN)")
    engine = create_async_engine(DSN, pool_pre_ping=True)
    async with engine.begin() as conn:
        await conn.run_sync(AlertRuleModel.__table__.create, checkfirst=True)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        await session.execute(delete(AlertRuleModel).where(AlertRuleModel.tenant_id.in_([TENANT, OTHER])))
        await session.commit()
    app = FastAPI()
    app.include_router(router)
    app.state.session_factory = factory
    try:
        yield app, factory
    finally:
        async with factory() as session:
            await session.execute(delete(AlertRuleModel).where(AlertRuleModel.tenant_id.in_([TENANT, OTHER])))
            await session.commit()
        await engine.dispose()


def _rule(rule_id: str, tenant: str, symbol: str = "BTCUSDT") -> AlertRuleModel:
    now = datetime.now(UTC)
    return AlertRuleModel(
        id=rule_id,
        tenant_id=tenant,
        symbol=symbol,
        symbol_b=None,
        comparator="above",
        threshold=50000.0,
        status="active",
        created_at=now,
        updated_at=now,
        interval="1m",
        window_seconds=None,
        cooldown_seconds=300,
        expression=None,
        schema_version=1,
        paper_action=None,
        paper_portfolio_id=None,
        snoozed_until=None,
    )


@pytest.fixture
def headers() -> dict[str, str]:
    return {"X-Tenant-Id": TENANT}


async def test_export_alert_rules_json(app_ctx, headers) -> None:
    app, factory = app_ctx
    async with factory() as session:
        session.add(_rule(RULE1, TENANT, "BTCUSDT"))
        session.add(_rule(RULE2, OTHER, "ETHUSDT"))
        await session.commit()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/v1/alert-rules/export", params={"format": "json"}, headers=headers)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
    body = resp.json()
    ids = [r["id"] for r in body]
    assert RULE1 in ids
    assert RULE2 not in ids
    row = next(r for r in body if r["id"] == RULE1)
    assert row["symbol"] == "BTCUSDT"
    assert row["status"] == "active"


async def test_export_alert_rules_csv(app_ctx, headers) -> None:
    app, factory = app_ctx
    async with factory() as session:
        session.add(_rule(RULE_CSV, TENANT, "BTCUSDT"))
        await session.commit()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/v1/alert-rules/export", params={"format": "csv"}, headers=headers)
    assert resp.status_code == 200
    assert "text/csv" in resp.headers["content-type"]
    assert "attachment; filename=alert-rules.csv" in resp.headers.get("content-disposition", "")
    lines = resp.text.strip().splitlines()
    assert "id" in lines[0]
    assert "symbol" in lines[0]
    assert any(RULE_CSV in line and "BTCUSDT" in line for line in lines[1:])


async def test_export_alert_rules_rejects_bad_format(app_ctx, headers) -> None:
    app, _ = app_ctx
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/v1/alert-rules/export", params={"format": "xml"}, headers=headers)
    assert resp.status_code == 400


async def test_export_alert_rules_requires_tenant(app_ctx) -> None:
    app, _ = app_ctx
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/v1/alert-rules/export", params={"format": "json"})
    assert resp.status_code == 401
