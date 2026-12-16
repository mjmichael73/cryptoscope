"""Forward-return edge of each candlestick pattern.

The pattern detector says where a shape appeared; this module asks whether it
paid. Every hit is measured at fixed forward horizons (1, 3, and 5 bars) as the
close-to-close return from the pattern bar's close, direction-adjusted for
bullish (+1) and bearish (-1) patterns. Neutral patterns have no direction to
adjust for, so their edge is the raw forward return and their win rate is the
up-rate; that is stated in the field semantics rather than guessed.

Hits near the end of the window lack forward bars, so each horizon counts its
own samples and a horizon can be empty while the hit still counts. Rows rank by
the 3-bar edge, with patterns that have no 3-bar samples last.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass

from app.domain import patterns
from app.domain.models import Candle

HORIZONS = (1, 3, 5)

# The horizon the ranking uses.
RANK_HORIZON = 3

_MULTIPLIER = {"bullish": 1.0, "bearish": -1.0, "neutral": 1.0}


@dataclass(frozen=True)
class HorizonStats:
    """One pattern's forward performance at one horizon."""

    horizon: int
    samples: int
    mean_return_pct: float | None
    edge_pct: float | None
    win_rate_pct: float | None


@dataclass(frozen=True)
class PatternEdge:
    """One pattern's hits and per-horizon statistics."""

    pattern: str
    direction: str
    hits: int
    horizons: tuple[HorizonStats, ...]

    def edge_at(self, horizon: int) -> float | None:
        for row in self.horizons:
            if row.horizon == horizon:
                return row.edge_pct
        return None


@dataclass(frozen=True)
class PatternStatsReport:
    """Every detected pattern, ranked, plus the window summary."""

    bars: int
    hits: int
    horizons: tuple[int, ...]
    rows: tuple[PatternEdge, ...]


def build(candles: list[Candle]) -> PatternStatsReport:
    """Measure forward returns after every pattern hit and rank the patterns."""
    index_by_open = {candle.open_time_ms: index for index, candle in enumerate(candles)}
    hits = patterns.detect(candles)

    # pattern name -> direction, forward returns by horizon
    grouped: dict[str, tuple[str, dict[int, list[float]]]] = {}
    for hit in hits:
        index = index_by_open.get(hit.open_time_ms)
        if index is None or candles[index].close <= 0:
            continue
        direction, by_horizon = grouped.setdefault(
            hit.pattern, (hit.direction, {horizon: [] for horizon in HORIZONS})
        )
        for horizon in HORIZONS:
            target = index + horizon
            if target >= len(candles):
                continue
            ret = (candles[target].close - candles[index].close) / candles[index].close
            by_horizon[horizon].append(ret * 100.0)

    rows = [
        PatternEdge(
            pattern=name,
            direction=direction,
            hits=sum(1 for hit in hits if hit.pattern == name),
            horizons=tuple(
                _horizon_stats(horizon, direction, by_horizon[horizon])
                for horizon in HORIZONS
            ),
        )
        for name, (direction, by_horizon) in grouped.items()
    ]

    def rank_key(row: PatternEdge) -> tuple[bool, float, str]:
        edge = row.edge_at(RANK_HORIZON)
        return (edge is None, -(edge or 0.0), row.pattern)

    return PatternStatsReport(
        bars=len(candles),
        hits=len(hits),
        horizons=HORIZONS,
        rows=tuple(sorted(rows, key=rank_key)),
    )


def _horizon_stats(
    horizon: int, direction: str, returns: list[float]
) -> HorizonStats:
    if not returns:
        return HorizonStats(horizon, 0, None, None, None)
    multiplier = _MULTIPLIER[direction]
    adjusted = [value * multiplier for value in returns]
    return HorizonStats(
        horizon=horizon,
        samples=len(returns),
        mean_return_pct=statistics.fmean(returns),
        edge_pct=statistics.fmean(adjusted),
        win_rate_pct=sum(1 for value in adjusted if value > 0) / len(adjusted) * 100.0,
    )
