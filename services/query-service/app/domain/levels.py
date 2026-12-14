"""Swing-pivot support and resistance levels.

A swing high is a bar whose high beats every high in a symmetric lookback
window; a swing low is the mirror. Pivots are then clustered by price: nearby
ones are the same level touched again. A cluster becomes a level when it has
enough touches, and it is support when it sits at or below the latest close and
resistance when it sits above it. The math is pure so a fixed window produces a
fixed set of levels.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle

DEFAULT_LOOKBACK = 5
MIN_LOOKBACK = 1
MAX_LOOKBACK = 50

DEFAULT_TOLERANCE_PCT = 0.5
MIN_TOLERANCE_PCT = 0.05
MAX_TOLERANCE_PCT = 5.0

DEFAULT_MAX_LEVELS = 8
MAX_LEVELS = 50

DEFAULT_MIN_TOUCHES = 2
MAX_MIN_TOUCHES = 10


@dataclass(frozen=True)
class Pivot:
    """One swing point before clustering."""

    price: float
    open_time_ms: int


@dataclass(frozen=True)
class Level:
    """A clustered support or resistance price."""

    price: float
    # "support" at or below the latest close, "resistance" above it.
    kind: str
    touches: int
    last_touch_ms: int


@dataclass(frozen=True)
class LevelSet:
    """The levels for one window plus the evidence behind them."""

    close: float
    pivot_count: int
    levels: tuple[Level, ...]


def checked_lookback(lookback: int) -> int:
    if lookback < MIN_LOOKBACK or lookback > MAX_LOOKBACK:
        raise ValidationError(
            f"lookback must be between {MIN_LOOKBACK} and {MAX_LOOKBACK}"
        )
    return lookback


def checked_tolerance(tolerance_pct: float) -> float:
    if not MIN_TOLERANCE_PCT <= tolerance_pct <= MAX_TOLERANCE_PCT:
        raise ValidationError(
            f"tolerance_pct must be between {MIN_TOLERANCE_PCT:g} and {MAX_TOLERANCE_PCT:g}"
        )
    return tolerance_pct


def checked_max_levels(max_levels: int) -> int:
    if max_levels < 1 or max_levels > MAX_LEVELS:
        raise ValidationError(f"max_levels must be between 1 and {MAX_LEVELS}")
    return max_levels


def checked_min_touches(min_touches: int) -> int:
    if min_touches < 1 or min_touches > MAX_MIN_TOUCHES:
        raise ValidationError(
            f"min_touches must be between 1 and {MAX_MIN_TOUCHES}"
        )
    return min_touches


def pivots(candles: list[Candle], lookback: int) -> list[Pivot]:
    """Swing highs and lows with a full window on both sides.

    A pivot must be strictly beyond its neighbours, so a flat top produces no
    level instead of one per bar. The first and last ``lookback`` bars can never
    be pivots because they lack a complete window.
    """
    found: list[Pivot] = []
    for index in range(lookback, len(candles) - lookback):
        window = candles[index - lookback : index + lookback + 1]
        candle = candles[index]
        others = window[:lookback] + window[lookback + 1 :]
        if candle.high > max(other.high for other in others):
            found.append(Pivot(price=candle.high, open_time_ms=candle.open_time_ms))
        if candle.low < min(other.low for other in others):
            found.append(Pivot(price=candle.low, open_time_ms=candle.open_time_ms))
    return found


def build(
    candles: list[Candle],
    lookback: int = DEFAULT_LOOKBACK,
    tolerance_pct: float = DEFAULT_TOLERANCE_PCT,
    max_levels: int = DEFAULT_MAX_LEVELS,
    min_touches: int = DEFAULT_MIN_TOUCHES,
) -> LevelSet:
    """Cluster pivots into ranked levels.

    Clusters are grown in price order and a pivot joins the current cluster
    when it is within ``tolerance_pct`` of that cluster's running mean, which
    keeps a chain of nearby pivots from drifting into one wide level. Levels
    rank by touch count and then by how recently they were touched.
    """
    if not candles:
        return LevelSet(close=0.0, pivot_count=0, levels=())

    found = pivots(candles, lookback)
    clusters: list[list[Pivot]] = []
    for pivot in sorted(found, key=lambda p: p.price):
        if clusters and _within(pivot.price, _mean(clusters[-1]), tolerance_pct):
            clusters[-1].append(pivot)
        else:
            clusters.append([pivot])

    close = candles[-1].close
    levels = [
        Level(
            price=_mean(cluster),
            kind="resistance" if _mean(cluster) > close else "support",
            touches=len(cluster),
            last_touch_ms=max(pivot.open_time_ms for pivot in cluster),
        )
        for cluster in clusters
        if len(cluster) >= min_touches
    ]
    levels.sort(key=lambda level: (-level.touches, -level.last_touch_ms))
    return LevelSet(
        close=close,
        pivot_count=len(found),
        levels=tuple(levels[:max_levels]),
    )


def _within(price: float, center: float, tolerance_pct: float) -> bool:
    if center <= 0:
        return False
    return abs(price - center) / center * 100.0 <= tolerance_pct


def _mean(pivots: list[Pivot]) -> float:
    return sum(pivot.price for pivot in pivots) / len(pivots)
