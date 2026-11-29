"""Replay an alert rule over historical closes and report what it would have done.

The live engine evaluates one candle at a time and applies the rule's cooldown
between triggers. This module reproduces that loop over a fixed range and reuses
the same pure ``evaluate`` function, so a backtest cannot disagree with the
engine about what a comparator means.

Candles are built from polled price snapshots, never from trade-by-trade data,
so a candle only tells us its close. Every metric here is close-based: it shows
how often a rule would have fired and what the close did afterwards, not what a
fill or a stop loss would have done.
"""

from __future__ import annotations

import bisect
import itertools
from typing import Any

from cryptoscope_shared.expressions import expression_symbols

from app.domain.evaluation import RSI_PERIOD, Close, evaluate, evaluate_expression

INTERVAL_MS = {
    "1m": 60_000,
    "5m": 300_000,
    "1h": 3_600_000,
    "1d": 86_400_000,
}

# Forward-return horizons reported after every trigger.
HORIZONS = (("1h", 3_600_000), ("4h", 14_400_000), ("1d", 86_400_000))

# A run is bounded so one request cannot ask query-service for an unbounded
# candle range. 5,000 1m bars is about 3.5 days; 90 days of 1h bars fits.
MAX_BARS = 5_000

# The response keeps the most recent triggers for the chart; ``trigger_count``
# is the full total.
MAX_RECORDED_TRIGGERS = 200

EVALUATION = "close_based"

CLOSE_ONLY_NOTE = (
    "Evaluated on candle closes only. Candles are built from polled price "
    "snapshots, so intrabar path, fills and stop losses are not simulated."
)


def bar_count(days: int, interval: str) -> int:
    """Candle count a ``days`` lookback covers at ``interval``."""
    return days * 86_400_000 // INTERVAL_MS[interval]


def required_bars(
    comparator: str, window_seconds: int | None, interval: str
) -> int:
    return _required_bars(comparator, window_seconds, interval)


def required_bars_for_expression(tree: dict[str, Any], interval: str) -> int:
    """Closes a composite rule needs before every condition can decide."""
    return _required_bars_for_node(tree, interval)


def _required_bars(
    comparator: str, window_seconds: int | None, interval: str
) -> int:
    """Closes ``evaluate`` needs before a comparator can produce a value.

    RSI needs a full Wilder window; percent change needs a close at least
    ``window_seconds`` older than the current one; crossings need the previous
    close. A shorter series quietly stays untriggered, matching the live engine.
    """
    if comparator in ("rsi_above", "rsi_below"):
        return RSI_PERIOD + 1
    if comparator in ("pct_change_above", "pct_change_below"):
        window_ms = max(window_seconds or 0, 0) * 1000
        return max(2, window_ms // INTERVAL_MS[interval] + 2)
    return 2


def _required_bars_for_node(node: dict[str, Any], interval: str) -> int:
    if node["type"] == "condition":
        if node["comparator"].startswith("spread_"):
            # Spread z-scores need at least three aligned pairs; a z-score rule
            # is reported as needing that minimum so warm-up is honest.
            return 3 if node["comparator"] == "spread_zscore_above" else 2
        return _required_bars(node["comparator"], node.get("window_seconds"), interval)
    return max(_required_bars_for_node(child, interval) for child in node["children"])


def run_backtest(
    *,
    comparator: str,
    threshold: float,
    window_seconds: int | None,
    cooldown_seconds: int,
    closes: list[Close],
    interval: str,
    history_maxlen: int = 480,
    expression: dict[str, Any] | None = None,
    series: dict[str, list[Close]] | None = None,
) -> dict[str, Any]:
    """Replay one rule over ``closes`` (oldest first) and return its metrics.

    Cooldown is measured on candle open times, not wall-clock time: two bars
    inside the cooldown window count as one trigger, like the live engine's
    suppression of a sustained condition.

    ``history_maxlen`` mirrors the live engine's bounded rolling window. A rule
    whose window needs more closes than the engine keeps can never fire in
    production, so replaying with a longer window would flatter it. The result
    reports that mismatch through ``window_fits_history``.
    """
    interval_ms = INTERVAL_MS[interval]
    warmup = (
        required_bars_for_expression(expression, interval)
        if expression is not None
        else required_bars(comparator, window_seconds, interval)
    )
    cooldown_ms = max(cooldown_seconds, 0) * 1000

    # Composite replay truncates every series to the primary bar's open time,
    # mirroring the live engine, which only ever sees closes up to the candle
    # that just arrived. Times are pre-extracted so each bar is a bisect rather
    # than a scan.
    prepared: dict[str, tuple[list[int], list[Close]]] = {}
    if expression is not None:
        for symbol in expression_symbols(expression):
            values = (series or {}).get(symbol) or []
            prepared[symbol] = ([open_time_ms for open_time_ms, _ in values], values)

    trigger_indices: list[int] = []
    triggers: list[dict[str, Any]] = []
    last_trigger_ms: int | None = None

    for index, (open_time_ms, close) in enumerate(closes):
        if expression is not None:
            truncated = {
                symbol: values[: bisect.bisect_right(times, open_time_ms)]
                for symbol, (times, values) in prepared.items()
            }
            result = evaluate_expression(expression, truncated)
            triggered, value, matched_symbol = (
                result.triggered,
                result.value,
                result.symbol,
            )
        else:
            start = max(0, index - history_maxlen + 1)
            triggered, value = evaluate(
                comparator, threshold, window_seconds, closes[start : index + 1]
            )
            matched_symbol = None
        if not triggered:
            continue
        if last_trigger_ms is not None and open_time_ms - last_trigger_ms < cooldown_ms:
            continue
        last_trigger_ms = open_time_ms
        trigger_indices.append(index)
        trigger: dict[str, Any] = {
            "open_time_ms": open_time_ms,
            "close": close,
            "value": round(value, 6),
        }
        if expression is not None:
            trigger["matched_symbol"] = matched_symbol
        triggers.append(trigger)

    return {
        "bars": len(closes),
        "trigger_count": len(trigger_indices),
        "triggers": triggers[-MAX_RECORDED_TRIGGERS:],
        "triggers_truncated": len(triggers) > MAX_RECORDED_TRIGGERS,
        "warmup_bars": warmup,
        "window_fits_history": warmup <= history_maxlen,
        "forward_returns": {
            label: _forward_returns(closes, trigger_indices, horizon_ms // interval_ms)
            for label, horizon_ms in HORIZONS
        },
        "max_adverse_excursion_pct": _max_adverse_excursion(
            closes, trigger_indices, HORIZONS[-1][1] // interval_ms
        ),
        "longest_quiet_seconds": _longest_quiet_seconds(closes, trigger_indices),
        "evaluation": EVALUATION,
        "note": CLOSE_ONLY_NOTE,
    }


def _forward_returns(
    closes: list[Close], trigger_indices: list[int], bars_ahead: int
) -> dict[str, Any]:
    """Mean close-to-close return a horizon after each trigger."""
    if bars_ahead < 1:
        return {"mean_pct": None, "win_rate_pct": None, "samples": 0}

    returns: list[float] = []
    for index in trigger_indices:
        target = index + bars_ahead
        if target >= len(closes):
            continue
        base = closes[index][1]
        if base == 0:
            continue
        returns.append((closes[target][1] - base) / base * 100.0)

    if not returns:
        return {"mean_pct": None, "win_rate_pct": None, "samples": 0}

    wins = sum(1 for value in returns if value > 0)
    return {
        "mean_pct": round(sum(returns) / len(returns), 4),
        "win_rate_pct": round(wins / len(returns) * 100.0, 2),
        "samples": len(returns),
    }


def _max_adverse_excursion(
    closes: list[Close], trigger_indices: list[int], horizon_bars: int
) -> float | None:
    """Worst close seen inside the longest horizon, in percent.

    Negative numbers are losses. ``None`` when no trigger has any forward bar.
    """
    if horizon_bars < 1:
        return None

    worst: float | None = None
    for index in trigger_indices:
        base = closes[index][1]
        if base == 0:
            continue
        path = closes[index + 1 : index + 1 + horizon_bars]
        if not path:
            continue
        low = min(close for _, close in path)
        excursion = (low - base) / base * 100.0
        worst = excursion if worst is None else min(worst, excursion)

    return None if worst is None else round(worst, 4)


def _longest_quiet_seconds(
    closes: list[Close], trigger_indices: list[int]
) -> int | None:
    """Longest gap without a trigger across the range, edges included."""
    if not closes:
        return None

    times = [open_time_ms for open_time_ms, _ in closes]
    points = [times[0], *[closes[index][0] for index in trigger_indices], times[-1]]
    gaps = [later - earlier for earlier, later in itertools.pairwise(points)]
    return round(max(gaps) / 1000) if gaps else 0
