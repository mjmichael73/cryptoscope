"""Pure evaluation for liquidation-based alert rules.

Forced orders arrive one at a time from the liquidation feed. A rule watches a
rolling time window and compares the net notional inside it, with the two
sides kept apart so a long flush and a short squeeze cannot cancel into a
quiet-looking zero by accident: the compared value is short minus long, the
same sign convention as taker delta (positive means forced buying).
"""

from __future__ import annotations

from dataclasses import dataclass

from cryptoscope_shared.comparators import LIQUIDATION_COMPARATORS

# One forced order: (event time in ms, liquidated side, price, size).
LiquidationPoint = tuple[int, str, float, float]


@dataclass(frozen=True)
class WindowTotals:
    """Notional of forced orders inside one rolling window."""

    long_notional: float
    short_notional: float
    points: int

    @property
    def net(self) -> float:
        """Short minus long: positive is forced buying, negative forced selling."""
        return self.short_notional - self.long_notional


def window_totals(
    points: list[LiquidationPoint], window_seconds: int, now_ms: int
) -> WindowTotals:
    """Sum forced-order notional in ``[now_ms - window, now_ms]``.

    Rows outside the window (older than it, or from the future relative to the
    event being evaluated) are ignored, so a restored history that reaches past
    the window cannot inflate the value.
    """
    cutoff = now_ms - max(window_seconds, 0) * 1000
    long_notional = 0.0
    short_notional = 0.0
    count = 0
    for ts_ms, side, price, size in points:
        if ts_ms < cutoff or ts_ms > now_ms:
            continue
        count += 1
        notional = price * size
        if side == "long":
            long_notional += notional
        elif side == "short":
            short_notional += notional
    return WindowTotals(
        long_notional=long_notional, short_notional=short_notional, points=count
    )


def evaluate_liquidation(
    comparator: str,
    threshold: float,
    window_seconds: int,
    points: list[LiquidationPoint],
    now_ms: int,
) -> tuple[bool, float]:
    """Evaluate one liquidation rule over the rolling window.

    Returns ``(triggered, current_value)`` where the value is the net notional
    (short minus long). ``liquidation_above`` fires when the net is above the
    threshold (a short squeeze), ``liquidation_below`` when it is below (a long
    flush); a negative threshold is valid for both. A non-liquidation
    comparator never fires on this path, mirroring ``evaluate_funding``.
    """
    totals = window_totals(points, window_seconds, now_ms)
    net = round(totals.net, 6)
    if comparator == "liquidation_above":
        return net > threshold, net
    if comparator == "liquidation_below":
        return net < threshold, net
    return False, net


def is_liquidation_comparator(comparator: str) -> bool:
    """Whether the comparator reads the forced-order feed."""
    return comparator in LIQUIDATION_COMPARATORS
