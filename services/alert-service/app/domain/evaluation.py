"""Pure evaluation functions for alert rules.

Every comparator is evaluated over a rolling series of closes so the logic is
free of I/O and trivially unit-testable. The engine feeds each rule the close
history for the rule's interval and gets back ``(triggered, current_value)``.

These functions never raise for insufficient data — a rule quietly stays
untriggered until enough closes exist (documented warm-up after a restart).

Spread comparators take two close series and only ever compare timestamps both
series contain. A missing leg is not interpolated and never produces a trigger.
"""

from __future__ import annotations

import math

from cryptoscope_shared.indicators import rsi

# A close observation: (candle open time in ms, close price).
Close = tuple[int, float]

RSI_PERIOD = 14


def evaluate(
    comparator: str,
    threshold: float,
    window_seconds: int | None,
    closes: list[Close],
) -> tuple[bool, float]:
    """Evaluate one rule against the close series.

    Returns ``(triggered, current_value)`` where ``current_value`` is the
    number that was compared (close price, percent change, or RSI) — it goes
    into the trigger record and notifications.
    """
    if not closes:
        return False, 0.0

    if comparator == "above":
        current = closes[-1][1]
        return current > threshold, current

    if comparator == "below":
        current = closes[-1][1]
        return current < threshold, current

    if comparator == "crosses_above":
        if len(closes) < 2:
            return False, closes[-1][1]
        previous, current = closes[-2][1], closes[-1][1]
        return previous <= threshold < current, current

    if comparator == "crosses_below":
        if len(closes) < 2:
            return False, closes[-1][1]
        previous, current = closes[-2][1], closes[-1][1]
        return previous >= threshold > current, current

    if comparator in ("pct_change_above", "pct_change_below"):
        return _evaluate_pct_change(comparator, threshold, window_seconds, closes)

    if comparator in ("rsi_above", "rsi_below"):
        return _evaluate_rsi(comparator, threshold, closes)

    # Unknown comparator: never fire rather than crash the engine.
    return False, closes[-1][1]


def evaluate_spread(
    comparator: str,
    threshold: float,
    closes_a: list[Close],
    closes_b: list[Close],
) -> tuple[bool, float]:
    """Evaluate a cross-venue rule over two close series.

    ``closes_a`` is the rule's ``symbol`` and ``closes_b`` its ``symbol_b``.
    Both are paired by candle open time, so a quiet or missing venue simply
    shortens the series instead of shifting the comparison. The spread is in
    basis points: ``(a - b) / b * 10000``.

    Returns ``(triggered, current_value)``. ``current_value`` is the spread in
    basis points for ``spread_above``/``spread_below`` and the z-score for
    ``spread_zscore_above``. With no aligned pair — one leg empty, or the legs'
    newest candles differ — the result is untriggered and ``0.0``.
    """
    closes_a, closes_b = _aligned(closes_a, closes_b)
    if not closes_a:
        return False, 0.0

    spreads = [
        spread_bps(close_a, close_b)
        for (_, close_a), (_, close_b) in zip(closes_a, closes_b)
    ]
    current = spreads[-1]

    if comparator == "spread_above":
        return current >= threshold, round(current, 4)
    if comparator == "spread_below":
        return current <= -threshold, round(current, 4)
    if comparator == "spread_zscore_above":
        z = _zscore(spreads)
        if z is None:
            return False, round(current, 4)
        return z >= threshold, round(z, 4)

    return False, round(current, 4)


def spread_bps(close_a: float, close_b: float) -> float:
    """Basis-point spread of two venue prices, relative to the second leg."""
    if close_b == 0:
        return 0.0
    return (close_a - close_b) / close_b * 10_000.0


def _aligned(
    closes_a: list[Close], closes_b: list[Close]
) -> tuple[list[Close], list[Close]]:
    """Trim both series to the candle open times they share, oldest first."""
    b_by_time = {open_time_ms: close for open_time_ms, close in closes_b}
    aligned_a: list[Close] = []
    aligned_b: list[Close] = []
    for open_time_ms, close_a in closes_a:
        close_b = b_by_time.get(open_time_ms)
        if close_b is None:
            continue
        aligned_a.append((open_time_ms, close_a))
        aligned_b.append((open_time_ms, close_b))
    return aligned_a, aligned_b


def _zscore(spreads: list[float]) -> float | None:
    """Population z-score of the newest spread, or ``None`` without a baseline."""
    if len(spreads) < 3:
        return None
    mean = sum(spreads) / len(spreads)
    variance = sum((value - mean) ** 2 for value in spreads) / len(spreads)
    if variance <= 0:
        return None
    return (spreads[-1] - mean) / math.sqrt(variance)


def _evaluate_pct_change(
    comparator: str,
    threshold: float,
    window_seconds: int | None,
    closes: list[Close],
) -> tuple[bool, float]:
    window_ms = (window_seconds or 0) * 1000
    current_time, current = closes[-1]
    baseline = None
    for open_time_ms, close in reversed(closes[:-1]):
        if open_time_ms <= current_time - window_ms:
            baseline = close
            break
    if baseline is None or baseline == 0:
        return False, current
    pct_change = (current - baseline) / baseline * 100.0
    if comparator == "pct_change_above":
        return pct_change >= threshold, pct_change
    return pct_change <= -threshold, pct_change


def _evaluate_rsi(
    comparator: str,
    threshold: float,
    closes: list[Close],
) -> tuple[bool, float]:
    value = rsi([close for _, close in closes])
    if value is None:
        # Not enough history for RSI(14) yet — report the latest close.
        return False, closes[-1][1]
    if comparator == "rsi_above":
        return value > threshold, value
    return value < threshold, value
