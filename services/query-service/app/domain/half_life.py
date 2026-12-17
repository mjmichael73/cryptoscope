"""Mean-reversion half-life: how fast does a price move decay?

Log prices are fit to an Ornstein-Uhlenbeck process, the continuous-time
mean-reverting walk: ``dx = theta * (mu - x) dt + sigma dW``. Discretized per
bar it is an AR(1) on log closes, ``x[t] = c + phi * x[t-1] + e``, with
``phi = exp(-theta)``. The half-life ``ln(2) / theta`` is how many bars a
deviation needs to lose half its size, and the stationary spread
``sigma / sqrt(1 - phi^2)`` turns the latest price into a z-score: how stretched
this move is relative to the process's own distribution.

``phi`` at or above one means there is no reversion to halve - the window is a
random walk (band around one) or trending (above the band) - so the half-life is
null rather than a huge fabricated number.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle

# Paired observations needed before the fit means anything.
MIN_POINTS = 30

# phi within this distance of one is a random walk; outside it the window
# mean-reverts (below) or trends (above).
RANDOM_WALK_BAND = 0.02

# The band the frontend draws around the long-run price, in stationary sigmas.
BAND_SIGMAS = 2.0


@dataclass(frozen=True)
class HalfLifePoint:
    """One close's stretch against the fitted process."""

    open_time_ms: int
    z_score: float


@dataclass(frozen=True)
class HalfLifeReport:
    bars: int
    prices: int
    skipped: int
    phi: float
    theta: float
    # Bars a deviation needs to lose half its size; null when phi >= 1.
    half_life: float | None
    long_run_price: float
    sigma: float
    stationary_sigma: float
    z_score: float
    band_lower: float
    band_upper: float
    label: str
    points: tuple[HalfLifePoint, ...]


def classify(phi: float) -> str:
    """Name the window from its AR(1) coefficient."""
    if phi >= 1.0 + RANDOM_WALK_BAND:
        return "trending"
    if phi <= 1.0 - RANDOM_WALK_BAND:
        return "mean_reverting"
    return "random_walk"


def build(candles: list[Candle]) -> HalfLifeReport:
    """Fit an Ornstein-Uhlenbeck process to the window's log closes."""
    closes: list[tuple[int, float]] = []
    skipped = 0
    for candle in candles:
        if candle.close > 0 and math.isfinite(candle.close):
            closes.append((candle.open_time_ms, math.log(candle.close)))
        else:
            skipped += 1

    if len(closes) < MIN_POINTS + 1:
        raise ValidationError(
            f"at least {MIN_POINTS} price pairs are required, got {max(len(closes) - 1, 0)}"
        )

    previous = [value for _, value in closes[:-1]]
    current = [value for _, value in closes[1:]]
    n = len(previous)
    mean_prev = sum(previous) / n
    mean_cur = sum(current) / n
    sxx = sum((value - mean_prev) ** 2 for value in previous)
    if sxx <= 0:
        raise ValidationError("close prices have no variance in this window")
    sxy = sum((p - mean_prev) * (c - mean_cur) for p, c in zip(previous, current))
    phi = sxy / sxx
    intercept = mean_cur - phi * mean_prev
    residuals = [c - intercept - phi * p for p, c in zip(previous, current)]
    rss = sum(residual * residual for residual in residuals)
    sigma = (rss / (n - 2)) ** 0.5 if n > 2 else 0.0

    theta = -math.log(phi) if phi > 0 else 0.0
    half_life = math.log(2) / theta if 0 < phi < 1 and theta > 0 else None
    if phi < 1:
        mu = intercept / (1 - phi)
        stationary_sigma = sigma / math.sqrt(1 - phi * phi)
    else:
        # No stationary distribution when phi >= 1: fall back to the sample
        # level so the z-score is a plain deviation in innovation units.
        mu = mean_cur
        stationary_sigma = sigma
    latest = closes[-1][1]
    z_score = (latest - mu) / stationary_sigma if stationary_sigma > 0 else 0.0
    band = BAND_SIGMAS * stationary_sigma

    return HalfLifeReport(
        bars=len(candles),
        prices=len(closes),
        skipped=skipped,
        phi=phi,
        theta=theta,
        half_life=half_life,
        long_run_price=math.exp(mu),
        sigma=sigma,
        stationary_sigma=stationary_sigma,
        z_score=z_score,
        band_lower=math.exp(mu - band),
        band_upper=math.exp(mu + band),
        label=classify(phi),
        points=tuple(
            HalfLifePoint(
                open_time_ms=ts_ms,
                z_score=(value - mu) / stationary_sigma
                if stationary_sigma > 0
                else 0.0,
            )
            for ts_ms, value in closes
        ),
    )
