"""Volume profile: where traded volume concentrated across price.

Every candle's volume is spread uniformly over its high-low range, which is the
best reconstruction available from OHLCV bars, then summed into fixed price
bins. The busiest bin is the point of control (POC); the value area is the
contiguous band around it that holds a requested share of the window volume.
The math is pure so a fixed window and bin count always produce the same
profile.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle

DEFAULT_BINS = 48
MIN_BINS = 10
MAX_BINS = 200

DEFAULT_VALUE_AREA = 70.0
MIN_VALUE_AREA = 50.0
MAX_VALUE_AREA = 95.0


@dataclass(frozen=True)
class VolumeBin:
    """One price bucket of the profile."""

    price_low: float
    price_high: float
    volume: float
    buy_volume: float
    sell_volume: float


@dataclass(frozen=True)
class VolumeProfile:
    """A price histogram plus its point of control and value area."""

    bins: tuple[VolumeBin, ...]
    poc: float | None
    value_area_low: float | None
    value_area_high: float | None
    total_volume: float
    buy_volume: float
    sell_volume: float


def checked_bins(bins: int) -> int:
    if bins < MIN_BINS or bins > MAX_BINS:
        raise ValidationError(f"bins must be between {MIN_BINS} and {MAX_BINS}")
    return bins


def checked_value_area(pct: float) -> float:
    if not MIN_VALUE_AREA <= pct <= MAX_VALUE_AREA:
        raise ValidationError(
            f"value_area must be between {MIN_VALUE_AREA:g} and {MAX_VALUE_AREA:g}"
        )
    return pct


def build(
    candles: list[Candle], bins: int = DEFAULT_BINS, value_area: float = DEFAULT_VALUE_AREA
) -> VolumeProfile:
    """Build a volume profile from a window of candles.

    A zero-width window (no candles, or every candle at one price) collapses to
    a single bin. A window with no volume keeps its bins but reports no POC or
    value area, because there is no concentration to point at.
    """
    if not candles:
        return VolumeProfile((), None, None, None, 0.0, 0.0, 0.0)

    low = min(candle.low for candle in candles)
    high = max(candle.high for candle in candles)
    # A flat window has no range to divide; one bin holds everything.
    count = 1 if high <= low else bins
    width = (high - low) / count if count > 1 else 0.0

    volume = [0.0] * count
    buy = [0.0] * count
    for candle in candles:
        _add_candle(candle, low, width, count, volume, buy)

    edges = [low + i * width for i in range(count + 1)]
    if count == 1:
        edges = [low, high]
    rows = tuple(
        VolumeBin(
            price_low=edges[i],
            price_high=edges[i + 1],
            volume=volume[i],
            buy_volume=buy[i],
            sell_volume=volume[i] - buy[i],
        )
        for i in range(count)
    )
    total = sum(volume)
    total_buy = sum(buy)
    poc_index = _poc_index(volume)
    if poc_index is None:
        return VolumeProfile(rows, None, None, None, total, total_buy, total - total_buy)

    low_index, high_index = _value_area(volume, poc_index, total, value_area)
    return VolumeProfile(
        bins=rows,
        poc=(rows[poc_index].price_low + rows[poc_index].price_high) / 2,
        value_area_low=rows[low_index].price_low,
        value_area_high=rows[high_index].price_high,
        total_volume=total,
        buy_volume=total_buy,
        sell_volume=total - total_buy,
    )


def _add_candle(
    candle: Candle,
    low: float,
    width: float,
    count: int,
    volume: list[float],
    buy: list[float],
) -> None:
    """Spread one candle's volume over the bins its range covers."""
    if candle.volume <= 0:
        return
    if count == 1 or candle.high <= candle.low:
        index = 0 if count == 1 else _index(candle.low, low, width, count)
        volume[index] += candle.volume
        buy[index] += candle.buy_volume
        return

    span = candle.high - candle.low
    first = _index(candle.low, low, width, count)
    last = _index(candle.high, low, width, count)
    for index in range(first, last + 1):
        bin_low = low + index * width
        overlap = min(candle.high, bin_low + width) - max(candle.low, bin_low)
        if overlap <= 0:
            continue
        share = overlap / span
        volume[index] += candle.volume * share
        buy[index] += candle.buy_volume * share


def _index(price: float, low: float, width: float, count: int) -> int:
    if width <= 0:
        return 0
    return min(max(int((price - low) / width), 0), count - 1)


def _poc_index(volume: list[float]) -> int | None:
    """The busiest bin, lowest price first on a tie; None when all are empty."""
    best: int | None = None
    for index, value in enumerate(volume):
        if value <= 0:
            continue
        if best is None or value > volume[best]:
            best = index
    return best


def _value_area(
    volume: list[float], poc: int, total: float, pct: float
) -> tuple[int, int]:
    """Expand from the POC into the larger neighbour until ``pct`` is covered.

    Returns the inclusive index range of the contiguous value area. Ties grow
    upward so the result is deterministic.
    """
    target = total * pct / 100.0
    low = high = poc
    covered = volume[poc]
    while covered < target and (low > 0 or high < len(volume) - 1):
        below = volume[low - 1] if low > 0 else -1.0
        above = volume[high + 1] if high < len(volume) - 1 else -1.0
        if above >= below:
            high += 1
            covered += above
        else:
            low -= 1
            covered += below
    return low, high
