"""Kalman trend filter: a local linear trend with honest uncertainty.

A fixed-span moving average lags a trend and flattens a turn by exactly the
span it averages. A Kalman filter instead carries a two-state model per bar -
``[level, slope]`` - and updates it with each close, weighting new evidence by
how uncertain the model currently is. The reported bands are the filter's own
one-standard-deviation interval for the next observation, so they widen when
the data is noisy or the trend turns and shrink when the estimate settles.

The model is the standard local linear trend::

    level[t+1] = level[t] + slope[t] + noise
    slope[t+1] = slope[t] + noise
    close[t]   = level[t] + noise

Observation noise is estimated from the first differences of the window
(half their variance, since a difference carries both bars' noise), and the
process noise is that estimate scaled by ``responsiveness``: larger values
trust the newest price more and react faster.

The math is pure, so a fixed window always produces the same filter.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle

DEFAULT_RESPONSIVENESS = 1.0
MIN_RESPONSIVENESS = 0.05
MAX_RESPONSIVENESS = 20.0

# Slope noise per unit of observation noise. Small enough that a flat series
# does not invent a trend, large enough that a real turn is followed.
_PROCESS_SCALE = 0.01

# A slope is called directional only when it clears this many of its own
# standard deviations; below that it is indistinguishable from zero.
TREND_Z = 1.0

# The observation-noise floor keeps a perfectly smooth window (zero first
# differences) numerically well behaved instead of dividing by zero.
_NOISE_FLOOR = 1e-6


@dataclass(frozen=True)
class KalmanPoint:
    """The filtered state after one close."""

    open_time_ms: int
    level: float
    slope: float
    # One standard deviation of the next observation (state plus noise).
    sigma: float
    # Slope-based label for this bar: "up", "down", or "flat".
    trend: str


@dataclass(frozen=True)
class KalmanReport:
    """The filtered window with the parameters that produced it."""

    bars: int
    responsiveness: float
    measurement_std: float
    process_noise: float
    final_level: float
    final_slope: float
    # Final slope as a percentage of the final level, per bar.
    final_slope_pct: float
    slope_std: float
    trend: str
    up_bars: int
    down_bars: int
    flat_bars: int
    points: tuple[KalmanPoint, ...]


def checked_responsiveness(responsiveness: float) -> float:
    """Reject a tuning value outside its supported range."""
    if not MIN_RESPONSIVENESS <= responsiveness <= MAX_RESPONSIVENESS:
        raise ValidationError(
            f"responsiveness must be between {MIN_RESPONSIVENESS:g} "
            f"and {MAX_RESPONSIVENESS:g}"
        )
    return responsiveness


def _classify(slope: float, slope_std: float) -> str:
    if slope > TREND_Z * slope_std:
        return "up"
    if slope < -TREND_Z * slope_std:
        return "down"
    return "flat"


def _empty(responsiveness: float) -> KalmanReport:
    return KalmanReport(
        bars=0,
        responsiveness=responsiveness,
        measurement_std=0.0,
        process_noise=0.0,
        final_level=0.0,
        final_slope=0.0,
        final_slope_pct=0.0,
        slope_std=0.0,
        trend="flat",
        up_bars=0,
        down_bars=0,
        flat_bars=0,
        points=(),
    )


def build(
    candles: list[Candle], responsiveness: float = DEFAULT_RESPONSIVENESS
) -> KalmanReport:
    """Filter the window's closes and classify each bar's trend."""
    if not candles:
        return _empty(responsiveness)
    checked_responsiveness(responsiveness)
    closes = [candle.close for candle in candles]

    diffs = [closes[index] - closes[index - 1] for index in range(1, len(closes))]
    diff_var = (
        sum(diff * diff for diff in diffs) / len(diffs) if diffs else 0.0
    )
    # A first difference carries the noise of both bars, hence the halving.
    price_scale = max(abs(closes[-1]), abs(closes[0]), 1.0)
    floor = (_NOISE_FLOOR * price_scale) ** 2
    measurement_var = max(diff_var / 2.0, floor)
    process = responsiveness * measurement_var * _PROCESS_SCALE

    # State [level, slope] and its covariance.
    level, slope = closes[0], 0.0
    p00, p01, p11 = measurement_var, 0.0, measurement_var

    points: list[KalmanPoint] = []
    counts = {"up": 0, "down": 0, "flat": 0}
    for candle, close in zip(candles, closes):
        # Predict: level += slope, covariance through F = [[1, 1], [0, 1]].
        level = level + slope
        p00 = p00 + 2.0 * p01 + p11 + process / 3.0
        p01 = p01 + p11 + process / 2.0
        p11 = p11 + process

        # Update with the close; H = [1, 0].
        innovation = close - level
        innovation_var = p00 + measurement_var
        gain_level = p00 / innovation_var
        gain_slope = p01 / innovation_var
        level = level + gain_level * innovation
        slope = slope + gain_slope * innovation
        p00 = (1.0 - gain_level) * p00
        p01 = (1.0 - gain_level) * p01
        p11 = p11 - gain_slope * p01

        slope_std = math.sqrt(max(p11, 0.0))
        trend = _classify(slope, slope_std)
        counts[trend] += 1
        points.append(
            KalmanPoint(
                open_time_ms=candle.open_time_ms,
                level=level,
                slope=slope,
                sigma=math.sqrt(max(p00 + measurement_var, 0.0)),
                trend=trend,
            )
        )

    slope_std = math.sqrt(max(p11, 0.0))
    return KalmanReport(
        bars=len(candles),
        responsiveness=responsiveness,
        measurement_std=math.sqrt(measurement_var),
        process_noise=process,
        final_level=level,
        final_slope=slope,
        final_slope_pct=(slope / level * 100.0) if level else 0.0,
        slope_std=slope_std,
        trend=_classify(slope, slope_std),
        up_bars=counts["up"],
        down_bars=counts["down"],
        flat_bars=counts["flat"],
        points=tuple(points),
    )
