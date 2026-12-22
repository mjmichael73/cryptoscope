"""Pure evaluation for large-print alert rules.

Large prints arrive one at a time from the trade feed. A rule watches a
rolling time window and compares the net notional inside it, with the two
sides kept apart so aggressive buying and selling cannot cancel into a
quiet-looking zero by accident: the compared value is buys minus sells, the
same sign convention as taker delta (positive means the taker was buying).
"""

from __future__ import annotations

from dataclasses import dataclass

from cryptoscope_shared.comparators import LARGE_PRINT_COMPARATORS

# One large print: (event time in ms, taker was buyer, price, size).
LargePrintPoint = tuple[int, bool, float, float]


@dataclass(frozen=True)
class WindowTotals:
    """Notional of large prints inside one rolling window."""

    buy_notional: float
    sell_notional: float
    points: int

    @property
    def net(self) -> float:
        """Buy minus sell: positive is aggressive buying."""
        return self.buy_notional - self.sell_notional


def window_totals(
    points: list[LargePrintPoint], window_seconds: int, now_ms: int
) -> WindowTotals:
    """Sum large-print notional in ``[now_ms - window, now_ms]``.

    Rows outside the window (older than it, or from the future relative to
    the event being evaluated) are ignored, so a restored history that reaches
    past the window cannot inflate the value.
    """
    cutoff = now_ms - max(window_seconds, 0) * 1000
    buy_notional = 0.0
    sell_notional = 0.0
    count = 0
    for ts_ms, buy, price, size in points:
        if ts_ms < cutoff or ts_ms > now_ms:
            continue
        count += 1
        notional = price * size
        if buy:
            buy_notional += notional
        else:
            sell_notional += notional
    return WindowTotals(
        buy_notional=buy_notional, sell_notional=sell_notional, points=count
    )


def evaluate_large_print(
    comparator: str,
    threshold: float,
    window_seconds: int,
    points: list[LargePrintPoint],
    now_ms: int,
) -> tuple[bool, float]:
    """Evaluate one large-print rule over the rolling window.

    Returns ``(triggered, current_value)`` where the value is the net notional
    (buys minus sells). ``large_print_above`` fires when the net is above the
    threshold (aggressive buying), ``large_print_below`` when it is below
    (aggressive selling); a negative threshold is valid for both. A
    non-large-print comparator never fires on this path, mirroring
    ``evaluate_liquidation``.
    """
    totals = window_totals(points, window_seconds, now_ms)
    net = round(totals.net, 6)
    if comparator == "large_print_above":
        return net > threshold, net
    if comparator == "large_print_below":
        return net < threshold, net
    return False, net


def is_large_print_comparator(comparator: str) -> bool:
    """Whether the comparator reads the large-print feed."""
    return comparator in LARGE_PRINT_COMPARATORS


__all__ = [
    "LargePrintPoint",
    "WindowTotals",
    "evaluate_large_print",
    "is_large_print_comparator",
    "window_totals",
]
