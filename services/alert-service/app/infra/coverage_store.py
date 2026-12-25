"""Tenant-scoped data reads backing the alert coverage matrix."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.alert_coverage import CoverageRule, CoverageTrigger
from app.infra.db import AlertRuleModel, AlertTriggerModel


def _ms(value: datetime | None) -> int | None:
    return None if value is None else int(value.timestamp() * 1000)


async def load_coverage_data(
    session: AsyncSession, tenant_id: str
) -> tuple[list[CoverageRule], list[CoverageTrigger]]:
    """Fetch the tenant's non-deleted rules and latest trigger per symbol."""
    rule_rows = (
        await session.execute(
            select(AlertRuleModel).where(
                AlertRuleModel.tenant_id == tenant_id,
                AlertRuleModel.status != "deleted",
            )
        )
    ).scalars().all()
    rules: list[CoverageRule] = []
    for rule in rule_rows:
        from cryptoscope_shared.expressions import ExpressionError, expression_symbols

        if rule.expression is not None:
            try:
                symbols = tuple(s.upper() for s in expression_symbols(rule.expression))
            except ExpressionError:
                symbols = (rule.symbol.upper(),)
        else:
            symbols = (rule.symbol.upper(),)
            if rule.symbol_b:
                symbols += (rule.symbol_b.upper(),)
        rules.append(
            CoverageRule(
                symbols=symbols,
                status=rule.status,
                snoozed_until_ms=_ms(rule.snoozed_until),
            )
        )
    trigger_rows = (
        await session.execute(
            select(AlertTriggerModel.symbol, func.max(AlertTriggerModel.triggered_at))
            .where(AlertTriggerModel.tenant_id == tenant_id)
            .group_by(AlertTriggerModel.symbol)
        )
    ).all()
    triggers = [
        CoverageTrigger(symbol=str(symbol), triggered_at_ms=_ms(ts) or 0)
        for symbol, ts in trigger_rows
    ]
    return rules, triggers
