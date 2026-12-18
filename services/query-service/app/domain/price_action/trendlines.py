"""Support/resistance line fitting and parallel channels.

A trendline is only worth drawing when price respected it: the line must run
through at least two same-kind swings over a minimum span, no candle between
the anchors may violate it by more than tolerance, and more touches rank it
higher. The channel line is the parallel through the opposite extreme, so it
bounds the range the primary line was tested against.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.domain.models import Candle
from app.domain.price_action.chart_patterns import checked_tolerance
from app.domain.price_action.geometry import (
    Line,
    line_through,
    value_at,
    within,
)
from app.domain.price_action.models import PatternPoint, Swing, Trendline

MIN_SPAN_BARS = 5


def fit(
    candles: Sequence[Candle],
    swing_sequence: Sequence[Swing],
    tolerance_pct: float = 0.5,
) -> tuple[Trendline, ...]:
    """The best support and resistance lines for one window."""
    tolerance = checked_tolerance(tolerance_pct)
    if not candles or len(swing_sequence) < 2:
        return ()
    index = {candle.open_time_ms: position for position, candle in enumerate(candles)}
    found: list[Trendline] = []

    for pivot_kind, line_kind in (("low", "support"), ("high", "resistance")):
        pivots = [
            swing
            for swing in swing_sequence
            if swing.kind == pivot_kind and swing.open_time_ms in index
        ]
        best: tuple[Swing, Swing, Line, int, int] | None = None
        best_rank: tuple[int, int] | None = None
        for first_at in range(len(pivots)):
            for last_at in range(first_at + 1, len(pivots)):
                first, last = pivots[first_at], pivots[last_at]
                line = line_through(first, last, index)
                if line is None:
                    continue
                start, end = index[first.open_time_ms], index[last.open_time_ms]
                if end - start < MIN_SPAN_BARS:
                    continue
                if not _valid(candles, line, start, end, line_kind, tolerance):
                    continue
                touches = sum(
                    1
                    for pivot in pivots
                    if within(pivot.price, value_at(line, index[pivot.open_time_ms]), tolerance)
                )
                rank = (touches, end - start)
                if best_rank is None or rank > best_rank:
                    best_rank = rank
                    best = (first, last, line, touches, end)
        if best is None:
            continue

        first, last, line, touches, end = best
        # The line is only knowable once its last anchor is confirmed, so a
        # close before that is not a break of this line.
        first_usable = next(
            (
                position
                for position, candle in enumerate(candles)
                if candle.open_time_ms >= max(last.open_time_ms, last.confirmed_at_ms)
            ),
            end,
        )
        broken, broken_at = _broken(
            candles, line, max(end, first_usable), line_kind, tolerance
        )
        offset = _channel_offset(candles, line, index[first.open_time_ms], end, line_kind)
        found.append(
            Trendline(
                kind=line_kind,
                slope_per_bar=line[0],
                start_ms=first.open_time_ms,
                end_ms=last.open_time_ms,
                points=(
                    PatternPoint(first.open_time_ms, first.price),
                    PatternPoint(last.open_time_ms, last.price),
                ),
                touches=touches,
                broken=broken,
                broken_at_ms=broken_at,
                channel_offset=offset,
                channel_points=(
                    PatternPoint(first.open_time_ms, value_at(line, index[first.open_time_ms]) + offset),
                    PatternPoint(last.open_time_ms, value_at(line, end) + offset),
                ),
            )
        )
    return tuple(found)


def _valid(
    candles: Sequence[Candle],
    line: Line,
    start: int,
    end: int,
    kind: str,
    tolerance: float,
) -> bool:
    """No candle between the anchors may trade through the line."""
    for position in range(start, end + 1):
        candle = candles[position]
        value = value_at(line, position)
        band = abs(value) * tolerance / 100.0
        if kind == "support" and candle.low < value - band:
            return False
        if kind == "resistance" and candle.high > value + band:
            return False
    return True


def _broken(
    candles: Sequence[Candle],
    line: Line,
    end: int,
    kind: str,
    tolerance: float,
) -> tuple[bool, int | None]:
    for position in range(end + 1, len(candles)):
        candle = candles[position]
        value = value_at(line, position)
        band = abs(value) * tolerance / 100.0
        if kind == "support" and candle.close < value - band:
            return True, candle.open_time_ms
        if kind == "resistance" and candle.close > value + band:
            return True, candle.open_time_ms
    return False, None


def _channel_offset(
    candles: Sequence[Candle],
    line: Line,
    start: int,
    end: int,
    kind: str,
) -> float:
    distances = []
    for position in range(start, end + 1):
        candle = candles[position]
        value = value_at(line, position)
        distances.append(candle.high - value if kind == "support" else value - candle.low)
    return max(distances) if distances else 0.0
