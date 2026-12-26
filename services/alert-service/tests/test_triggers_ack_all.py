"""Bulk trigger acknowledgement."""

from __future__ import annotations

import os
from datetime import UTC, datetime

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
RULE_A = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
RULE_B = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
T1 = "00000000-0000-0000-0000-000000000001"
T2 = "00000000-0000-0000-0000-000000000002"
T3 = "00000000-0000-0000-0000-000000000003"
T4 = "00000000-0000-0000-0000-000000000004"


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


def _rule() -> AlertRuleModel:
    now = datetime.now(UTC)
    return AlertRuleModel(id=RULE_A, tenant_id=TENANT, symbol="BTCUSDT", symbol_b=None,
        comparator="above", threshold=1.0, status="active", created_at=now, updated_at=now,
        interval="1m", window_seconds=None, cooldown_seconds=300, expression=None,
        schema_version=1, paper_action=None, paper_portfolio_id=None, snoozed_until=None)


def _trigger(tid: str, tenant: str, symbol: str, ack: bool, rule_id: str = RULE_A) -> AlertTriggerModel:
    return AlertTriggerModel(id=tid, tenant_id=tenant, rule_id=rule_id, symbol=symbol, symbol_b=None,
        comparator="above", threshold=1.0, current_value=2.0, interval="1m", window_seconds=None,
        expression=None, matched_symbol=None, triggered_at=datetime.now(UTC), acknowledged=ack)


async def test_ack_all_triggers_scoped_and_filtered(app_ctx) -> None:
    app, factory = app_ctx
    async with factory() as session:
        session.add(_rule())
        # other tenant rule/trigger
        now = datetime.now(UTC)
        session.add(AlertRuleModel(id=RULE_B, tenant_id=OTHER, symbol="ETHUSDT", symbol_b=None,
            comparator="above", threshold=1.0, status="active", created_at=now, updated_at=now,
            interval="1m", window_seconds=None, cooldown_seconds=300, expression=None,
            schema_version=1, paper_action=None, paper_portfolio_id=None, snoozed_until=None))
        session.add(_trigger(T1, TENANT, "BTCUSDT", False))
        session.add(_trigger(T2, TENANT, "ETHUSDT", False))
        session.add(_trigger(T3, TENANT, "BTCUSDT", True))  # already acked
        session.add(_trigger(T4, OTHER, "BTCUSDT", False, rule_id=RULE_B))
        await session.commit()

    headers = {"X-Tenant-Id": TENANT}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post("/v1/triggers/ack-all", params={"symbol": "BTCUSDT"}, headers=headers)
        assert resp.status_code == 200
        assert resp.json()["acknowledged"] == 1

        # remaining unacked for tenant: ETHUSDT one
        resp2 = await client.get("/v1/triggers", headers=headers)
        rows = resp2.json()
        by_id = {r["id"]: r for r in rows}
        assert by_id[T1]["acknowledged"] is True
        assert by_id[T2]["acknowledged"] is False
        assert by_id[T3]["acknowledged"] is True

    # other tenant trigger untouched
    async with factory() as session:
        other = await session.get(AlertTriggerModel, T4)
        assert other is not None
        assert other.acknowledged is False
