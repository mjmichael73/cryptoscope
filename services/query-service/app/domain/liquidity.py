"""Effective bid-ask spread estimated from OHLC bars.

The store has no quotes, so the spread a trader actually pays is inferred
from bar geometry. Two classic estimators are combined:

- Corwin-Schultz: two consecutive bars are treated as if each was drawn
  from the same underlying value. The high-low range of each bar bounds the
  true range, and the overlap of the pair bounds it better, so the excess
  range is attributable to the bounce between bid and ask. The estimator is
  per-bar and can come out negative from noise; those are clamped to zero,
  which is the suggested treatment.
- Roll: market orders alternating between bid and ask make price changes
  negatively autocorrelated, and the spread is twice the square root of the
  negated first-order covariance. When the covariance is not negative the
  estimator has no answer rather than a zero.

A bar with no range (high == low) carries no spread information and is
skipped, so a constant price reports no estimate at all instead of a
misleading zero. The math is pure, so a fixed window always produces the same
report.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

from app.domain.models import Candle

# Below the first threshold a market is cheap to cross, above the second it
# is expensive. Values are typical for liquid crypto majors on short bars.
TIGHT_BPS = 5.0
WIDE_BPS = 20.0

# The per-bar series is capped so one huge window cannot bloat the response;
# the summary always uses every sample.
MAX_POINTS = 500


@dataclass(frozen=True)
class SpreadPoint:
    """One bar's Corwin-Schultz estimate in basis points."""

    open_time_ms: int
    corwin_schultz_bps: float


@dataclass(frozen=True)
class LiquidityReport:
    """Spread distribution and the grade it implies."""

    bars: int
    samples: int
    mean_bps: float | None
    median_bps: float | None
    p25_bps: float | None
    p75_bps: float | None
    roll_bps: float | None
    grade: str
    points: tuple[SpreadPoint, ...]


def build(candles: list[Candle]) -> LiquidityReport:
    """Estimate the spread from bar ranges and the serial covariance."""
    estimates: list[SpreadPoint] = []
    for index in range(1, len(candles)):
        bps = _corwin_schultz(candles[index - 1], candles[index])
        if bps is not None:
            estimates.append(
                SpreadPoint(open_time_ms=candles[index].open_time_ms, corwin_schultz_bps=bps)
            )

    values = sorted(point.corwin_schultz_bps for point in estimates)
    median = _percentile(values, 0.5)
    return LiquidityReport(
        bars=len(candles),
        samples=len(values),
        mean_bps=sum(values) / len(values) if values else None,
        median_bps=median,
        p25_bps=_percentile(values, 0.25),
        p75_bps=_percentile(values, 0.75),
        roll_bps=_roll(candles),
        grade=_grade(median),
        points=tuple(estimates[-MAX_POINTS:]),
    )


def _corwin_schultz(first: Candle, second: Candle) -> float | None:
    """Relative spread of one bar pair in basis points, or None."""
    if first.high <= first.low or second.high <= second.low:
        return None
    if first.low <= 0 or second.low <= 0:
        return None

    high_low_1 = math.log(first.high / first.low)
    high_low_2 = math.log(second.high / second.low)
    beta = high_low_1**2 + high_low_2**2
    gamma = math.log(
        max(first.high, second.high) / min(first.low, second.low)
    ) ** 2

    denominator = 3 - 2 * math.sqrt(2)
    alpha = (
        (math.sqrt(2 * beta) - math.sqrt(beta)) / denominator
        - math.sqrt(gamma / denominator)
    )
    spread = 2 * (math.exp(alpha) - 1) / (1 + math.exp(alpha))
    return max(0.0, spread) * 10_000


def _roll(candles: list[Candle]) -> float | None:
    """Roll's spread in basis points from the first-order covariance."""
    changes = [
        current.close - previous.close
        for previous, current in itertools.pairwise(candles)
    ]
    if len(changes) < 3:
        return None
    pairs = list(zip(changes[1:], changes[:-1]))
    mean = sum(changes) / len(changes)
    covariance = (
        sum((a - mean) * (b - mean) for a, b in pairs) / len(pairs)
    )
    if covariance >= 0:
        return None
    closes = [candle.close for candle in candles if candle.close > 0]
    if not closes:
        return None
    price = sum(closes) / len(closes)
    return 2 * math.sqrt(-covariance) / price * 10_000


def _percentile(sorted_values: list[float], quantile: float) -> float | None:
    """Linear-interpolated percentile of an already sorted list."""
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = quantile * (len(sorted_values) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    weight = position - lower
    return sorted_values[lower] * (1 - weight) + sorted_values[upper] * weight


def _grade(median_bps: float | None) -> str:
    if median_bps is None:
        return "unknown"
    if median_bps <= TIGHT_BPS:
        return "tight"
    if median_bps >= WIDE_BPS:
        return "wide"
    return "normal"
