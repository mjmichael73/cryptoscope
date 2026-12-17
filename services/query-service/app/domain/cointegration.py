"""Cointegration pairs scan: do two series share a stationary spread?

Correlation says two series move together; cointegration says the *gap*
between them comes back. Regress leg A on leg B, form the residual spread
``A - hedge * B - intercept``, and test whether that spread reverts: an
augmented Dickey-Fuller regression on the spread gives a t-statistic, and a
strongly negative one rejects the unit root. Two independent random walks can
correlate by accident, but their spread usually drifts away and the test says
so - which is exactly the difference between "they look related" and "the gap
is tradable".

The half-life comes from an AR(1) fit of the spread: how many bars until half
of a deviation is expected to be gone. The z-score of the newest spread
against its own window turns that into an entry signal: a rich spread is a
short-the-spread candidate, a cheap one a long-the-spread candidate.

Legs are aligned on candle open time; a timestamp present in only one series
is skipped, never interpolated. The math is pure and deterministic.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle

# Enough aligned bars for the ADF regression to mean anything.
MIN_ALIGNED_BARS = 30

# Entry band on the spread z-score.
Z_ENTRY = 2.0

# Engle-Granger critical values for two variables, no constant, large sample.
# The residual is already centered by the regression's intercept, so the
# standard ADF table would be too generous; these are the pair-test values.
ADF_CRITICAL_5 = -3.34
ADF_CRITICAL_10 = -3.04

_EPSILON = 1e-12


@dataclass(frozen=True)
class CointegrationReport:
    """The pair fit and the trading signal it implies."""

    # Candle timestamps present in both legs.
    bars: int
    # Candle timestamps dropped because the other leg lacked them.
    skipped: int
    hedge_ratio: float
    intercept: float
    adf_stat: float
    adf_critical_5: float
    adf_critical_10: float
    stationary: bool
    half_life: float | None
    spread_mean: float
    spread_std: float
    z_score: float
    signal: str


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def _aligned(
    leg_a: list[Candle], leg_b: list[Candle]
) -> tuple[list[int], list[float], list[float]]:
    by_time_b = {candle.open_time_ms: candle.close for candle in leg_b}
    times: list[int] = []
    closes_a: list[float] = []
    closes_b: list[float] = []
    for candle in leg_a:
        other = by_time_b.get(candle.open_time_ms)
        if other is None:
            continue
        times.append(candle.open_time_ms)
        closes_a.append(candle.close)
        closes_b.append(other)
    return times, closes_a, closes_b


def _adf_stat(spread: list[float]) -> float:
    """t-statistic of the lagged level in ``dS = gamma*S[-1] + delta*dS[-1]``."""
    levels = spread[1:-1]
    deltas = [spread[index + 1] - spread[index] for index in range(1, len(spread) - 1)]
    previous_deltas = [
        spread[index] - spread[index - 1] for index in range(1, len(spread) - 1)
    ]
    if len(levels) < 10:
        return 0.0

    # 2x2 normal equations for the two regressors.
    s11 = sum(value * value for value in levels)
    s12 = sum(level * delta for level, delta in zip(levels, previous_deltas))
    s22 = sum(value * value for value in previous_deltas)
    t1 = sum(level * delta for level, delta in zip(levels, deltas))
    t2 = sum(delta * prior for delta, prior in zip(deltas, previous_deltas))

    det = s11 * s22 - s12 * s12
    if abs(det) < _EPSILON:
        return 0.0
    inv11 = s22 / det
    inv12 = -s12 / det
    inv22 = s11 / det
    gamma = inv11 * t1 + inv12 * t2

    residuals = [
        delta - gamma * level - (inv12 * t1 + inv22 * t2) * prior
        for level, delta, prior in zip(levels, deltas, previous_deltas)
    ]
    dof = len(levels) - 2
    if dof <= 0:
        return 0.0
    sigma2 = sum(value * value for value in residuals) / dof
    variance = sigma2 * inv11
    if variance <= _EPSILON:
        return 0.0
    return gamma / math.sqrt(variance)


def _half_life(spread: list[float]) -> float | None:
    """Bars for half of a spread deviation to revert, from an AR(1) fit."""
    levels = spread[:-1]
    deltas = [spread[index + 1] - spread[index] for index in range(len(spread) - 1)]
    denominator = sum(value * value for value in levels)
    if denominator <= _EPSILON:
        return None
    slope = sum(level * delta for level, delta in zip(levels, deltas)) / denominator
    if not -1.0 < slope < 0.0:
        return None
    return -math.log(2.0) / math.log(1.0 + slope)


def _empty(
    bars: int, skipped: int, hedge_ratio: float, intercept: float
) -> CointegrationReport:
    return CointegrationReport(
        bars=bars,
        skipped=skipped,
        hedge_ratio=hedge_ratio,
        intercept=intercept,
        adf_stat=0.0,
        adf_critical_5=ADF_CRITICAL_5,
        adf_critical_10=ADF_CRITICAL_10,
        stationary=True,
        half_life=0.0,
        spread_mean=0.0,
        spread_std=0.0,
        z_score=0.0,
        signal="neutral",
    )


def build(leg_a: list[Candle], leg_b: list[Candle]) -> CointegrationReport:
    """Fit the hedge ratio and test the residual spread for stationarity."""
    _, closes_a, closes_b = _aligned(leg_a, leg_b)
    bars = len(closes_a)
    skipped = len(leg_a) + len(leg_b) - 2 * bars
    if bars < MIN_ALIGNED_BARS:
        raise ValidationError(
            f"at least {MIN_ALIGNED_BARS} aligned bars are required, got {bars}"
        )

    mean_a = _mean(closes_a)
    mean_b = _mean(closes_b)
    var_b = sum((value - mean_b) ** 2 for value in closes_b) / bars
    covariance = (
        sum(
            (value_a - mean_a) * (value_b - mean_b)
            for value_a, value_b in zip(closes_a, closes_b)
        )
        / bars
    )
    hedge_ratio = covariance / var_b if var_b > _EPSILON else 0.0
    intercept = mean_a - hedge_ratio * mean_b

    spread = [
        value_a - hedge_ratio * value_b - intercept
        for value_a, value_b in zip(closes_a, closes_b)
    ]
    spread_mean = _mean(spread)
    spread_std = math.sqrt(
        sum((value - spread_mean) ** 2 for value in spread) / bars
    )
    if spread_std <= _EPSILON:
        return _empty(bars, skipped, hedge_ratio, intercept)

    adf_stat = _adf_stat(spread)
    z_score = (spread[-1] - spread_mean) / spread_std
    if z_score >= Z_ENTRY:
        signal = "short-spread"
    elif z_score <= -Z_ENTRY:
        signal = "long-spread"
    else:
        signal = "neutral"
    return CointegrationReport(
        bars=bars,
        skipped=skipped,
        hedge_ratio=hedge_ratio,
        intercept=intercept,
        adf_stat=adf_stat,
        adf_critical_5=ADF_CRITICAL_5,
        adf_critical_10=ADF_CRITICAL_10,
        stationary=adf_stat < ADF_CRITICAL_5,
        half_life=_half_life(spread),
        spread_mean=spread_mean,
        spread_std=spread_std,
        z_score=z_score,
        signal=signal,
    )
