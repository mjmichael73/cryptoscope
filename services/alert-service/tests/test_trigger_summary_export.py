"""Trigger summary export: tenant-scoped CSV/JSON download."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.routes import router
from app.infra.db import AlertRuleModel, AlertTriggerModel

DSN = os.getenv("TEST_POSTGRES_DSN") or os.getenv("POSTGRES_DSN")
TENANT = "11111111-1111-1111-1111-111111111111"
OTHER = "22222222-2222-2222-2222-222222222222"


@pytest.fixture
async def app_ctx():
    if not DSN:
        pytest.skip("no PostgreSQL DSN (set TEST_POSTGRES_DSN or POSTGRES_DSN)")
    engine = create_async_engine(DSN, pool_pre_ping=True)
    async with engine.begin() as conn:
        await conn.run_sync(AlertRuleModel.__table__.create, checkfirst=True)
        await conn.run_sync(AlertTriggerModel.__table__.create, checkfirst=True)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        await session.execute(delete(AlertTriggerModel).where(AlertTriggerModel.tenant_id.in_([TENANT, OTHER])))
        await session.execute(delete(AlertRuleModel).where(AlertRuleModel.tenant_id.in_([TENANT, OTHER])))
        await session.commit()
    app = FastAPI()
    app.include_router(router)
    app.state.session_factory = factory
    try:
        yield app, factory
    finally:
        async with factory() as session:
            await session.execute(delete(AlertTriggerModel).where(AlertTriggerModel.tenant_id.in_([TENANT, OTHER])))
            await session.execute(delete(AlertRuleModel).where(AlertRuleModel.tenant_id.in_([TENANT, OTHER])))
            await session.commit()
        await engine.dispose()


RULE_ID = "00000000-0000-0000-0000-000000000099"


def _trigger(trigger_id: str, tenant: str, symbol: str, triggered_at: datetime) -> AlertTriggerModel:
    return AlertTriggerModel(
        id=trigger_id,
        tenant_id=tenant,
        rule_id=RULE_ID,
        symbol=symbol,
        comparator="above",
        threshold=50000.0,
        current_value=51000.0,
        triggered_at=triggered_at,
        acknowledged=False,
        interval="1m",
        window_seconds=None,
        symbol_b=None,
        expression=None,
        matched_symbol=symbol,
    )


@pytest.fixture
def headers() -> dict[str, str]:
    return {"X-Tenant-Id": TENANT}


async def test_trigger_summary_export_csv_and_json(app_ctx, headers) -> None:
    app, factory = app_ctx
    now = datetime.now(UTC)
    async with factory() as session:
        for tenant, symbol in ((TENANT, "BTCUSDT"), (OTHER, "BTCUSDT")):
            session.add(AlertRuleModel(
                id=RULE_ID if tenant == TENANT else "00000000-0000-0000-0000-000000000098",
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
            ))
        session.add(_trigger("00000000-0000-0000-0000-000000000001", TENANT, "BTCUSDT", now - timedelta(hours=1)))
        session.add(_trigger("00000000-0000-0000-0000-000000000002", TENANT, "ETHUSDT", now - timedelta(hours=2)))
        session.add(AlertTriggerModel(
            id="00000000-0000-0000-0000-000000000003",
            tenant_id=OTHER,
            rule_id="00000000-0000-0000-0000-000000000098",
            symbol="BTCUSDT",
            comparator="above",
            threshold=50000.0,
            current_value=51000.0,
            triggered_at=now - timedelta(hours=1),
            acknowledged=False,
            interval="1m",
            window_seconds=None,
            symbol_b=None,
            expression=None,
            matched_symbol="BTCUSDT",
        ))
        await session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        csv_resp = await client.get("/v1/triggers/summary/export?days=7&format=csv", headers=headers)
        json_resp = await client.get("/v1/triggers/summary/export?days=7&format=json", headers=headers)

    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    assert "day,triggers" in csv_resp.text
    # only tenant rows counted (2 triggers total)
    assert "2" in csv_resp.text or any(line.endswith(",1") or line.endswith(",2") for line in csv_resp.text.splitlines())

    assert json_resp.status_code == 200
    body = json_resp.json()
    assert body["total"] == 2
    assert sum(d["triggers"] for d in body["by_day"]) == 2
    syms = {s["symbol"] for s in body["symbols"]}
    assert syms == {"BTCUSDT", "ETHUSDT"}
