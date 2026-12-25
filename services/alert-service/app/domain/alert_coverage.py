"""Alert coverage matrix across a symbol set.

Answers "which of my symbols actually have an active alert rule, which are
snoozed or paused, and when did one last fire?" Composite and spread rules are
attributed to every symbol they reference, so the matrix reflects real rule
coverage rather than only the primary symbol column.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

MAX_SYMBOLS = 50


@dataclass(frozen=True)
class CoverageRule:
    symbols: tuple[str, ...]
    status: str
    snoozed_until_ms: int | None = None


@dataclass(frozen=True)
class CoverageTrigger:
    symbol: str
    triggered_at_ms: int


@dataclass(frozen=True)
class CoverageRow:
    symbol: str
    active_rules: int
    snoozed_rules: int
    paused_rules: int
    total_rules: int
    covered: bool
    last_trigger_ms: int | None
    next_snooze_ms: int | None


def build(
    symbols: list[str],
    rules: list[CoverageRule],
    triggers: list[CoverageTrigger],
    now_ms: int,
) -> list[CoverageRow]:
    """Roll rules and triggers up per requested symbol."""
    wanted = list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))[:MAX_SYMBOLS]
    buckets: dict[str, dict[str, Any]] = {
        symbol: {
            "active": 0,
            "snoozed": 0,
            "paused": 0,
            "last_trigger_ms": None,
            "snoozes": [],
        }
        for symbol in wanted
    }
    for rule in rules:
        if rule.status == "deleted":
            continue
        for symbol in set(rule.symbols):
            bucket = buckets.get(symbol.strip().upper())
            if bucket is None:
                continue
            if rule.status == "paused":
                bucket["paused"] += 1
            elif rule.status == "active":
                if rule.snoozed_until_ms is not None and rule.snoozed_until_ms > now_ms:
                    bucket["snoozed"] += 1
                    bucket["snoozes"].append(rule.snoozed_until_ms)
                else:
                    bucket["active"] += 1
    for trigger in triggers:
        bucket = buckets.get(trigger.symbol.strip().upper())
        if bucket is None:
            continue
        previous = bucket["last_trigger_ms"]
        if previous is None or trigger.triggered_at_ms > previous:
            bucket["last_trigger_ms"] = trigger.triggered_at_ms
    return [
        CoverageRow(
            symbol=symbol,
            active_rules=bucket["active"],
            snoozed_rules=bucket["snoozed"],
            paused_rules=bucket["paused"],
            total_rules=bucket["active"] + bucket["snoozed"] + bucket["paused"],
            covered=bucket["active"] > 0,
            last_trigger_ms=bucket["last_trigger_ms"],
            next_snooze_ms=min(bucket["snoozes"]) if bucket["snoozes"] else None,
        )
        for symbol, bucket in buckets.items()
    ]
