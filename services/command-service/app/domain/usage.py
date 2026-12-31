"""Aggregation for the per-tenant copilot usage ledger.

The ledger stores one row per tenant per UTC day (tokens + estimated cost).
This module turns a bounded range of those rows into a continuous daily series
with totals and today's budget position. It is pure so the math is testable
without a database.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

MIN_DAYS = 1
MAX_DAYS = 90
DEFAULT_DAYS = 30


@dataclass(frozen=True)
class UsageDay:
    day: date
    tokens: int
    cost_usd: float


@dataclass(frozen=True)
class UsageReport:
    days: int
    start_day: date
    end_day: date
    daily: tuple[UsageDay, ...]
    total_tokens: int
    total_cost_usd: float
    active_days: int
    today_tokens: int
    today_cost_usd: float
    token_limit: int
    cost_limit_usd: float
    tokens_remaining: int | None
    cost_remaining_usd: float | None


def window_start(days: int, today: date) -> date:
    """First day of an inclusive ``days``-long window ending on ``today``."""
    return today - timedelta(days=days - 1)


def build(
    rows: list[object] | tuple[object, ...],
    *,
    days: int,
    today: date,
    token_limit: int = 0,
    cost_limit_usd: float = 0.0,
) -> UsageReport:
    """Zero-fill the window and sum tokens/cost.

    ``rows`` are objects with ``day``/``tokens``/``cost_usd`` attributes (the
    ORM model or test doubles). Rows outside the window are ignored.
    """
    start = window_start(days, today)
    by_day: dict[date, object] = {}
    for row in rows:
        row_day = getattr(row, "day")
        if start <= row_day <= today:
            by_day[row_day] = row

    daily: list[UsageDay] = []
    total_tokens = 0
    total_cost = 0.0
    active_days = 0
    for offset in range(days):
        day = start + timedelta(days=offset)
        row = by_day.get(day)
        tokens = int(getattr(row, "tokens", 0) or 0) if row is not None else 0
        cost = round(float(getattr(row, "cost_usd", 0.0) or 0.0), 6) if row is not None else 0.0
        if tokens > 0 or cost > 0:
            active_days += 1
        total_tokens += tokens
        total_cost += cost
        daily.append(UsageDay(day=day, tokens=tokens, cost_usd=cost))

    today_row = by_day.get(today)
    today_tokens = int(getattr(today_row, "tokens", 0) or 0) if today_row is not None else 0
    today_cost = (
        round(float(getattr(today_row, "cost_usd", 0.0) or 0.0), 6)
        if today_row is not None
        else 0.0
    )

    tokens_remaining = (
        max(0, int(token_limit) - today_tokens) if token_limit and token_limit > 0 else None
    )
    cost_remaining = (
        round(max(0.0, float(cost_limit_usd) - today_cost), 6)
        if cost_limit_usd and cost_limit_usd > 0
        else None
    )

    return UsageReport(
        days=days,
        start_day=start,
        end_day=today,
        daily=tuple(daily),
        total_tokens=total_tokens,
        total_cost_usd=round(total_cost, 6),
        active_days=active_days,
        today_tokens=today_tokens,
        today_cost_usd=today_cost,
        token_limit=int(token_limit or 0),
        cost_limit_usd=float(cost_limit_usd or 0.0),
        tokens_remaining=tokens_remaining,
        cost_remaining_usd=cost_remaining,
    )
