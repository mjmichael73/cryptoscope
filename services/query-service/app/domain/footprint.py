"""Per-price-bucket footprint reconstruction.

Raw ticks are archived per second with one aggregated price, the taker split,
and the large prints that arrived with them. Candles are the authoritative
per-interval totals. This module distributes each bar's archived volume over a
shared price grid, then scales every bar so its buckets reconcile exactly with
the candle's ``volume`` and ``buy_volume``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.domain.models import Candle

INTERVAL_MS = {
    "1m": 60_000,
    "5m": 300_000,
    "1h": 3_600_000,
    "1d": 86_400_000,
}


@dataclass(frozen=True)
class TickPrint:
    """One large print embedded in a raw tick."""

    price: float
    size: float
    buy: bool


@dataclass(frozen=True)
class RawTick:
    """One archived second of trades for a symbol."""

    ts_ms: int
    price: float
    volume: float
    buy_volume: float
    prints: list[TickPrint] = field(default_factory=list)


@dataclass(frozen=True)
class FootprintLevel:
    """One price bucket of one bar."""

    price_low: float
    price_high: float
    buy_volume: float
    sell_volume: float

    @property
    def total_volume(self) -> float:
        return self.buy_volume + self.sell_volume

    @property
    def delta(self) -> float:
        return self.buy_volume - self.sell_volume


@dataclass(frozen=True)
class FootprintBar:
    open_time_ms: int
    close: float
    volume: float
    buy_volume: float
    sell_volume: float
    delta: float
    # Delta as a share of volume in [-1, 1]; None for a bar without volume.
    delta_ratio: float | None
    # "bullish" when buyers were absorbed into a flat/down bar, "bearish" when
    # sellers were absorbed into a flat/up bar; None otherwise.
    absorption: str | None
    levels: list[FootprintLevel]


@dataclass(frozen=True)
class FootprintReport:
    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bins: int
    bucket_size: float
    price_low: float
    price_high: float
    bars: list[FootprintBar]
    total_delta: float
    buy_volume: float
    sell_volume: float
    bullish_absorptions: int
    bearish_absorptions: int


def _price_grid(candles: list[Candle], bins: int) -> tuple[float, float, float]:
    """Low edge, high edge, and bucket width spanning the candles' range."""
    low = min(candle.low for candle in candles)
    high = max(candle.high for candle in candles)
    if high <= low:
        # A flat window still needs a nonzero width; scale with price so a
        # bucket is a sensible fraction of the instrument's own value.
        span = max(abs(high), 1.0) * 0.01
    else:
        span = high - low
    bucket_size = span / bins
    if bucket_size <= 0 or not math.isfinite(bucket_size):
        bucket_size = 1.0
    return low, low + bucket_size * bins, bucket_size


def _bucket_index(price: float, low: float, bucket_size: float, bins: int) -> int:
    index = int((price - low) / bucket_size)
    return min(max(index, 0), bins - 1)


def _allocate_tick(
    tick: RawTick,
    buckets: dict[int, list[float]],
    low: float,
    bucket_size: float,
    bins: int,
) -> None:
    """Add one tick's volume to its bar's buckets, splitting out prints.

    The archived tick carries one price for the whole second. Embedded large
    prints have exact prices, so their size is taken out of the tick and placed
    on its own bucket; whatever remains sits at the tick price. When the prints
    account for more than the tick's volume (a re-aggregation edge), the tick is
    used whole instead of double counting.
    """

    def add(price: float, buy: float, sell: float) -> None:
        if not math.isfinite(price) or price <= 0:
            return
        index = _bucket_index(price, low, bucket_size, bins)
        bucket = buckets.setdefault(index, [0.0, 0.0])
        bucket[0] += max(buy, 0.0)
        bucket[1] += max(sell, 0.0)

    volume = max(tick.volume, 0.0)
    buy = min(max(tick.buy_volume, 0.0), volume)
    print_volume = sum(max(print_.size, 0.0) for print_ in tick.prints)
    if print_volume > volume:
        add(tick.price, buy, volume - buy)
        return

    print_buy = sum(
        max(print_.size, 0.0) for print_ in tick.prints if print_.buy
    )
    for print_ in tick.prints:
        size = max(print_.size, 0.0)
        if print_.buy:
            add(print_.price, size, 0.0)
        else:
            add(print_.price, 0.0, size)

    remainder = volume - print_volume
    remainder_buy = min(max(buy - print_buy, 0.0), remainder)
    add(tick.price, remainder_buy, remainder - remainder_buy)


def compute(
    candles: list[Candle],
    ticks: list[RawTick],
    *,
    symbol: str = "",
    interval: str = "1m",
    bins: int = 48,
    min_delta_ratio: float = 0.6,
) -> FootprintReport:
    """Build the footprint report.

    ``candles`` set the bar boundaries and the authoritative totals;
    ``ticks`` supply the price distribution inside each bar. A bar without
    archived ticks has no levels rather than an invented one.
    """
    if bins < 1:
        raise ValueError("bins must be positive")
    if not candles:
        return FootprintReport(
            symbol=symbol,
            interval=interval,
            from_ms=0,
            to_ms=0,
            bins=bins,
            bucket_size=0.0,
            price_low=0.0,
            price_high=0.0,
            bars=[],
            total_delta=0.0,
            buy_volume=0.0,
            sell_volume=0.0,
            bullish_absorptions=0,
            bearish_absorptions=0,
        )

    low, high, bucket_size = _price_grid(candles, bins)
    interval_ms = INTERVAL_MS.get(interval, 0)
    bar_open = {candle.open_time_ms: candle.open_time_ms for candle in candles}

    # bar open time -> bucket index -> [buy, sell]
    per_bar: dict[int, dict[int, list[float]]] = {}
    for tick in ticks:
        if interval_ms <= 0:
            open_time_ms = candles[0].open_time_ms
        else:
            open_time_ms = tick.ts_ms - tick.ts_ms % interval_ms
        if open_time_ms not in bar_open:
            continue
        buckets = per_bar.setdefault(open_time_ms, {})
        _allocate_tick(tick, buckets, low, bucket_size, bins)

    bars: list[FootprintBar] = []
    for candle in candles:
        raw = per_bar.get(candle.open_time_ms, {})
        buy_total = sum(bucket[0] for bucket in raw.values())
        sell_total = sum(bucket[1] for bucket in raw.values())
        levels: list[FootprintLevel] = []
        if buy_total + sell_total > 0:
            # Scale the observed distribution onto the candle's totals, so
            # the buckets always reconcile with ClickHouse even when the
            # archive is sampled or a second was deduplicated.
            buy_scale = candle.buy_volume / buy_total if buy_total > 0 else 0.0
            sell_scale = (
                (candle.volume - candle.buy_volume) / sell_total
                if sell_total > 0
                else 0.0
            )
            for index in sorted(raw, reverse=True):
                bucket_buy, bucket_sell = raw[index]
                level_buy = bucket_buy * buy_scale
                level_sell = bucket_sell * sell_scale
                if level_buy + level_sell <= 0:
                    continue
                levels.append(
                    FootprintLevel(
                        price_low=round(low + index * bucket_size, 10),
                        price_high=round(low + (index + 1) * bucket_size, 10),
                        buy_volume=level_buy,
                        sell_volume=level_sell,
                    )
                )

        sell_volume = max(candle.volume - candle.buy_volume, 0.0)
        delta = candle.buy_volume - sell_volume
        ratio = delta / candle.volume if candle.volume > 0 else None
        absorption: str | None = None
        if ratio is not None and abs(ratio) >= min_delta_ratio:
            if ratio > 0 and candle.close <= candle.open:
                absorption = "bullish"
            elif ratio < 0 and candle.close >= candle.open:
                absorption = "bearish"
        bars.append(
            FootprintBar(
                open_time_ms=candle.open_time_ms,
                close=candle.close,
                volume=candle.volume,
                buy_volume=candle.buy_volume,
                sell_volume=sell_volume,
                delta=delta,
                delta_ratio=ratio,
                absorption=absorption,
                levels=levels,
            )
        )

    buy_volume = sum(bar.buy_volume for bar in bars)
    sell_volume = sum(bar.sell_volume for bar in bars)
    return FootprintReport(
        symbol=symbol,
        interval=interval,
        from_ms=candles[0].open_time_ms,
        to_ms=candles[-1].open_time_ms,
        bins=bins,
        bucket_size=bucket_size,
        price_low=low,
        price_high=high,
        bars=bars,
        total_delta=buy_volume - sell_volume,
        buy_volume=buy_volume,
        sell_volume=sell_volume,
        bullish_absorptions=sum(1 for bar in bars if bar.absorption == "bullish"),
        bearish_absorptions=sum(1 for bar in bars if bar.absorption == "bearish"),
    )
