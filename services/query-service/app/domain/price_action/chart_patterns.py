"""Classical chart-pattern detection over the swing sequence.

Every pattern is geometry on the alternating swing list: a shape (peaks,
valleys, boundary lines) with the evidence that supports it (touch counts),
then one shared lifecycle scan over the closes that follow the last boundary
point. The scan checks invalidation before the trigger on every bar, so a
pattern that failed first can never be reported as confirmed, and it never
looks past the bar it is deciding.

Boundary lines are evaluated by bar index, not by price alone: a triangle's
trigger moves with the line, and a constant snapshot of the line would fire
late or early.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence

from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.price_action.geometry import (
    Line,
    line_through,
    value_at,
    within,
)
from app.domain.price_action.models import ChartPattern, PatternPoint, Swing

DEFAULT_TOLERANCE_PCT = 0.5
MIN_TOLERANCE_PCT = 0.05
MAX_TOLERANCE_PCT = 5.0

# The smallest span, in bars, that can hold a pattern.
MIN_PATTERN_BARS = 3

# Pole sizing for flags and pennants, in ATR units, and the consolidation
# limits that keep a pullback from being a reversal.
POLE_ATR = 3.0
POLE_MAX_BARS = 10
MAX_POLE_RETRACEMENT = 0.5
ATR_PERIOD = 14


def checked_tolerance(value: float) -> float:
    """Reject a price-equality tolerance outside the supported range."""
    if not MIN_TOLERANCE_PCT <= value <= MAX_TOLERANCE_PCT:
        raise ValidationError(
            "tolerance_pct must be between "
            f"{MIN_TOLERANCE_PCT:g} and {MAX_TOLERANCE_PCT:g}"
        )
    return value


def detect(
    candles: Sequence[Candle],
    swing_sequence: Sequence[Swing],
    tolerance_pct: float = DEFAULT_TOLERANCE_PCT,
) -> tuple[ChartPattern, ...]:
    """Every chart pattern in the window, one per shape."""
    tolerance = checked_tolerance(tolerance_pct)
    if not candles or len(swing_sequence) < 3:
        return ()
    index = {candle.open_time_ms: position for position, candle in enumerate(candles)}
    sequence = list(swing_sequence)

    found: list[ChartPattern] = []
    found.extend(_doubles(candles, sequence, tolerance, index))
    found.extend(_triples(candles, sequence, tolerance, index))
    found.extend(_head_shoulders(candles, sequence, tolerance, index))
    found.extend(_boundaries(candles, sequence, tolerance, index))
    found.extend(_pole_patterns(candles, sequence, tolerance, index))
    return _dedupe(found)


# ---------------------------------------------------------------- primitives


def _usable_from(swing: Swing) -> int:
    """The first candle time at which the swing is actually known."""
    return max(swing.open_time_ms, swing.confirmed_at_ms)


def _point(swing: Swing) -> PatternPoint:
    return PatternPoint(open_time_ms=swing.open_time_ms, price=swing.price)


def _lifecycle(
    candles: Sequence[Candle],
    last_ms: int,
    trigger: float | None,
    invalidation: float | None,
    direction: str,
) -> tuple[str, int | None]:
    """Status of a horizontal-level pattern, invalidation checked first."""
    for candle in candles:
        if candle.open_time_ms <= last_ms:
            continue
        if direction == "bearish":
            if invalidation is not None and candle.close > invalidation:
                return "invalidated", None
            if trigger is not None and candle.close < trigger:
                return "confirmed", candle.open_time_ms
        else:
            if invalidation is not None and candle.close < invalidation:
                return "invalidated", None
            if trigger is not None and candle.close > trigger:
                return "confirmed", candle.open_time_ms
    return "forming", None


def _unilateral(
    candles: Sequence[Candle],
    last_ms: int,
    index: dict[int, int],
    upper: Line,
    lower: Line,
    mode: str,
    last_position: int,
) -> tuple[str, int | None, float]:
    """Sloped-boundary lifecycle for a one-directional shape.

    ``mode`` is the breakout direction. Invalidation is the opposite
    boundary, evaluated on the same bar as the trigger.
    """
    trigger_line = upper if mode == "bullish" else lower
    for candle in candles:
        if candle.open_time_ms <= last_ms:
            continue
        position = index.get(candle.open_time_ms)
        if position is None:
            continue
        top, bottom = value_at(upper, position), value_at(lower, position)
        if mode == "bullish":
            if candle.close < bottom:
                return "invalidated", None, value_at(trigger_line, last_position)
            if candle.close > top:
                return "confirmed", candle.open_time_ms, top
        else:
            if candle.close > top:
                return "invalidated", None, value_at(trigger_line, last_position)
            if candle.close < bottom:
                return "confirmed", candle.open_time_ms, bottom
    return "forming", None, value_at(trigger_line, last_position)


def _bilateral(
    candles: Sequence[Candle],
    last_ms: int,
    index: dict[int, int],
    upper: Line,
    lower: Line,
    last_position: int,
) -> tuple[str, int | None, float | None, str]:
    """Breakout either way: the first boundary close decides direction."""
    for candle in candles:
        if candle.open_time_ms <= last_ms:
            continue
        position = index.get(candle.open_time_ms)
        if position is None:
            continue
        top, bottom = value_at(upper, position), value_at(lower, position)
        if candle.close > top:
            return "confirmed", candle.open_time_ms, top, "bullish"
        if candle.close < bottom:
            return "confirmed", candle.open_time_ms, bottom, "bearish"
    nearest = value_at(upper, last_position)
    return "forming", None, nearest, "neutral"


def _rank(pattern: ChartPattern) -> tuple[int, int]:
    status = {"confirmed": 2, "forming": 1, "invalidated": 0}[pattern.status]
    return status, pattern.touches


def _dedupe(found: list[ChartPattern]) -> tuple[ChartPattern, ...]:
    """Keep one entry per (name, first anchor): the best-ranked shape."""
    best: dict[tuple[str, int], ChartPattern] = {}
    for pattern in found:
        key = (pattern.name, pattern.points[0].open_time_ms)
        current = best.get(key)
        if current is None or _rank(pattern) > _rank(current):
            best[key] = pattern
    return tuple(
        sorted(
            best.values(),
            key=lambda p: (p.breakout_ms or p.points[-1].open_time_ms, p.name),
        )
    )


# ---------------------------------------------------------------- reversal


def _doubles(
    candles: Sequence[Candle],
    sequence: list[Swing],
    tolerance: float,
    index: dict[int, int],
) -> list[ChartPattern]:
    found: list[ChartPattern] = []
    for position in range(len(sequence) - 2):
        first, middle, last = sequence[position : position + 3]
        if first.kind == middle.kind or middle.kind == last.kind:
            continue
        if first.kind != last.kind or not within(first.price, last.price, tolerance):
            continue
        span = index.get(last.open_time_ms, 0) - index.get(first.open_time_ms, 0)
        if span < MIN_PATTERN_BARS:
            continue
        points = (_point(first), _point(middle), _point(last))
        if first.kind == "high":
            tops = (first.price + last.price) / 2
            neckline = middle.price
            if tops <= neckline:
                continue
            trigger, invalidation = neckline, max(first.price, last.price)
            target = neckline - (tops - neckline)
            direction = "bearish"
            name = "double_top"
        else:
            bottoms = (first.price + last.price) / 2
            neckline = middle.price
            if bottoms >= neckline:
                continue
            trigger, invalidation = neckline, min(first.price, last.price)
            target = neckline + (neckline - bottoms)
            direction = "bullish"
            name = "double_bottom"
        status, breakout = _lifecycle(
            candles, _usable_from(last), trigger, invalidation, direction
        )
        found.append(
            ChartPattern(
                name=name,
                family="reversal",
                direction=direction,
                status=status,
                points=points,
                trigger=trigger,
                invalidation=invalidation,
                target=target,
                breakout_ms=breakout,
                touches=2,
            )
        )
    return found


def _triples(
    candles: Sequence[Candle],
    sequence: list[Swing],
    tolerance: float,
    index: dict[int, int],
) -> list[ChartPattern]:
    found: list[ChartPattern] = []
    for position in range(len(sequence) - 4):
        window = sequence[position : position + 5]
        kinds = [swing.kind for swing in window]
        if kinds != ["high", "low", "high", "low", "high"] and kinds != [
            "low",
            "high",
            "low",
            "high",
            "low",
        ]:
            continue
        extremes = [window[0], window[2], window[4]]
        valleys = [window[1], window[3]]
        if not all(within(extremes[0].price, other.price, tolerance) for other in extremes[1:]):
            continue
        if not within(valleys[0].price, valleys[1].price, tolerance):
            continue
        span = index.get(window[-1].open_time_ms, 0) - index.get(window[0].open_time_ms, 0)
        if span < MIN_PATTERN_BARS:
            continue
        points = tuple(_point(swing) for swing in window)
        if kinds[0] == "high":
            trigger = min(valley.price for valley in valleys)
            mean_top = sum(extreme.price for extreme in extremes) / 3
            if mean_top <= trigger:
                continue
            invalidation = max(extreme.price for extreme in extremes)
            target = trigger - (mean_top - trigger)
            direction, name = "bearish", "triple_top"
        else:
            trigger = max(valley.price for valley in valleys)
            mean_bottom = sum(extreme.price for extreme in extremes) / 3
            if mean_bottom >= trigger:
                continue
            invalidation = min(extreme.price for extreme in extremes)
            target = trigger + (trigger - mean_bottom)
            direction, name = "bullish", "triple_bottom"
        status, breakout = _lifecycle(
            candles, _usable_from(window[-1]), trigger, invalidation, direction
        )
        found.append(
            ChartPattern(
                name=name,
                family="reversal",
                direction=direction,
                status=status,
                points=points,
                trigger=trigger,
                invalidation=invalidation,
                target=target,
                breakout_ms=breakout,
                touches=3,
            )
        )
    return found


def _head_shoulders(
    candles: Sequence[Candle],
    sequence: list[Swing],
    tolerance: float,
    index: dict[int, int],
) -> list[ChartPattern]:
    found: list[ChartPattern] = []
    for position in range(len(sequence) - 4):
        window = sequence[position : position + 5]
        kinds = [swing.kind for swing in window]
        if kinds == ["high", "low", "high", "low", "high"]:
            left, first_valley, head, second_valley, right = window
            if not head.price > left.price or not head.price > right.price:
                continue
            if not within(left.price, right.price, tolerance):
                continue
            if not within(first_valley.price, second_valley.price, tolerance):
                continue
            neckline = (first_valley.price + second_valley.price) / 2
            if head.price <= neckline:
                continue
            trigger = neckline
            invalidation = max(left.price, right.price)
            target = neckline - (head.price - neckline)
            direction, name = "bearish", "head_and_shoulders"
        elif kinds == ["low", "high", "low", "high", "low"]:
            left, first_peak, head, second_peak, right = window
            if not head.price < left.price or not head.price < right.price:
                continue
            if not within(left.price, right.price, tolerance):
                continue
            if not within(first_peak.price, second_peak.price, tolerance):
                continue
            neckline = (first_peak.price + second_peak.price) / 2
            if head.price >= neckline:
                continue
            trigger = neckline
            invalidation = min(left.price, right.price)
            target = neckline + (neckline - head.price)
            direction, name = "bullish", "inverse_head_and_shoulders"
        else:
            continue
        span = index.get(window[-1].open_time_ms, 0) - index.get(window[0].open_time_ms, 0)
        if span < MIN_PATTERN_BARS:
            continue
        status, breakout = _lifecycle(
            candles, _usable_from(window[-1]), trigger, invalidation, direction
        )
        found.append(
            ChartPattern(
                name=name,
                family="reversal",
                direction=direction,
                status=status,
                points=tuple(_point(swing) for swing in window),
                trigger=trigger,
                invalidation=invalidation,
                target=target,
                breakout_ms=breakout,
                touches=5,
            )
        )
    return found


# ------------------------------------------------------- boundary patterns


def _boundaries(
    candles: Sequence[Candle],
    sequence: list[Swing],
    tolerance: float,
    index: dict[int, int],
) -> list[ChartPattern]:
    """Triangles, rectangles, wedges, and broadening formations.

    A window is valid when every high sits on the upper line and every low on
    the lower line within tolerance, the lines do not cross, and the shape has
    at least two touches per side. The line slopes then classify it.
    """
    found: list[ChartPattern] = []
    for end in range(4, len(sequence)):
        for size in (5, 7, 9):
            start = end - size + 1
            if start < 0:
                continue
            window = sequence[start : end + 1]
            highs = [swing for swing in window if swing.kind == "high"]
            lows = [swing for swing in window if swing.kind == "low"]
            if len(highs) < 2 or len(lows) < 2:
                continue
            upper = line_through(highs[0], highs[-1], index)
            lower = line_through(lows[0], lows[-1], index)
            if upper is None or lower is None:
                continue
            first_position = index.get(window[0].open_time_ms)
            last_position = index.get(window[-1].open_time_ms)
            if first_position is None or last_position is None:
                continue
            if not all(
                within(swing.price, value_at(upper, index[swing.open_time_ms]), tolerance)
                for swing in highs
            ):
                continue
            if not all(
                within(swing.price, value_at(lower, index[swing.open_time_ms]), tolerance)
                for swing in lows
            ):
                continue
            if any(
                value_at(upper, position) <= value_at(lower, position)
                for position in range(first_position, last_position + 1)
            ):
                continue

            span = last_position - first_position
            mean_price = sum(swing.price for swing in window) / len(window)
            flat_band = mean_price * tolerance / 100.0
            upper_slope, lower_slope = upper[0], lower[0]
            flat_upper = abs(upper_slope) * span <= flat_band
            flat_lower = abs(lower_slope) * span <= flat_band

            if flat_upper and flat_lower:
                name, family, mode = "rectangle", "bilateral", "bilateral"
            elif flat_upper and lower_slope > 0:
                name, family, mode = "ascending_triangle", "continuation", "bullish"
            elif flat_lower and upper_slope < 0:
                name, family, mode = "descending_triangle", "continuation", "bearish"
            elif upper_slope < 0 < lower_slope:
                name, family, mode = "symmetrical_triangle", "bilateral", "bilateral"
            elif upper_slope > 0 > lower_slope:
                name, family, mode = "broadening", "bilateral", "bilateral"
            elif upper_slope > 0 and lower_slope > 0 and upper_slope < lower_slope:
                name, family, mode = "rising_wedge", "bilateral", "bearish"
            elif upper_slope < 0 and lower_slope < 0 and upper_slope < lower_slope:
                name, family, mode = "falling_wedge", "bilateral", "bullish"
            else:
                continue

            height = max(
                value_at(upper, position) - value_at(lower, position)
                for position in range(first_position, last_position + 1)
            )
            points = tuple(_point(swing) for swing in window)
            touches = len(highs) + len(lows)

            if mode == "bilateral":
                status, breakout, trigger, direction = _bilateral(
                    candles, _usable_from(window[-1]), index,
                    upper, lower, last_position,
                )
                target = (
                    None
                    if trigger is None
                    else trigger + height
                    if direction == "bullish"
                    else trigger - height
                )
                invalidation = None
            else:
                status, breakout, trigger = _unilateral(
                    candles, _usable_from(window[-1]), index, upper, lower, mode,
                    last_position,
                )
                direction = mode
                target = trigger + height if mode == "bullish" else trigger - height
                invalidation = (
                    value_at(lower, last_position)
                    if mode == "bullish"
                    else value_at(upper, last_position)
                )

            found.append(
                ChartPattern(
                    name=name,
                    family=family,
                    direction=direction,
                    status=status,
                    points=points,
                    trigger=trigger,
                    invalidation=invalidation,
                    target=target,
                    breakout_ms=breakout,
                    touches=touches,
                )
            )
    return found


# ------------------------------------------------------- flags and pennants


def _atr(candles: Sequence[Candle]) -> float:
    if len(candles) < 2:
        return 0.0
    ranges = [
        max(
            candle.high - candle.low,
            abs(candle.high - previous.close),
            abs(candle.low - previous.close),
        )
        for previous, candle in itertools.pairwise(candles)
    ]
    period = min(ATR_PERIOD, len(ranges))
    return sum(ranges[-period:]) / period


def _pole_patterns(
    candles: Sequence[Candle],
    sequence: list[Swing],
    tolerance: float,
    index: dict[int, int],
) -> list[ChartPattern]:
    atr = _atr(candles)
    if atr <= 0:
        return []
    found: list[ChartPattern] = []
    for position in range(len(sequence) - 1):
        origin, pole_end = sequence[position], sequence[position + 1]
        if origin.kind not in ("low", "high") or pole_end.kind == origin.kind:
            continue
        origin_position = index.get(origin.open_time_ms)
        end_position = index.get(pole_end.open_time_ms)
        if origin_position is None or end_position is None:
            continue
        pole_bars = end_position - origin_position
        pole_height = abs(pole_end.price - origin.price)
        if pole_bars > POLE_MAX_BARS or pole_height < POLE_ATR * atr:
            continue
        bullish = origin.kind == "low"
        post = sequence[position + 2 :]
        post_highs = [swing for swing in post if swing.kind == "high"]
        post_lows = [swing for swing in post if swing.kind == "low"]
        if len(post_highs) < 2 or len(post_lows) < 2:
            continue
        upper = line_through(post_highs[0], post_highs[-1], index)
        lower = line_through(post_lows[0], post_lows[-1], index)
        if upper is None or lower is None:
            continue
        if not all(
            within(swing.price, value_at(upper, index[swing.open_time_ms]), tolerance)
            for swing in post_highs
        ):
            continue
        if not all(
            within(swing.price, value_at(lower, index[swing.open_time_ms]), tolerance)
            for swing in post_lows
        ):
            continue
        if bullish:
            retracement = (pole_end.price - min(swing.price for swing in post_lows)) / pole_height
        else:
            retracement = (max(swing.price for swing in post_highs) - pole_end.price) / pole_height
        if retracement > MAX_POLE_RETRACEMENT:
            continue
        first_post = index[post[0].open_time_ms]
        last_post = index[post[-1].open_time_ms]
        width_start = value_at(upper, first_post) - value_at(lower, first_post)
        width_end = value_at(upper, last_post) - value_at(lower, last_post)
        # A pennant narrows clearly; a flag's boundaries stay roughly parallel.
        converging = width_end < width_start * 0.8
        name = f"{'bull' if bullish else 'bear'}_{'pennant' if converging else 'flag'}"
        trigger = pole_end.price
        invalidation = origin.price
        direction = "bullish" if bullish else "bearish"
        status, breakout = _lifecycle(
            candles, _usable_from(post[-1]), trigger, invalidation, direction
        )
        target = trigger + pole_height if bullish else trigger - pole_height
        found.append(
            ChartPattern(
                name=name,
                family="continuation",
                direction=direction,
                status=status,
                points=(
                    _point(origin),
                    _point(pole_end),
                    _point(post_highs[0]),
                    _point(post_lows[-1]),
                ),
                trigger=trigger,
                invalidation=invalidation,
                target=target,
                breakout_ms=breakout,
                touches=len(post_highs) + len(post_lows),
            )
        )
    return found
