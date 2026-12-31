"""Fibonacci retracement and extension levels from the last confirmed swing.

A swing high is a bar whose high beats a symmetric lookback window; a swing
low is the mirror. Walking the pivots newest-first, the newest pivot and the
most recent earlier pivot of the opposite type define the active leg, so a
fresh high re-anchors the ladder instead of averaging old swings. Retracement
levels sit inside the leg and extension levels sit beyond its end; the current
price is classified into the band between two adjacent retracements. The math
is pure, so a fixed window produces a fixed ladder.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle

DEFAULT_LOOKBACK = 5
MIN_LOOKBACK = 1
MAX_LOOKBACK = 50

# Classic retracement ratios, measured from the end of the leg back toward its
# origin, and extension ratios beyond the end.
RETRACEMENTS = (0.236, 0.382, 0.5, 0.618, 0.786)
EXTENSIONS = (1.272, 1.618)


@dataclass(frozen=True)
class Pivot:
    """One swing point before pairing."""

    # "high" or "low".
    kind: str
    price: float
    open_time_ms: int


@dataclass(frozen=True)
class Leg:
    """The active swing: origin to end, with the range it spans."""

    # "up" when the leg ran from a low to a high, "down" otherwise.
    direction: str
    origin_ms: int
    end_ms: int
    low: float
    high: float
    change_pct: float


@dataclass(frozen=True)
class Level:
    """One rung of the ladder."""

    ratio: float
    label: str
    price: float
    # "retracement" inside the leg, "extension" beyond its end.
    kind: str


@dataclass(frozen=True)
class FibMap:
    """The ladder plus where the latest close sits in it."""

    bars: int
    close: float
    leg: Leg | None
    levels: tuple[Level, ...]
    # Band between two adjacent retracement ratios, or a beyond-leg label.
    current_zone: str | None
    retracement_pct: float | None
    nearest_level: Level | None
    distance_pct: float | None


def checked_lookback(lookback: int) -> int:
    if lookback < MIN_LOOKBACK or lookback > MAX_LOOKBACK:
        raise ValidationError(f"lookback must be between {MIN_LOOKBACK} and {MAX_LOOKBACK}")
    return lookback


def pivots(candles: list[Candle], lookback: int) -> list[Pivot]:
    """Swing highs and lows with a full window on both sides, in time order."""
    found: list[Pivot] = []
    for index in range(lookback, len(candles) - lookback):
        window = candles[index - lookback : index + lookback + 1]
        candle = candles[index]
        others = window[:lookback] + window[lookback + 1 :]
        if candle.high > max(other.high for other in others):
            found.append(Pivot("high", candle.high, candle.open_time_ms))
        if candle.low < min(other.low for other in others):
            found.append(Pivot("low", candle.low, candle.open_time_ms))
    return sorted(found, key=lambda pivot: (pivot.open_time_ms, pivot.kind))


def build(candles: list[Candle], lookback: int = DEFAULT_LOOKBACK) -> FibMap:
    """Anchor the ladder to the newest alternating pivot pair."""
    if not candles:
        return FibMap(0, 0.0, None, (), None, None, None, None)

    close = candles[-1].close
    pair = _latest_alternating_pair(pivots(candles, lookback))
    if pair is None:
        return FibMap(len(candles), close, None, (), None, None, None, None)

    origin, end = pair
    low = min(origin.price, end.price)
    high = max(origin.price, end.price)
    if high <= low:
        return FibMap(len(candles), close, None, (), None, None, None, None)

    direction = "up" if end.price > origin.price else "down"
    leg = Leg(
        direction=direction,
        origin_ms=origin.open_time_ms,
        end_ms=end.open_time_ms,
        low=low,
        high=high,
        change_pct=(end.price - origin.price) / origin.price * 100.0
        if origin.price > 0
        else 0.0,
    )
    levels = tuple(_levels(leg))
    retracement = _retracement_pct(leg, close)
    nearest = (
        min(levels, key=lambda level: (abs(level.price - close), level.ratio))
        if levels
        else None
    )
    return FibMap(
        bars=len(candles),
        close=close,
        leg=leg,
        levels=levels,
        current_zone=_zone(retracement),
        retracement_pct=retracement,
        nearest_level=nearest,
        distance_pct=(
            abs(close - nearest.price) / close * 100.0
            if nearest is not None and close > 0
            else None
        ),
    )


def _latest_alternating_pair(pivots_: list[Pivot]) -> tuple[Pivot, Pivot] | None:
    """The newest pivot and the newest earlier pivot of the other type."""
    if len(pivots_) < 2:
        return None
    newest = pivots_[-1]
    for candidate in reversed(pivots_[:-1]):
        if (
            candidate.kind != newest.kind
            and candidate.open_time_ms < newest.open_time_ms
        ):
            return candidate, newest
    return None


def _levels(leg: Leg) -> list[Level]:
    levels: list[Level] = []
    span = leg.high - leg.low
    for ratio in RETRACEMENTS:
        levels.append(
            Level(
                ratio=ratio,
                label=f"{ratio * 100:g}%",
                price=_retracement_price(leg, ratio, span),
                kind="retracement",
            )
        )
    for ratio in EXTENSIONS:
        levels.append(
            Level(
                ratio=ratio,
                label=f"{ratio * 100:g}%",
                price=_extension_price(leg, ratio, span),
                kind="extension",
            )
        )
    return levels


def _retracement_price(leg: Leg, ratio: float, span: float) -> float:
    if leg.direction == "up":
        return leg.high - ratio * span
    return leg.low + ratio * span


def _extension_price(leg: Leg, ratio: float, span: float) -> float:
    if leg.direction == "up":
        return leg.high + (ratio - 1.0) * span
    return leg.low - (ratio - 1.0) * span


def _retracement_pct(leg: Leg, close: float) -> float | None:
    span = leg.high - leg.low
    if span <= 0:
        return None
    if leg.direction == "up":
        return (leg.high - close) / span * 100.0
    return (close - leg.low) / span * 100.0


def _zone(retracement: float | None) -> str | None:
    if retracement is None:
        return None
    if retracement < 0:
        return "beyond swing"
    if retracement > 100:
        return "beyond origin"
    bounds = (0.0, *[ratio * 100.0 for ratio in RETRACEMENTS], 100.0)
    for lower, upper in itertools.pairwise(bounds):
        if lower <= retracement <= upper:
            return f"{lower:g}% – {upper:g}%"
    return None
