from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any

from cryptoscope_shared.comparators import Comparator  # re-exported for service imports
from cryptoscope_shared.events import DomainEvent  # noqa: F401 — re-exported for test imports


class AlertRuleStatus(str, Enum):
    ACTIVE = "active"
    PAUSED = "paused"
    TRIGGERED = "triggered"
    DELETED = "deleted"


@dataclass
class AlertRule:
    id: str
    tenant_id: str
    symbol: str
    comparator: Comparator
    threshold: float
    status: AlertRuleStatus
    created_at: datetime
    updated_at: datetime
    interval: str = "1m"
    window_seconds: int | None = None
    cooldown_seconds: int = 300
    # Second leg of a cross-venue spread rule; ``None`` for single-series rules.
    symbol_b: str | None = None
    # Composite AND/OR/NOT tree; ``None`` for a flat single-node rule.
    expression: dict[str, Any] | None = None
    # Optional paper action on trigger: "buy" or "sell" on the portfolio.
    paper_action: str | None = None
    paper_portfolio_id: str | None = None
    # When set, the rule is snoozed until this time and must not fire.
    snoozed_until: datetime | None = None


@dataclass
class AlertTrigger:
    id: str
    tenant_id: str
    rule_id: str
    symbol: str
    comparator: Comparator
    threshold: float
    current_value: float
    triggered_at: datetime
    acknowledged: bool
    interval: str = "1m"
    window_seconds: int | None = None
    symbol_b: str | None = None
    # Set on triggers produced by a composite rule: the tree snapshot and the
    # condition whose comparison decided the trigger.
    expression: dict[str, Any] | None = None
    matched_symbol: str | None = None


@dataclass
class CandleUpdate:
    symbol: str
    interval: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    timestamp: int
    # Taker-buy part of volume, so order-flow rules can derive delta.
    buy_volume: float = 0.0
