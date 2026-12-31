"""Volatility cone: where current realized volatility sits in its history.

Realized volatility is measured over rolling windows of a fixed length, so
for every horizon the window's whole history is its own distribution. The
latest reading is ranked against that distribution instead of against an
arbitrary threshold: a 30% annualized volatility means nothing alone, but
"the 92nd percentile of this symbol's 20-bar history" says volatility is
unusually high right now.

The expected move turns the same window's dispersion into a price range:
one standard deviation over the horizon, ``sigma * sqrt(horizon)``. It grows
with the square root of the horizon even when volatility is unchanged, which
is why the price cone widens while the volatility estimate does not.

Volatility is annualized with the interval's bar count (24/7 markets), the
same convention as the risk report, so the numbers are comparable across
intervals. The math is pure, so a fixed window always produces the same rows.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.risk import bars_per_year

MIN_HORIZON = 2
MAX_HORIZON = 200
MAX_HORIZONS = 6
DEFAULT_HORIZONS = (5, 10, 20, 40)

# Percentile bands that label the current reading.
CALM_PERCENTILE = 25.0
ELEVATED_PERCENTILE = 75.0
EXTREME_PERCENTILE = 90.0


@dataclass(frozen=True)
class ConeRow:
    """One horizon's realized-volatility distribution and current rank."""

    horizon: int
    # Rolling windows observed; zero means the history is too short.
    samples: int
    current_vol_pct: float | None
    percentile: float | None
    min_vol_pct: float | None
    median_vol_pct: float | None
    max_vol_pct: float | None
    # One-sigma price move over the horizon in percent.
    expected_move_pct: float | None
    label: str


@dataclass(frozen=True)
class VolatilityConeReport:
    """Every requested horizon in order."""

    bars: int
    returns: int
    horizons: tuple[int, ...]
    rows: tuple[ConeRow, ...]


def checked_horizons(horizons: list[int]) -> tuple[int, ...]:
    """Validate a horizon list; duplicates collapse and order is preserved."""
    unique = list(dict.fromkeys(horizons))
    if not unique:
        raise ValidationError("at least one horizon is required")
    if len(unique) > MAX_HORIZONS:
        raise ValidationError(f"at most {MAX_HORIZONS} horizons are allowed")
    for horizon in unique:
        if not MIN_HORIZON <= horizon <= MAX_HORIZON:
            raise ValidationError(
                f"horizons must be between {MIN_HORIZON} and {MAX_HORIZON}"
            )
    return tuple(unique)


def build(
    candles: list[Candle],
    interval: str,
    horizons: tuple[int, ...] = DEFAULT_HORIZONS,
) -> VolatilityConeReport:
    """Rank current realized volatility per horizon against its own history."""
    returns = _log_returns(candles)
    periods = bars_per_year(interval)
    rows = tuple(_row(returns, horizon, periods) for horizon in horizons)
    return VolatilityConeReport(
        bars=len(candles),
        returns=len(returns),
        horizons=horizons,
        rows=rows,
    )


def _row(returns: list[float], horizon: int, periods: int) -> ConeRow:
    sigmas = _rolling_sigmas(returns, horizon)
    vols = [sigma * math.sqrt(periods) * 100 for sigma in sigmas]
    current_sigma = sigmas[-1] if sigmas else None
    current_vol = vols[-1] if vols else None
    percentile = (
        _percentile_rank(vols, current_vol)
        if current_vol is not None and len(vols) >= 2
        else None
    )
    return ConeRow(
        horizon=horizon,
        samples=len(vols),
        current_vol_pct=current_vol,
        percentile=percentile,
        min_vol_pct=min(vols) if vols else None,
        median_vol_pct=_median(vols) if vols else None,
        max_vol_pct=max(vols) if vols else None,
        expected_move_pct=(
            current_sigma * math.sqrt(horizon) * 100
            if current_sigma is not None
            else None
        ),
        label=_label(percentile),
    )


def _log_returns(candles: list[Candle]) -> list[float]:
    returns: list[float] = []
    for previous, current in itertools.pairwise(candles):
        if previous.close > 0 and current.close > 0:
            returns.append(math.log(current.close / previous.close))
    return returns


def _rolling_sigmas(returns: list[float], horizon: int) -> list[float]:
    """Sample standard deviation of every full window, oldest first."""
    sigmas: list[float] = []
    for end in range(horizon, len(returns) + 1):
        window = returns[end - horizon : end]
        mean = sum(window) / horizon
        variance = sum((value - mean) ** 2 for value in window) / (horizon - 1)
        sigmas.append(math.sqrt(variance))
    return sigmas


def _percentile_rank(values: list[float], current: float) -> float:
    """Share of history strictly below the current value, 0-100.

    Scaling by ``len - 1`` makes the historical minimum read exactly 0 and
    the maximum exactly 100, which is what a percentile gauge should show.
    """
    below = sum(1 for value in values if value < current)
    return min(100.0, below / (len(values) - 1) * 100)


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def _label(percentile: float | None) -> str:
    if percentile is None:
        return "insufficient"
    if percentile < CALM_PERCENTILE:
        return "calm"
    if percentile > EXTREME_PERCENTILE:
        return "extreme"
    if percentile > ELEVATED_PERCENTILE:
        return "elevated"
    return "normal"
