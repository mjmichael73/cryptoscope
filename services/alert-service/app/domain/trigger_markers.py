"""Pure shaping of persisted alert triggers into chart markers."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite

MAX_MARKERS = 200


@dataclass(frozen=True)
class TriggerMarkerInput:
    rule_id: str
    symbol: str
    comparator: str
    threshold: float
    current_value: float
    triggered_at_ms: int
    interval: str


@dataclass(frozen=True)
class TriggerMarker:
    id: str
    rule_id: str
    symbol: str
    comparator: str
    threshold: float
    current_value: float
    price: float
    triggered_at_ms: int
    interval: str


def build_trigger_markers(
    rows: Sequence[TriggerMarkerInput],
    *,
    symbol: str,
    from_ms: int,
    to_ms: int,
    limit: int,
) -> list[TriggerMarker]:
    """Return the newest ``limit`` markers for one symbol, oldest first.

    A marker's price is the value that triggered the rule, so price
    comparators land on the candle where the trigger occurred. Non-price
    comparators keep their observed value for tooltip inspection.
    """
    normalized = symbol.strip().upper()
    if not normalized or len(normalized) > 32:
        raise ValueError("symbol must be 1-32 characters")
    if from_ms < 0 or to_ms < from_ms:
        raise ValueError("from_ms must not be negative or after to_ms")
    if not 1 <= limit <= MAX_MARKERS:
        raise ValueError(f"limit must be between 1 and {MAX_MARKERS}")

    selected = [
        row
        for row in rows
        if row.symbol.upper() == normalized
        and from_ms <= row.triggered_at_ms <= to_ms
        and isfinite(row.current_value)
    ]
    selected.sort(key=lambda row: (row.triggered_at_ms, row.rule_id))
    selected = selected[-limit:]
    return [
        TriggerMarker(
            id=f"{row.rule_id}:{row.triggered_at_ms}:{index}",
            rule_id=row.rule_id,
            symbol=normalized,
            comparator=row.comparator,
            threshold=row.threshold,
            current_value=row.current_value,
            price=row.current_value,
            triggered_at_ms=row.triggered_at_ms,
            interval=row.interval,
        )
        for index, row in enumerate(selected)
    ]
