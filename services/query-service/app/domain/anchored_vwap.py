"""Anchored VWAP with standard-deviation bands.

VWAP is the volume-weighted mean of typical price since an anchor bar. The
running second moment gives the volume-weighted variance, so the bands show how
far price has travelled from the mean in units of its own dispersion: they
collapse onto the line when every bar trades at one price and widen as the
window disagrees about value. The math is pure, so one anchor and one window
always produce the same series.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle

DEFAULT_BANDS = 2
MIN_BANDS = 1
MAX_BANDS = 3


@dataclass(frozen=True)
class AnchoredVwapPoint:
    """One bar's running VWAP, its bands, and the volume behind them."""

    open_time_ms: int
    vwap: float
    # One entry per requested band, from the narrowest to the widest.
    upper: tuple[float, ...]
    lower: tuple[float, ...]
    cumulative_volume: float


@dataclass(frozen=True)
class AnchoredVwapSeries:
    """The effective anchor and every bar from it onward."""

    anchor_ms: int
    bands: int
    points: tuple[AnchoredVwapPoint, ...]


def checked_bands(bands: int) -> int:
    if bands < MIN_BANDS or bands > MAX_BANDS:
        raise ValidationError(f"bands must be between {MIN_BANDS} and {MAX_BANDS}")
    return bands


def build(
    candles: list[Candle],
    anchor_ms: int | None = None,
    bands: int = DEFAULT_BANDS,
) -> AnchoredVwapSeries:
    """Accumulate VWAP and its weighted variance from ``anchor_ms`` onward.

    Bars before the anchor are ignored; an anchor past the last bar yields an
    empty series. Volume weights the mean, so a quiet bar moves the line less
    than a busy one. While every bar so far has zero volume, the mean falls back
    to an unweighted average of typical prices rather than dividing by zero.
    """
    checked_bands(bands)
    selected = [
        candle
        for candle in candles
        if anchor_ms is None or candle.open_time_ms >= anchor_ms
    ]
    if not selected:
        return AnchoredVwapSeries(anchor_ms=anchor_ms or 0, bands=bands, points=())

    weight = 0.0
    weighted_sum = 0.0
    weighted_squares = 0.0
    fallback_count = 0
    fallback_sum = 0.0
    fallback_squares = 0.0
    points: list[AnchoredVwapPoint] = []

    for candle in selected:
        typical = (candle.high + candle.low + candle.close) / 3.0
        if candle.volume > 0:
            weight += candle.volume
            weighted_sum += candle.volume * typical
            weighted_squares += candle.volume * typical * typical
        if weight > 0:
            vwap = weighted_sum / weight
            variance = max(weighted_squares / weight - vwap * vwap, 0.0)
        else:
            fallback_count += 1
            fallback_sum += typical
            fallback_squares += typical * typical
            vwap = fallback_sum / fallback_count
            variance = max(fallback_squares / fallback_count - vwap * vwap, 0.0)

        sigma = math.sqrt(variance)
        points.append(
            AnchoredVwapPoint(
                open_time_ms=candle.open_time_ms,
                vwap=vwap,
                upper=tuple(vwap + step * sigma for step in range(1, bands + 1)),
                lower=tuple(vwap - step * sigma for step in range(1, bands + 1)),
                cumulative_volume=weight,
            )
        )

    return AnchoredVwapSeries(
        anchor_ms=selected[0].open_time_ms,
        bands=bands,
        points=tuple(points),
    )
