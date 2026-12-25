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
from dataclasses import dataclass

from cryptoscope_shared.comparators import ORDERFLOW_COMPARATORS
from cryptoscope_shared.indicators import rsi

# A close observation: (candle open time in ms, close price).
Close = tuple[int, float]

RSI_PERIOD = 14

# A divergence compares the newest bar against the bar this many positions
# earlier, matching the order-flow read (`GET /v1/orderflow`). Five bars spans a
# short pullback without lagging behind a fresh move.
DIVERGENCE_LOOKBACK = 5
# Absorption needs a baseline to call a bar "heavy": the prior bars' mean
# volume and mean absolute move.
ABSORPTION_BASELINE_BARS = 5


@dataclass(frozen=True)
class Bar:
    """One closed candle with the fields order-flow rules read."""

    open_time_ms: int
    close: float
    buy_volume: float = 0.0
    volume: float = 0.0

    @property
    def sell_volume(self) -> float:
        return max(self.volume - max(self.buy_volume, 0.0), 0.0)

    @property
    def delta(self) -> float:
        """Taker-buy minus taker-sell volume for this bar."""
        return max(self.buy_volume, 0.0) - self.sell_volume

# A percentile rule compares the newest spread against the pair's own aligned
# history; below this many aligned pairs the rank is mostly the newest point
# itself, so the rule stays untriggered (and ready=False in a composite tree).
MIN_SPREAD_BASELINE_POINTS = 5


def evaluate(
    comparator: str,
    threshold: float,
    window_seconds: int | None,
    closes: list[Close],
    bars: list[Bar] | None = None,
) -> tuple[bool, float]:
    """Evaluate one rule against the close series.

    Returns ``(triggered, current_value)`` where ``current_value`` is the
    number that was compared (close price, percent change, RSI, or an
    order-flow measure) — it goes into the trigger record and notifications.

    ``bars`` carries the volume and taker split for order-flow comparators;
    without them those rules stay untriggered.
    """
    if comparator in ORDERFLOW_COMPARATORS:
        return _evaluate_orderflow(comparator, threshold, bars or [])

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

    if comparator in ("drawdown_pct_above", "drawdown_pct_below"):
        return _evaluate_drawdown(comparator, threshold, window_seconds, closes)

    if comparator in ("volume_spike_above", "volume_spike_below"):
        return _evaluate_volume_spike(comparator, threshold, window_seconds, bars or [])

    # Unknown comparator: never fire rather than crash the engine.
    return False, closes[-1][1]


def _evaluate_orderflow(
    comparator: str, threshold: float, bars: list[Bar]
) -> tuple[bool, float]:
    """Evaluate a delta-based comparator over the bar history.

    Both measures are relative to the newest bar: divergence compares against
    ``DIVERGENCE_LOOKBACK`` bars earlier, absorption against the prior
    ``ABSORPTION_BASELINE_BARS`` bars. Insufficient history stays untriggered.
    """
    if comparator == "delta_divergence":
        if len(bars) <= DIVERGENCE_LOOKBACK:
            return False, 0.0
        cumulative = 0.0
        cumulative_at: list[float] = []
        for bar in bars:
            cumulative += bar.delta
            cumulative_at.append(cumulative)
        current = bars[-1]
        earlier = bars[-1 - DIVERGENCE_LOOKBACK]
        current_cum = cumulative_at[-1]
        earlier_cum = cumulative_at[-1 - DIVERGENCE_LOOKBACK]
        # A higher price high against a lower delta high is distribution
        # (bearish); a lower price low against a higher delta low is
        # accumulation (bullish). The value keeps the sign.
        if current.close > earlier.close and current_cum < earlier_cum:
            return abs(current_cum - earlier_cum) >= threshold, current_cum - earlier_cum
        if current.close < earlier.close and current_cum > earlier_cum:
            return abs(current_cum - earlier_cum) >= threshold, current_cum - earlier_cum
        return False, current_cum - earlier_cum

    if comparator == "absorption":
        if len(bars) <= ABSORPTION_BASELINE_BARS:
            return False, 0.0
        window = bars[-1 - ABSORPTION_BASELINE_BARS : -1]
        mean_volume = sum(bar.volume for bar in window) / len(window)
        if mean_volume <= 0:
            return False, 0.0
        multiple = bars[-1].volume / mean_volume
        moves = [
            abs(bars[i].close - bars[i - 1].close)
            for i in range(len(bars) - len(window), len(bars))
        ]
        mean_move = sum(moves) / len(moves) if moves else 0.0
        move = abs(bars[-1].close - bars[-2].close)
        return multiple >= threshold and move <= mean_move, multiple

    return False, 0.0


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
    basis points for ``spread_above``/``spread_below``, the z-score for
    ``spread_zscore_above``, and the percentile rank (0–100) for the percentile
    comparators. With no aligned pair — one leg empty, or the legs' newest
    candles differ — the result is untriggered and ``0.0``.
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
    if comparator in ("spread_percentile_above", "spread_percentile_below"):
        if len(spreads) < MIN_SPREAD_BASELINE_POINTS:
            return False, round(current, 4)
        rank = spread_percentile_rank(spreads)
        if comparator == "spread_percentile_above":
            return rank >= threshold, round(rank, 4)
        return rank <= threshold, round(rank, 4)

    return False, round(current, 4)


def spread_percentile_rank(spreads: list[float]) -> float:
    """Percentile rank (0–100) of the newest spread within ``spreads``.

    The rank is the share of aligned spreads at or below the newest one, the
    same definition the Market Data spread chart reports, so a rule threshold
    of 95 fires exactly when the chart's rank reaches 95.
    """
    if not spreads:
        return 0.0
    current = spreads[-1]
    at_or_below = sum(1 for value in spreads if value <= current)
    return at_or_below / len(spreads) * 100.0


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

def _evaluate_drawdown(
    comparator: str,
    threshold: float,
    window_seconds: int | None,
    closes: list[Close],
) -> tuple[bool, float]:
    """Percentage drop from the rolling peak close over ``window_seconds``.

    The peak is the highest close at or after ``current_time - window``; the
    drawdown is ``(peak - current) / peak * 100``. A missing window or a
    non-positive peak stays untriggered.
    """
    window_ms = (window_seconds or 0) * 1000
    current_time, current = closes[-1]
    cutoff = current_time - window_ms
    window = [close for open_time_ms, close in closes if open_time_ms >= cutoff]
    if not window:
        return False, current
    peak = max(window)
    if peak <= 0:
        return False, current
    drawdown = (peak - current) / peak * 100.0
    if comparator == "drawdown_pct_above":
        return drawdown >= threshold, drawdown
    return drawdown < threshold, drawdown


def _evaluate_volume_spike(
    comparator: str,
    threshold: float,
    window_seconds: int | None,
    bars: list[Bar],
) -> tuple[bool, float]:
    """Current bar volume as a multiple of average volume over ``window_seconds``.

    The baseline is the mean volume of bars in the window excluding the
    current bar, so the current bar is compared against recent history rather
    than itself. Insufficient baseline or a zero average stays untriggered.
    """
    if not bars:
        return False, 0.0
    window_ms = (window_seconds or 0) * 1000
    current = bars[-1]
    cutoff = current.open_time_ms - window_ms
    baseline = [
        bar.volume
        for bar in bars[:-1]
        if bar.open_time_ms >= cutoff
    ]
    if not baseline:
        return False, current.volume
    mean_volume = sum(baseline) / len(baseline)
    if mean_volume <= 0:
        return False, current.volume
    ratio = current.volume / mean_volume
    if comparator == "volume_spike_above":
        return ratio >= threshold, ratio
    return ratio < threshold, ratio


# ---------------------------------------------------------------------------
# Composite expressions (roadmap HP-6)
# ---------------------------------------------------------------------------

from dataclasses import dataclass
from typing import Any

from cryptoscope_shared.comparators import SPREAD_COMPARATORS


@dataclass(frozen=True)
class ExpressionResult:
    """Outcome of one composite tree for one candle event."""

    triggered: bool
    value: float
    symbol: str | None
    # False when at least one required series was still warming up or a spread
    # leg was missing, so the tree could not be decided. A ``not`` node must
    # never invert an unknown into a trigger.
    ready: bool


@dataclass(frozen=True)
class _Outcome:
    state: bool | None
    value: float
    symbol: str | None


def evaluate_expression(
    tree: dict[str, Any],
    series: dict[str, list[Close]],
    bars: dict[str, list[Bar]] | None = None,
) -> ExpressionResult:
    """Evaluate a composite rule tree over per-symbol close series.

    ``and`` requires every child to be true, ``or`` any child, and ``not``
    inverts a single child. A child that cannot be evaluated yet makes the
    result unknown instead of false, so ``not`` of a warming-up condition stays
    untriggered rather than firing on missing data. ``bars`` carries the
    volume/taker split for order-flow conditions.
    """
    outcome = _evaluate_node(tree, series, bars)
    return ExpressionResult(
        triggered=outcome.state is True,
        value=round(outcome.value, 6) if outcome.state is not None else 0.0,
        symbol=outcome.symbol,
        ready=outcome.state is not None,
    )


def spread_symbols(tree: dict[str, Any]) -> set[str]:
    """Symbols that take part in a spread condition anywhere in ``tree``.

    Those legs need the full retained baseline series, not the shorter
    evaluation slice the other comparators read, so the consumer uses this to
    pick which series to load in full.
    """
    symbols: set[str] = set()
    if tree.get("type") == "condition":
        if tree.get("comparator") in SPREAD_COMPARATORS:
            if tree.get("symbol"):
                symbols.add(str(tree["symbol"]))
            if tree.get("symbol_b"):
                symbols.add(str(tree["symbol_b"]))
        return symbols
    for child in tree.get("children", []):
        symbols.update(spread_symbols(child))
    return symbols


def expression_uses_orderflow(tree: dict[str, Any]) -> bool:
    """Whether any condition in ``tree`` reads volume or the taker split."""
    if tree.get("type") == "condition":
        return str(tree.get("comparator", "")) in ORDERFLOW_COMPARATORS
    return any(expression_uses_orderflow(child) for child in tree.get("children", []))


def _evaluate_node(
    node: dict[str, Any],
    series: dict[str, list[Close]],
    bars: dict[str, list[Bar]] | None = None,
) -> _Outcome:
    node_type = node.get("type")
    if node_type == "condition":
        return _evaluate_leaf(node, series, bars)
    if node_type == "not":
        child = _evaluate_node(node["children"][0], series, bars)
        if child.state is None:
            return child
        return _Outcome(not child.state, child.value, child.symbol)
    if node_type in ("and", "or"):
        return _evaluate_logic(node_type, node["children"], series, bars)
    return _Outcome(None, 0.0, None)


def _evaluate_logic(
    node_type: str,
    children: list[dict[str, Any]],
    series: dict[str, list[Close]],
    bars: dict[str, list[Bar]] | None = None,
) -> _Outcome:
    outcomes = [_evaluate_node(child, series, bars) for child in children]
    decided = [outcome for outcome in outcomes if outcome.state is not None]

    if node_type == "and":
        false = [outcome for outcome in decided if outcome.state is False]
        if false:
            return false[0]
        if len(decided) < len(outcomes):
            return _Outcome(None, 0.0, None)
        # Every child held; report the last condition's value as the number
        # that was compared.
        last = decided[-1]
        return _Outcome(True, last.value, last.symbol)

    true = [outcome for outcome in decided if outcome.state is True]
    if true:
        return true[0]
    if len(decided) < len(outcomes):
        return _Outcome(None, 0.0, None)
    last = decided[-1]
    return _Outcome(False, last.value, last.symbol)


def _evaluate_leaf(
    node: dict[str, Any],
    series: dict[str, list[Close]],
    bars: dict[str, list[Bar]] | None = None,
) -> _Outcome:
    comparator = node["comparator"]
    symbol = node["symbol"]
    threshold = float(node["threshold"])
    closes = series.get(symbol, [])
    symbol_bars = (bars or {}).get(symbol, [])
    symbol_b = node.get("symbol_b")
    closes_b = series.get(symbol_b, []) if symbol_b else []

    ready = _leaf_ready(
        comparator, node.get("window_seconds"), closes, closes_b, symbol_bars
    )
    if not ready:
        return _Outcome(None, 0.0, symbol)

    if comparator in SPREAD_COMPARATORS:
        triggered, value = evaluate_spread(comparator, threshold, closes, closes_b)
    else:
        triggered, value = evaluate(
            comparator, threshold, node.get("window_seconds"), closes, symbol_bars
        )
    return _Outcome(triggered, value, symbol)


def _leaf_ready(
    comparator: str,
    window_seconds: int | None,
    closes: list[Close],
    closes_b: list[Close],
    bars: list[Bar] | None = None,
) -> bool:
    """Whether a condition has enough aligned data to produce a real answer."""
    if not closes:
        return False

    if comparator == "delta_divergence":
        return len(bars or []) > DIVERGENCE_LOOKBACK
    if comparator == "absorption":
        return len(bars or []) > ABSORPTION_BASELINE_BARS

    if comparator in SPREAD_COMPARATORS:
        # Mirror the live spread contract: a stale or missing leg suppresses
        # the comparison rather than comparing an older price.
        if not closes_b or closes_b[-1][0] != closes[-1][0]:
            return False
        aligned_a, aligned_b = _aligned(closes, closes_b)
        if not aligned_a:
            return False
        if comparator == "spread_zscore_above":
            spreads = [
                spread_bps(close_a, close_b)
                for (_, close_a), (_, close_b) in zip(aligned_a, aligned_b)
            ]
            return _zscore(spreads) is not None
        if comparator in ("spread_percentile_above", "spread_percentile_below"):
            return len(aligned_a) >= MIN_SPREAD_BASELINE_POINTS
        return True

    if comparator in ("crosses_above", "crosses_below"):
        return len(closes) >= 2
    if comparator in ("pct_change_above", "pct_change_below"):
        window_ms = (window_seconds or 0) * 1000
        current_time = closes[-1][0]
        return any(
            open_time_ms <= current_time - window_ms for open_time_ms, _ in closes[:-1]
        )
    if comparator in ("drawdown_pct_above", "drawdown_pct_below"):
        window_ms = (window_seconds or 0) * 1000
        current_time = closes[-1][0]
        return any(
            open_time_ms <= current_time - window_ms for open_time_ms, _ in closes[:-1]
        )
    if comparator in ("rsi_above", "rsi_below"):
        return rsi([close for _, close in closes]) is not None
    return True
