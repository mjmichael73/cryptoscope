"""Trigger history rolled up for the alert-insights view.

The route reads only the columns this needs (rule, symbol, fire time) and hands
them here, so the arithmetic -- counts, shares, median gaps, the hour-of-day
histogram -- stays pure and testable without a database. All times are UTC
milliseconds; the median gap for a rule fired once is unknown rather than zero.
"""

from __future__ import annotations

import itertools
import statistics
from dataclasses import dataclass

MAX_DAYS = 90
DEFAULT_DAYS = 30


@dataclass(frozen=True)
class RuleInsight:
    rule_id: str
    symbol: str
    triggers: int
    share_pct: float
    last_trigger_ms: int
    # Median seconds between fires; None with fewer than two fires.
    median_gap_seconds: float | None


@dataclass(frozen=True)
class SymbolInsight:
    symbol: str
    triggers: int


@dataclass(frozen=True)
class InsightReport:
    total: int
    rules: tuple[RuleInsight, ...]
    symbols: tuple[SymbolInsight, ...]
    # 24 counts indexed by UTC hour.
    hours: tuple[int, ...]
    busiest_rule_id: str | None


def aggregate(rows: list[tuple[str, str, int]]) -> InsightReport:
    """Roll up ``(rule_id, symbol, triggered_at_ms)`` rows.

    Rules rank by trigger count (ties by id), symbols by count (ties by name),
    and the busiest rule is the first one. Shares are percentages of the total,
    so they sum to 100 apart from floating error.
    """
    total = len(rows)
    by_rule: dict[str, list[tuple[str, int]]] = {}
    by_symbol: dict[str, int] = {}
    hours = [0] * 24
    for rule_id, symbol, triggered_at in rows:
        by_rule.setdefault(rule_id, []).append((symbol, triggered_at))
        by_symbol[symbol] = by_symbol.get(symbol, 0) + 1
        # Epoch milliseconds to UTC hour; floor division keeps pre-1970 correct.
        hours[(triggered_at // 3_600_000) % 24] += 1

    rules = tuple(
        RuleInsight(
            rule_id=rule_id,
            symbol=max(fires, key=lambda fire: fire[1])[0],
            triggers=len(fires),
            share_pct=len(fires) / total * 100.0 if total else 0.0,
            last_trigger_ms=max(fire[1] for fire in fires),
            median_gap_seconds=_median_gap([fire[1] for fire in fires]),
        )
        for rule_id, fires in sorted(
            by_rule.items(), key=lambda item: (-len(item[1]), item[0])
        )
    )
    symbols = tuple(
        SymbolInsight(symbol=symbol, triggers=count)
        for symbol, count in sorted(by_symbol.items(), key=lambda item: (-item[1], item[0]))
    )
    return InsightReport(
        total=total,
        rules=rules,
        symbols=symbols,
        hours=tuple(hours),
        busiest_rule_id=rules[0].rule_id if rules else None,
    )


def _median_gap(times: list[int]) -> float | None:
    if len(times) < 2:
        return None
    ordered = sorted(times)
    gaps = [(later - earlier) / 1000.0 for earlier, later in itertools.pairwise(ordered)]
    return statistics.median(gaps)
