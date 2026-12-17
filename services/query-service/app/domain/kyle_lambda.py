"""Kyle's lambda: how many basis points does one unit of net flow buy?

Kyle's model prices a market maker's adverse-selection cost as the slope of
return on signed order flow: ``r = mu + lambda * q + e``. With taker-buy volume
recorded per bar, the signed flow is ``buy - sell`` and lambda is the price
impact of one unit of it. Flow is normalized by the window's mean bar volume,
so lambda reads as basis points per average bar of net buying.

Lambda alone is not a verdict: its t-statistic says whether the slope is
distinguishable from noise, and R² says how much of the window's returns the
flow explains. Bars without a stored taker split count as all taker sell, which
the buy share exposes rather than hides.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle

# A slope needs enough pairs to mean anything.
MIN_RETURNS = 30

# R² bands: how much of the return variance the flow explains.
FLOW_DRIVEN_BAND = 0.3
MIXED_BAND = 0.1


@dataclass(frozen=True)
class ImpactPoint:
    """One bar's return paired with its normalized signed flow."""

    open_time_ms: int
    return_bps: float
    flow: float


@dataclass(frozen=True)
class KyleLambdaReport:
    bars: int
    returns: int
    skipped: int
    mean_volume: float
    buy_share: float
    lambda_bps: float
    intercept_bps: float
    stderr: float
    t_stat: float
    r_squared: float
    # Basis points of return a one-standard-deviation flow burst buys.
    impact_1sigma_bps: float
    impact_label: str
    points: tuple[ImpactPoint, ...]


def impact_label(r_squared: float) -> str:
    """Name how much of the returns the flow explains."""
    if r_squared >= FLOW_DRIVEN_BAND:
        return "flow-driven"
    if r_squared >= MIXED_BAND:
        return "mixed"
    return "noise-dominated"


def _empty(bars: int, skipped: int) -> KyleLambdaReport:
    return KyleLambdaReport(
        bars=bars,
        returns=0,
        skipped=skipped,
        mean_volume=0.0,
        buy_share=0.0,
        lambda_bps=0.0,
        intercept_bps=0.0,
        stderr=0.0,
        t_stat=0.0,
        r_squared=0.0,
        impact_1sigma_bps=0.0,
        impact_label="noise-dominated",
        points=(),
    )


def build(candles: list[Candle]) -> KyleLambdaReport:
    """Regress bar returns on normalized signed taker flow."""
    points: list[ImpactPoint] = []
    skipped = 0
    total_buy = 0.0
    total_volume = 0.0
    active_bars = 0
    previous: Candle | None = None
    for candle in candles:
        volume = candle.volume if candle.volume > 0 else 0.0
        if volume > 0:
            active_bars += 1
        buy = min(max(candle.buy_volume, 0.0), volume)
        total_buy += buy
        total_volume += volume
        if (
            previous is not None
            and previous.close > 0
            and candle.close > 0
            and volume > 0
        ):
            points.append(
                ImpactPoint(
                    open_time_ms=candle.open_time_ms,
                    return_bps=10_000 * math.log(candle.close / previous.close),
                    flow=2.0 * buy - volume,
                )
            )
        elif previous is not None:
            skipped += 1
        previous = candle

    if len(points) < MIN_RETURNS:
        raise ValidationError(
            f"at least {MIN_RETURNS} returns are required, got {len(points)}"
        )

    mean_volume = total_volume / max(active_bars, 1)
    normalized = [
        ImpactPoint(
            open_time_ms=point.open_time_ms,
            return_bps=point.return_bps,
            flow=point.flow / mean_volume if mean_volume > 0 else 0.0,
        )
        for point in points
    ]

    xs = [point.flow for point in normalized]
    ys = [point.return_bps for point in normalized]
    n = len(xs)
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    sxx = sum((x - mean_x) ** 2 for x in xs)
    if sxx <= 0:
        raise ValidationError("signed flow has no variance in this window")
    sxy = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    lam = sxy / sxx
    intercept = mean_y - lam * mean_x
    residuals = [y - intercept - lam * x for x, y in zip(xs, ys)]
    rss = sum(residual * residual for residual in residuals)
    tss = sum((y - mean_y) ** 2 for y in ys)
    r_squared = 1.0 - rss / tss if tss > 0 else 0.0
    sigma2 = rss / (n - 2)
    stderr = (sigma2 / sxx) ** 0.5
    t_stat = lam / stderr if stderr > 0 else 0.0
    flow_sigma = (sxx / n) ** 0.5

    return KyleLambdaReport(
        bars=len(candles),
        returns=n,
        skipped=skipped,
        mean_volume=mean_volume,
        buy_share=total_buy / total_volume if total_volume > 0 else 0.0,
        lambda_bps=lam,
        intercept_bps=intercept,
        stderr=stderr,
        t_stat=t_stat,
        r_squared=r_squared,
        impact_1sigma_bps=lam * flow_sigma,
        impact_label=impact_label(r_squared),
        points=tuple(normalized),
    )
