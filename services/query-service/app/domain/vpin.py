"""VPIN order-flow toxicity: how one-sided is recent volume?

VPIN (volume-synchronized probability of informed trading) replaces time bars
with volume bars: the window's total volume is cut into equal-sized buckets and
each bucket is scored by its absolute buy/sell imbalance. When most buckets are
one-sided, flow is informed or urgent and resting liquidity is being picked
off; when buckets are balanced, flow is two-sided noise.

The taker-buy split stored on each candle decides each bar's side. Older rows
(and the gRPC candle path) carry no split and count as all taker sell, so a
window built entirely from them reads maximally one-sided rather than
balanced; ``buy_share`` exposes that case instead of hiding it.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle

# Equal-volume buckets per read. Enough for a stable mean without pretending
# to a precision the data does not have.
DEFAULT_BUCKETS = 50
MIN_BUCKETS = 5
MAX_BUCKETS = 500

# Mean-imbalance bands. At or above the toxic band most buckets are one-sided;
# at or above elevated the flow clearly leans; below that it is two-sided.
TOXIC_BAND = 0.4
ELEVATED_BAND = 0.2

_EPS = 1e-12


@dataclass(frozen=True)
class VpinBucket:
    """One equal-volume bucket and the flow it contained."""

    index: int
    buy_volume: float
    sell_volume: float
    # |buy - sell| / (buy + sell), in [0, 1].
    imbalance: float


@dataclass(frozen=True)
class VpinReport:
    bars: int
    buckets: int
    bucket_volume: float
    volume: float
    buy_share: float
    mean_vpin: float
    latest_vpin: float
    max_vpin: float
    toxicity: str
    points: tuple[VpinBucket, ...]


def checked_buckets(buckets: int) -> int:
    """Reject a bucket count outside its supported range."""
    if not MIN_BUCKETS <= buckets <= MAX_BUCKETS:
        raise ValidationError(
            f"buckets must be between {MIN_BUCKETS} and {MAX_BUCKETS}"
        )
    return buckets


def toxicity_label(mean_vpin: float) -> str:
    """Name the flow from its mean bucket imbalance."""
    if mean_vpin >= TOXIC_BAND:
        return "toxic"
    if mean_vpin >= ELEVATED_BAND:
        return "elevated"
    return "calm"


def _split(candle: Candle) -> tuple[float, float]:
    """Return (taker-buy, taker-sell) volume, clamped to the bar's volume."""
    volume = candle.volume
    if volume <= 0:
        return 0.0, 0.0
    buy = min(max(candle.buy_volume, 0.0), volume)
    return buy, volume - buy


@dataclass
class _Fill:
    buy: float = 0.0
    sell: float = 0.0

    @property
    def volume(self) -> float:
        return self.buy + self.sell

    def to_bucket(self, index: int) -> VpinBucket:
        filled = self.volume
        imbalance = abs(self.buy - self.sell) / filled if filled > 0 else 0.0
        return VpinBucket(
            index=index,
            buy_volume=self.buy,
            sell_volume=self.sell,
            imbalance=imbalance,
        )


def _empty(bars: int) -> VpinReport:
    return VpinReport(
        bars=bars,
        buckets=0,
        bucket_volume=0.0,
        volume=0.0,
        buy_share=0.0,
        mean_vpin=0.0,
        latest_vpin=0.0,
        max_vpin=0.0,
        toxicity="calm",
        points=(),
    )


def build(candles: list[Candle], buckets: int = DEFAULT_BUCKETS) -> VpinReport:
    """Cut the window's volume into equal buckets and score each one."""
    splits = [_split(candle) for candle in candles]
    total_buy = sum(buy for buy, _ in splits)
    total_sell = sum(sell for _, sell in splits)
    total = total_buy + total_sell
    if total <= _EPS:
        return _empty(len(candles))

    target = total / buckets
    points: list[VpinBucket] = []
    fill = _Fill()
    for buy, sell in splits:
        remaining_buy, remaining_sell = buy, sell
        while remaining_buy + remaining_sell > _EPS:
            room = target - fill.volume
            if room <= _EPS:
                points.append(fill.to_bucket(len(points)))
                fill = _Fill()
                continue
            take = min(remaining_buy + remaining_sell, room)
            share = take / (remaining_buy + remaining_sell)
            fill.buy += remaining_buy * share
            fill.sell += remaining_sell * share
            remaining_buy -= remaining_buy * share
            remaining_sell -= remaining_sell * share
            if fill.volume >= target - _EPS:
                points.append(fill.to_bucket(len(points)))
                fill = _Fill()

    # Floating-point drift can leave a sliver after the last full bucket.
    if fill.volume > target * 1e-9:
        points.append(fill.to_bucket(len(points)))

    if not points:
        return _empty(len(candles))

    imbalances = [point.imbalance for point in points]
    mean_vpin = sum(imbalances) / len(imbalances)
    return VpinReport(
        bars=len(candles),
        buckets=len(points),
        bucket_volume=target,
        volume=total,
        buy_share=total_buy / total,
        mean_vpin=mean_vpin,
        latest_vpin=imbalances[-1],
        max_vpin=max(imbalances),
        toxicity=toxicity_label(mean_vpin),
        points=tuple(points),
    )
