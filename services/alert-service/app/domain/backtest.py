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

from cryptoscope_shared.comparators import (
    BOOK_IMBALANCE_COMPARATORS,
    LARGE_PRINT_COMPARATORS,
    LIQUIDATION_COMPARATORS,
)
from cryptoscope_shared.expressions import expression_symbols

from app.domain.evaluation import (
    ABSORPTION_BASELINE_BARS,
    DIVERGENCE_LOOKBACK,
    MIN_SPREAD_BASELINE_POINTS,
    RSI_PERIOD,
    Bar,
    Close,
    evaluate,
    evaluate_expression,
    evaluate_spread,
)
from app.domain.imbalance import ImbalancePoint, evaluate_imbalance
from app.domain.large_prints import LargePrintPoint, evaluate_large_print
from app.domain.liquidations import LiquidationPoint, evaluate_liquidation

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

ORDERFLOW_NOTE = (
    "Order-flow conditions are evaluated on the candle's volume and taker "
    "split as well as its close. Candles are built from polled price "
    "snapshots, so intrabar path, fills and stop losses are not simulated."
)

LIQUIDATION_NOTE = (
    "Liquidation conditions are evaluated on the stored forced-order feed at "
    "each candle close; the candle supplies the clock and forward returns only."
)

IMBALANCE_NOTE = (
    "Book-imbalance conditions are evaluated on the stored depth feed at each "
    "candle close; the candle supplies the clock and forward returns only."
)

LARGE_PRINT_NOTE = (
    "Large-print conditions are evaluated on the stored trade feed at each "
    "candle close; the candle supplies the clock and forward returns only."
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
    if comparator == "delta_divergence":
        return DIVERGENCE_LOOKBACK + 2
    if comparator == "absorption":
        return ABSORPTION_BASELINE_BARS + 2
    if comparator in LIQUIDATION_COMPARATORS:
        # The window is time-based over forced orders, not candle closes, so
        # candle warm-up is just the previous bar for the trigger record.
        return 2
    if comparator in BOOK_IMBALANCE_COMPARATORS:
        # Imbalance rules read the depth feed; one prior bar is enough for the
        # trigger record and forward returns.
        return 2
    if comparator in LARGE_PRINT_COMPARATORS:
        # Large-print rules read the trade feed over a time window; one prior
        # bar is enough for the trigger record and forward returns.
        return 2
    if comparator in ("pct_change_above", "pct_change_below"):
        window_ms = max(window_seconds or 0, 0) * 1000
        return max(2, window_ms // INTERVAL_MS[interval] + 2)
    if comparator in ("drawdown_pct_above", "drawdown_pct_below", "volume_spike_above", "volume_spike_below"):
        window_ms = max(window_seconds or 0, 0) * 1000
        return max(2, window_ms // INTERVAL_MS[interval] + 2)
    if comparator.startswith("spread_"):
        # Aligned pairs a spread comparator needs before it can produce a
        # value, matching the live engine's readiness checks.
        return _spread_required_bars(comparator)
    return 2


def _spread_required_bars(comparator: str) -> int:
    if comparator == "spread_zscore_above":
        return 3
    if comparator in ("spread_percentile_above", "spread_percentile_below"):
        return MIN_SPREAD_BASELINE_POINTS
    return 2


def _required_bars_for_node(node: dict[str, Any], interval: str) -> int:
    if node["type"] == "condition":
        if node["comparator"].startswith("spread_"):
            return _spread_required_bars(node["comparator"])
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
    closes_b: list[Close] | None = None,
    baseline_maxlen: int | None = None,
    symbol_b: str | None = None,
    bars: list[Bar] | None = None,
    bar_series: dict[str, list[Bar]] | None = None,
    liquidations: list[LiquidationPoint] | None = None,
    imbalances: list[ImbalancePoint] | None = None,
    large_prints: list[LargePrintPoint] | None = None,
) -> dict[str, Any]:
    """Replay one rule over ``closes`` (oldest first) and return its metrics.

    Cooldown is measured on candle open times, not wall-clock time: two bars
    inside the cooldown window count as one trigger, like the live engine's
    suppression of a sustained condition.

    ``history_maxlen`` mirrors the live engine's bounded rolling window. A rule
    whose window needs more closes than the engine keeps can never fire in
    production, so replaying with a longer window would flatter it. The result
    reports that mismatch through ``window_fits_history``.

    A flat cross-venue rule passes ``closes_b`` (the quote leg's closes over
    the same range). Replay then mirrors the live engine: a bar whose primary
    leg has no same-timestamp quote close is never evaluated, and the spread
    baseline is the aligned pairs up to that bar, capped at
    ``baseline_maxlen`` (the retained-history bound) when given.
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

    # Flat spread replay aligns the legs by candle open time, like the live
    # engine. Pairs accumulate only where both legs have the same timestamp.
    b_by_time = {open_time_ms: close_b for open_time_ms, close_b in (closes_b or [])}
    baseline = baseline_maxlen if baseline_maxlen is not None else history_maxlen
    aligned_a: list[Close] = []
    aligned_b: list[Close] = []

    trigger_indices: list[int] = []
    triggers: list[dict[str, Any]] = []
    last_trigger_ms: int | None = None

    # Forced orders, oldest first, and their times for window bisects. Only the
    # points inside the rule's window are handed to the pure evaluator per bar.
    liquidation_points = liquidations or []
    liquidation_times = [point[0] for point in liquidation_points]
    imbalance_points = imbalances or []
    imbalance_times = [point[0] for point in imbalance_points]
    print_points = large_prints or []
    print_times = [point[0] for point in print_points]

    for index, (open_time_ms, close) in enumerate(closes):
        if expression is not None:
            truncated = {
                symbol: values[: bisect.bisect_right(times, open_time_ms)]
                for symbol, (times, values) in prepared.items()
            }
            truncated_bars = {
                symbol: [
                    bar for bar in values if bar.open_time_ms <= open_time_ms
                ]
                for symbol, values in (bar_series or {}).items()
            }
            result = evaluate_expression(expression, truncated, truncated_bars)
            triggered, value, matched_symbol = (
                result.triggered,
                result.value,
                result.symbol,
            )
        elif closes_b is not None:
            close_b = b_by_time.get(open_time_ms)
            if close_b is None:
                # The quote leg has no candle at this open time; comparing a
                # stale quote would invent a spread, so skip the bar.
                triggered, value = False, 0.0
            else:
                aligned_a.append((open_time_ms, close))
                aligned_b.append((open_time_ms, close_b))
                triggered, value = evaluate_spread(
                    comparator,
                    threshold,
                    aligned_a[-baseline:],
                    aligned_b[-baseline:],
                )
            matched_symbol = None
        else:
            if comparator in BOOK_IMBALANCE_COMPARATORS:
                position = bisect.bisect_right(imbalance_times, open_time_ms) - 1
                latest = [imbalance_points[position]] if position >= 0 else []
                triggered, value = evaluate_imbalance(comparator, threshold, latest)
                matched_symbol = None
            elif comparator in LIQUIDATION_COMPARATORS:
                window_ms = max(window_seconds or 0, 0) * 1000
                start_index = bisect.bisect_left(
                    liquidation_times, open_time_ms - window_ms
                )
                end_index = bisect.bisect_right(liquidation_times, open_time_ms)
                triggered, value = evaluate_liquidation(
                    comparator,
                    threshold,
                    window_seconds or 0,
                    liquidation_points[start_index:end_index],
                    open_time_ms,
                )
                matched_symbol = None
            elif comparator in LARGE_PRINT_COMPARATORS:
                window_ms = max(window_seconds or 0, 0) * 1000
                start_index = bisect.bisect_left(print_times, open_time_ms - window_ms)
                end_index = bisect.bisect_right(print_times, open_time_ms)
                triggered, value = evaluate_large_print(
                    comparator,
                    threshold,
                    window_seconds or 0,
                    print_points[start_index:end_index],
                    open_time_ms,
                )
                matched_symbol = None
            else:
                start = max(0, index - history_maxlen + 1)
                bar_slice = bars[start : index + 1] if bars else None
                triggered, value = evaluate(
                    comparator,
                    threshold,
                    window_seconds,
                    closes[start : index + 1],
                    bar_slice,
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

    effective_cap = baseline if closes_b is not None else history_maxlen
    carries_orderflow = bars is not None or bool(bar_series)
    liquidation_based = comparator in LIQUIDATION_COMPARATORS
    imbalance_based = comparator in BOOK_IMBALANCE_COMPARATORS
    if liquidation_based:
        evaluation, note = "liquidation_based", LIQUIDATION_NOTE
    elif imbalance_based:
        evaluation, note = "imbalance_based", IMBALANCE_NOTE
    elif comparator in LARGE_PRINT_COMPARATORS:
        evaluation, note = "large_print_based", LARGE_PRINT_NOTE
    elif carries_orderflow:
        evaluation, note = "close_and_orderflow", ORDERFLOW_NOTE
    else:
        evaluation, note = EVALUATION, CLOSE_ONLY_NOTE
    metrics: dict[str, Any] = {
        "bars": len(closes),
        "trigger_count": len(trigger_indices),
        "triggers": triggers[-MAX_RECORDED_TRIGGERS:],
        "triggers_truncated": len(triggers) > MAX_RECORDED_TRIGGERS,
        "warmup_bars": warmup,
        "window_fits_history": warmup <= effective_cap,
        "forward_returns": {
            label: _forward_returns(closes, trigger_indices, horizon_ms // interval_ms)
            for label, horizon_ms in HORIZONS
        },
        "max_adverse_excursion_pct": _max_adverse_excursion(
            closes, trigger_indices, HORIZONS[-1][1] // interval_ms
        ),
        "longest_quiet_seconds": _longest_quiet_seconds(closes, trigger_indices),
        "evaluation": evaluation,
        "note": note,
    }
    if closes_b is not None:
        # Forward returns above are measured on the primary leg's closes; say
        # which quote leg produced the spread so the result cannot be mistaken
        # for a single-series replay.
        metrics["symbol_b"] = symbol_b
        metrics["aligned_bars"] = len(aligned_a)
    return metrics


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
