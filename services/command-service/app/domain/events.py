"""Domain events emitted by the write side.

Events use the shared schema from cryptoscope_shared so all Python services
agree on the wire format. Consumer services import the event type constants
from the shared lib rather than hardcoding strings.
"""

from __future__ import annotations

from cryptoscope_shared.events import (
    ALERT_RULE_CREATED,
    ALERT_RULE_DELETED,
    PORTFOLIO_POSITION_CLOSED,
    PORTFOLIO_POSITION_OPENED,
    WATCHLIST_CREATED,
    WATCHLIST_DELETED,
    WATCHLIST_UPDATED,
    DomainEvent,
)


def watchlist_created(tenant_id: str, watchlist_id: str, name: str, symbols: list[str]) -> DomainEvent:
    return DomainEvent(
        event_type=WATCHLIST_CREATED,
        aggregate_id=watchlist_id,
        tenant_id=tenant_id,
        data={"id": watchlist_id, "name": name, "symbols": symbols},
    )


def alert_rule_created(
    tenant_id: str,
    rule_id: str,
    symbol: str,
    comparator: str,
    threshold: float,
    interval: str = "1m",
    window_seconds: int | None = None,
    cooldown_seconds: int = 300,
    symbol_b: str | None = None,
    expression: dict[str, object] | None = None,
) -> DomainEvent:
    return DomainEvent(
        event_type=ALERT_RULE_CREATED,
        aggregate_id=rule_id,
        tenant_id=tenant_id,
        data={
            "id": rule_id,
            "symbol": symbol,
            "comparator": comparator,
            "threshold": threshold,
            "interval": interval,
            "window_seconds": window_seconds,
            "cooldown_seconds": cooldown_seconds,
            "symbol_b": symbol_b,
            "expression": expression,
        },
    )


def watchlist_updated(
    tenant_id: str, watchlist_id: str, name: str, symbols: list[str]
) -> DomainEvent:
    return DomainEvent(
        event_type=WATCHLIST_UPDATED,
        aggregate_id=watchlist_id,
        tenant_id=tenant_id,
        data={"id": watchlist_id, "name": name, "symbols": symbols},
    )


def watchlist_deleted(tenant_id: str, watchlist_id: str) -> DomainEvent:
    return DomainEvent(
        event_type=WATCHLIST_DELETED,
        aggregate_id=watchlist_id,
        tenant_id=tenant_id,
        data={"id": watchlist_id},
    )


def alert_rule_deleted(tenant_id: str, rule_id: str, symbol: str) -> DomainEvent:
    return DomainEvent(
        event_type=ALERT_RULE_DELETED,
        aggregate_id=rule_id,
        tenant_id=tenant_id,
        data={"id": rule_id, "symbol": symbol},
    )


def portfolio_position_opened(
    tenant_id: str,
    portfolio_id: str,
    position_id: str,
    symbol: str,
    side: str,
    quantity: float,
    price: float,
) -> DomainEvent:
    return DomainEvent(
        event_type=PORTFOLIO_POSITION_OPENED,
        aggregate_id=position_id,
        tenant_id=tenant_id,
        data={
            "portfolio_id": portfolio_id,
            "id": position_id,
            "symbol": symbol,
            "side": side,
            "quantity": quantity,
            "price": price,
        },
    )


def portfolio_position_closed(
    tenant_id: str,
    portfolio_id: str,
    position_id: str,
    symbol: str,
    side: str,
    quantity: float,
    price: float,
    realized_pnl: float,
) -> DomainEvent:
    return DomainEvent(
        event_type=PORTFOLIO_POSITION_CLOSED,
        aggregate_id=position_id,
        tenant_id=tenant_id,
        data={
            "portfolio_id": portfolio_id,
            "id": position_id,
            "symbol": symbol,
            "side": side,
            "quantity": quantity,
            "price": price,
            "realized_pnl": realized_pnl,
        },
    )
