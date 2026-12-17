"""Order-book imbalance: which side of the book is resting heavier?

Every stored depth snapshot is a complete top-N book, so the resting size on
each side is a direct read of liquidity pressure: bids outweighing asks means
buyers are parked below and dips meet support; the reverse means rallies meet
offers. The imbalance is normalized to ``[-1, 1]`` so it is comparable across
symbols and over time.

One snapshot is a moment; the series is the story. The mean says which side
dominated the window, the trend (second half minus first) says whether that
pressure is building or fading, and the mid drift says whether price already
followed. The spread in basis points is the cost of crossing that book.

Snapshots with an empty side or a crossed book (best bid at or above best ask)
are stale or malformed rather than informative, so they are skipped and
counted, never silently averaged in.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.models import DepthSnapshot

# Mean imbalance beyond this band names a side; inside it the book is balanced.
PRESSURE_BAND = 0.1


@dataclass(frozen=True)
class ImbalancePoint:
    """One valid snapshot summarized."""

    ts_ms: int
    imbalance: float
    spread_bps: float
    mid: float
    best_bid_size: float
    best_ask_size: float


@dataclass(frozen=True)
class BookImbalanceReport:
    """The window's pressure summary with each contributing snapshot."""

    # Valid snapshots that made it into the summary.
    snapshots: int
    # Snapshots dropped as empty or crossed.
    skipped: int
    sources: tuple[str, ...]
    mean_imbalance: float
    median_imbalance: float
    latest_imbalance: float
    # Second-half mean minus first-half mean.
    trend: float
    pressure: str
    mean_spread_bps: float
    latest_spread_bps: float
    # Mid-price change over the window, in basis points.
    mid_drift_bps: float
    best_bid_size: float
    best_ask_size: float
    points: tuple[ImbalancePoint, ...]


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def _valid_point(snapshot: DepthSnapshot) -> ImbalancePoint | None:
    if not snapshot.bids or not snapshot.asks:
        return None
    best_bid = max(level.price for level in snapshot.bids)
    best_ask = min(level.price for level in snapshot.asks)
    if best_bid <= 0 or best_ask <= 0 or best_bid >= best_ask:
        return None
    mid = (best_bid + best_ask) / 2.0
    return ImbalancePoint(
        ts_ms=snapshot.ts_ms,
        imbalance=snapshot.imbalance,
        spread_bps=(best_ask - best_bid) / mid * 10_000,
        mid=mid,
        best_bid_size=max(
            level.size for level in snapshot.bids if level.price == best_bid
        ),
        best_ask_size=min(
            level.size for level in snapshot.asks if level.price == best_ask
        ),
    )


def _empty(skipped: int) -> BookImbalanceReport:
    return BookImbalanceReport(
        snapshots=0,
        skipped=skipped,
        sources=(),
        mean_imbalance=0.0,
        median_imbalance=0.0,
        latest_imbalance=0.0,
        trend=0.0,
        pressure="balanced",
        mean_spread_bps=0.0,
        latest_spread_bps=0.0,
        mid_drift_bps=0.0,
        best_bid_size=0.0,
        best_ask_size=0.0,
        points=(),
    )


def build(snapshots: list[DepthSnapshot]) -> BookImbalanceReport:
    """Summarize the window's book pressure, skipping stale books."""
    points: list[ImbalancePoint] = []
    sources: set[str] = set()
    skipped = 0
    for snapshot in snapshots:
        point = _valid_point(snapshot)
        if point is None:
            skipped += 1
            continue
        points.append(point)
        sources.add(snapshot.source)

    if not points:
        return _empty(skipped)

    imbalances = [point.imbalance for point in points]
    mean_imbalance = _mean(imbalances)
    count = len(points)
    first_half = imbalances[: count // 2]
    second_half = imbalances[count - count // 2 :]
    if not first_half or not second_half:
        trend = 0.0
    else:
        trend = _mean(second_half) - _mean(first_half)
    if mean_imbalance >= PRESSURE_BAND:
        pressure = "buyers"
    elif mean_imbalance <= -PRESSURE_BAND:
        pressure = "sellers"
    else:
        pressure = "balanced"

    first_mid = points[0].mid
    latest = points[-1]
    return BookImbalanceReport(
        snapshots=count,
        skipped=skipped,
        sources=tuple(sorted(sources)),
        mean_imbalance=mean_imbalance,
        median_imbalance=_median(imbalances),
        latest_imbalance=latest.imbalance,
        trend=trend,
        pressure=pressure,
        mean_spread_bps=_mean([point.spread_bps for point in points]),
        latest_spread_bps=latest.spread_bps,
        mid_drift_bps=(latest.mid - first_mid) / first_mid * 10_000,
        best_bid_size=latest.best_bid_size,
        best_ask_size=latest.best_ask_size,
        points=tuple(points),
    )
