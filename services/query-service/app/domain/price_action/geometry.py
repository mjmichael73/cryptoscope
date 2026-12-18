"""Shared line geometry for the price-action detectors.

Lines are ``(slope per bar, intercept)`` pairs evaluated by bar index. Bar
index rather than raw timestamp keeps slopes readable and independent of the
chosen interval.
"""

from __future__ import annotations

from app.domain.price_action.models import Swing

Line = tuple[float, float]


def within(first: float, second: float, tolerance_pct: float) -> bool:
    """True when two prices are equal within a percentage tolerance."""
    if second == 0:
        return first == 0
    return abs(first - second) / abs(second) * 100.0 <= tolerance_pct


def value_at(line: Line, position: int) -> float:
    return line[0] * position + line[1]


def line_through(
    first: Swing, last: Swing, index: dict[int, int]
) -> Line | None:
    """The line joining two swings, or None when they share a bar."""
    x1, x2 = index.get(first.open_time_ms), index.get(last.open_time_ms)
    if x1 is None or x2 is None or x1 == x2:
        return None
    slope = (last.price - first.price) / (x2 - x1)
    return slope, first.price - slope * x1
