"""Price × time aggregation of forced orders.

Pure so the bucketing is testable without ClickHouse: query-service reads the
newest liquidation rows and this module folds them into a fixed grid the
Market Data page can draw as a heatmap. A cell's intensity is the notional
(price × size) liquidated in its price band during its time slice, split by
the side that was liquidated.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.models import Liquidation

# The grid is a summary, not a data export; both axes stay small enough that
# one response is cheaper than the rows it summarizes.
MAX_HEATMAP_BUCKETS = 60
DEFAULT_PRICE_BUCKETS = 20
DEFAULT_TIME_BUCKETS = 40


@dataclass(frozen=True)
class HeatmapCell:
    price_bucket: int
    time_bucket: int
    long_notional: float
    short_notional: float
    count: int

    @property
    def notional(self) -> float:
        return self.long_notional + self.short_notional


@dataclass(frozen=True)
class LiquidationHeatmap:
    from_ms: int
    to_ms: int
    price_min: float
    price_max: float
    price_buckets: int
    time_buckets: int
    max_notional: float
    cells: list[HeatmapCell]


def _index(value: float, low: float, high: float, buckets: int) -> int:
    """Bucket of value in [low, high); a zero-width range collapses to 0."""
    if high <= low:
        return 0
    index = int((value - low) / (high - low) * buckets)
    return min(max(index, 0), buckets - 1)


def aggregate(
    rows: list[Liquidation],
    *,
    price_buckets: int = DEFAULT_PRICE_BUCKETS,
    time_buckets: int = DEFAULT_TIME_BUCKETS,
) -> LiquidationHeatmap:
    """Fold forced orders into a price × time notional grid."""
    if not rows:
        return LiquidationHeatmap(
            from_ms=0,
            to_ms=0,
            price_min=0.0,
            price_max=0.0,
            price_buckets=price_buckets,
            time_buckets=time_buckets,
            max_notional=0.0,
            cells=[],
        )

    timestamps = [row.ts_ms for row in rows]
    prices = [row.price for row in rows]
    from_ms, to_ms = min(timestamps), max(timestamps)
    price_min, price_max = min(prices), max(prices)

    # (price_bucket, time_bucket) -> [long_notional, short_notional, count]
    buckets: dict[tuple[int, int], list[float]] = {}
    for row in rows:
        key = (
            _index(row.price, price_min, price_max, price_buckets),
            _index(float(row.ts_ms), float(from_ms), float(to_ms), time_buckets),
        )
        cell = buckets.setdefault(key, [0.0, 0.0, 0.0])
        notional = row.price * row.size
        if row.side == "long":
            cell[0] += notional
        else:
            cell[1] += notional
        cell[2] += 1

    cells = [
        HeatmapCell(
            price_bucket=price_bucket,
            time_bucket=time_bucket,
            long_notional=values[0],
            short_notional=values[1],
            count=int(values[2]),
        )
        for (price_bucket, time_bucket), values in sorted(
            buckets.items(), key=lambda item: (item[0][1], item[0][0])
        )
    ]
    return LiquidationHeatmap(
        from_ms=from_ms,
        to_ms=to_ms,
        price_min=price_min,
        price_max=price_max,
        price_buckets=price_buckets,
        time_buckets=time_buckets,
        max_notional=max(cell.notional for cell in cells),
        cells=cells,
    )
