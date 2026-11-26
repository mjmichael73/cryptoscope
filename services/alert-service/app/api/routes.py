from __future__ import annotations

from typing import Annotated

from cryptoscope_shared.tenant import TenantIdentity
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import require_tenant
from app.api.schemas import AlertRuleOut, AlertTriggerOut, HealthResponse
from app.infra.db import AlertRuleModel, AlertTriggerModel

router = APIRouter()


def get_session_factory(request: Request) -> async_sessionmaker[AsyncSession]:
    return request.app.state.session_factory


SessionFactory = Annotated[
    async_sessionmaker[AsyncSession], Depends(get_session_factory)
]
Tenant = Annotated[TenantIdentity, Depends(require_tenant)]


def _rule_out(rule: AlertRuleModel) -> AlertRuleOut:
    return AlertRuleOut(
        id=rule.id,
        tenant_id=rule.tenant_id,
        symbol=rule.symbol,
        comparator=rule.comparator,
        threshold=rule.threshold,
        status=rule.status,
        created_at=rule.created_at,
        updated_at=rule.updated_at,
        interval=rule.interval,
        window_seconds=rule.window_seconds,
        cooldown_seconds=rule.cooldown_seconds,
    )


def _trigger_out(trigger: AlertTriggerModel) -> AlertTriggerOut:
    return AlertTriggerOut(
        id=trigger.id,
        tenant_id=trigger.tenant_id,
        rule_id=trigger.rule_id,
        symbol=trigger.symbol,
        comparator=trigger.comparator,
        threshold=trigger.threshold,
        current_value=trigger.current_value,
        triggered_at=trigger.triggered_at,
        acknowledged=trigger.acknowledged,
        interval=trigger.interval,
        window_seconds=trigger.window_seconds,
    )


@router.get("/healthz", response_model=HealthResponse)
async def healthz() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get("/v1/alert-rules", response_model=list[AlertRuleOut])
async def list_alert_rules(
    session_factory: SessionFactory,
    tenant: Tenant,
) -> list[AlertRuleOut]:
    async with session_factory() as session:
        query = (
            select(AlertRuleModel)
            .where(AlertRuleModel.tenant_id == tenant.id)
            .order_by(AlertRuleModel.created_at.desc())
        )
        result = await session.execute(query)
        return [_rule_out(rule) for rule in result.scalars().all()]


@router.get("/v1/alert-rules/{rule_id}", response_model=AlertRuleOut)
async def get_alert_rule(
    rule_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> AlertRuleOut:
    """Fetch one tenant-owned rule. Another tenant's rule is reported as 404."""
    async with session_factory() as session:
        result = await session.execute(
            select(AlertRuleModel).where(
                AlertRuleModel.id == rule_id,
                AlertRuleModel.tenant_id == tenant.id,
            )
        )
        rule = result.scalar_one_or_none()
        if not rule:
            raise HTTPException(status_code=404, detail="alert rule not found")
        return _rule_out(rule)


@router.get("/v1/triggers", response_model=list[AlertTriggerOut])
async def list_triggers(
    session_factory: SessionFactory,
    tenant: Tenant,
    limit: int = 50,
) -> list[AlertTriggerOut]:
    async with session_factory() as session:
        query = (
            select(AlertTriggerModel)
            .where(AlertTriggerModel.tenant_id == tenant.id)
            .order_by(AlertTriggerModel.triggered_at.desc())
            .limit(limit)
        )
        result = await session.execute(query)
        return [_trigger_out(trigger) for trigger in result.scalars().all()]


@router.post("/v1/triggers/{trigger_id}/ack", response_model=AlertTriggerOut)
async def acknowledge_trigger(
    trigger_id: str,
    session_factory: SessionFactory,
    tenant: Tenant,
) -> AlertTriggerOut:
    """Mark a tenant-owned trigger as acknowledged. Acknowledging twice is a no-op.

    Triggers owned by another tenant are reported as 404, not 403.
    """
    async with session_factory() as session:
        result = await session.execute(
            select(AlertTriggerModel).where(
                AlertTriggerModel.id == trigger_id,
                AlertTriggerModel.tenant_id == tenant.id,
            )
        )
        trigger = result.scalar_one_or_none()
        if not trigger:
            raise HTTPException(status_code=404, detail="trigger not found")
        trigger.acknowledged = True
        await session.commit()
        return _trigger_out(trigger)


@router.delete("/v1/triggers")
async def clear_triggers(
    session_factory: SessionFactory,
    tenant: Tenant,
    acknowledged_only: bool = False,
) -> dict[str, int]:
    """Delete the caller's trigger history. With ``acknowledged_only`` only
    acknowledged rows are removed; otherwise the whole tenant history is
    cleared. Rows owned by other tenants are never touched."""
    async with session_factory() as session:
        query = delete(AlertTriggerModel).where(
            AlertTriggerModel.tenant_id == tenant.id
        )
        if acknowledged_only:
            query = query.where(AlertTriggerModel.acknowledged.is_(True))
        result = await session.execute(query)
        await session.commit()
        return {"deleted": int(getattr(result, "rowcount", 0) or 0)}
