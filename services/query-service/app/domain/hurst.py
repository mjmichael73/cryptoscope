"""Hurst exponent: does the series trend or mean-revert?

Rescaled-range analysis measures how fast the range of a mean-adjusted
series grows with the window size. For each lag the log returns are split
into non-overlapping chunks; each chunk contributes the ratio of its
cumulative-deviation range to its own standard deviation, and the mean ratio
is regressed on the lag in log space. The slope of that regression is the
Hurst exponent: above 0.5 increments reinforce each other (persistent,
trending), below 0.5 they cancel (anti-persistent, mean-reverting), and near
0.5 the series behaves like a random walk.

The estimate is descriptive, not predictive. A short window or a poor fit is
reported as such instead of being forced into a label, and a flat price
series has no dispersion to rescale, so it reports no estimate at all. The
math is pure, so a fixed window always produces the same report.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle

MIN_LAG = 4
MAX_LAG = 1024
DEFAULT_MIN_LAG = 8
DEFAULT_MAX_LAG = 64

# A lag needs at least this many usable chunks before its R/S mean is trusted.
MIN_CHUNKS = 2

# At least this many usable lags must survive for the regression.
MIN_POINTS = 3

# The lag sequence grows geometrically between the bounds.
LAG_RATIO = 1.4

# Above this the increments reinforce each other; below the lower one they
# cancel. Between the two the series is indistinguishable from a random walk.
TREND_THRESHOLD = 0.55
MEAN_REVERSION_THRESHOLD = 0.45


@dataclass(frozen=True)
class RsPoint:
    """One lag's mean rescaled range, the evidence behind the fit."""

    lag: int
    # Chunks that had non-zero dispersion and contributed to the mean.
    chunks: int
    mean_rs: float


@dataclass(frozen=True)
class HurstReport:
    """The estimate, its label, and the points it was fitted from."""

    bars: int
    returns: int
    min_lag: int
    max_lag: int
    hurst: float | None
    classification: str
    r_squared: float | None
    points: tuple[RsPoint, ...]


def checked_lags(min_lag: int, max_lag: int) -> tuple[int, int]:
    """Reject lag bounds that could not produce a meaningful fit."""
    if min_lag < MIN_LAG or max_lag > MAX_LAG:
        raise ValidationError(f"lags must be between {MIN_LAG} and {MAX_LAG}")
    if max_lag < min_lag * 2:
        raise ValidationError("max_lag must be at least twice min_lag")
    return min_lag, max_lag


def build(
    candles: list[Candle],
    min_lag: int = DEFAULT_MIN_LAG,
    max_lag: int = DEFAULT_MAX_LAG,
) -> HurstReport:
    """Estimate the Hurst exponent of one candle window by R/S analysis."""
    returns = _log_returns(candles)
    points = tuple(
        point
        for lag in _lags(min_lag, max_lag)
        if (point := _rs_point(returns, lag)) is not None
    )
    hurst, r_squared = _fit(points)
    return HurstReport(
        bars=len(candles),
        returns=len(returns),
        min_lag=min_lag,
        max_lag=max_lag,
        hurst=hurst,
        classification=_classify(hurst),
        r_squared=r_squared,
        points=points,
    )


def _log_returns(candles: list[Candle]) -> list[float]:
    returns: list[float] = []
    for previous, current in itertools.pairwise(candles):
        if previous.close > 0 and current.close > 0:
            returns.append(math.log(current.close / previous.close))
    return returns


def _lags(min_lag: int, max_lag: int) -> list[int]:
    """Geometrically spaced lags, always including both bounds."""
    lags: list[int] = []
    lag = min_lag
    while lag <= max_lag:
        if not lags or lag > lags[-1]:
            lags.append(lag)
        lag = max(lag + 1, round(lag * LAG_RATIO))
    if lags[-1] != max_lag:
        lags.append(max_lag)
    return lags


def _rs_point(returns: list[float], lag: int) -> RsPoint | None:
    chunks = len(returns) // lag
    if chunks < MIN_CHUNKS:
        return None
    ratios: list[float] = []
    for index in range(chunks):
        chunk = returns[index * lag : (index + 1) * lag]
        mean = sum(chunk) / len(chunk)
        cumulative = 0.0
        low = 0.0
        high = 0.0
        for value in chunk:
            cumulative += value - mean
            low = min(low, cumulative)
            high = max(high, cumulative)
        spread = math.sqrt(sum((value - mean) ** 2 for value in chunk) / len(chunk))
        if spread > 0:
            ratios.append((high - low) / spread)
    if len(ratios) < MIN_CHUNKS:
        return None
    return RsPoint(
        lag=lag,
        chunks=len(ratios),
        mean_rs=sum(ratios) / len(ratios),
    )


def _fit(points: tuple[RsPoint, ...]) -> tuple[float | None, float | None]:
    """Least-squares slope (the estimate) and R² of log R/S on log lag."""
    if len(points) < MIN_POINTS:
        return None, None
    xs = [math.log(point.lag) for point in points]
    ys = [math.log(point.mean_rs) for point in points]
    x_mean = sum(xs) / len(xs)
    y_mean = sum(ys) / len(ys)
    variance = sum((x - x_mean) ** 2 for x in xs)
    if variance == 0:
        return None, None
    covariance = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys))
    slope = covariance / variance
    intercept = y_mean - slope * x_mean
    residual = sum((y - (intercept + slope * x)) ** 2 for x, y in zip(xs, ys))
    total = sum((y - y_mean) ** 2 for y in ys)
    r_squared = None if total == 0 else max(0.0, min(1.0, 1.0 - residual / total))
    return max(0.0, min(1.0, slope)), r_squared


def _classify(hurst: float | None) -> str:
    if hurst is None:
        return "insufficient"
    if hurst >= TREND_THRESHOLD:
        return "trending"
    if hurst <= MEAN_REVERSION_THRESHOLD:
        return "mean-reverting"
    return "random"
