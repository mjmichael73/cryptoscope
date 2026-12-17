"""Liquidation cascade events: forced flushes read from candle shapes.

When leveraged positions are liquidated the exchange market-sells (or buys)
into the book, and the bar prints an outsized wick on abnormal volume because
price was pushed away and then recovered. The direction names who was
liquidated:

- long liquidation: longs were sold out, price dumped, the bar closes well
  above its low -> long lower wick.
- short liquidation: shorts were bought in, price squeezed, the bar closes
  well below its high -> long upper wick.

A single bar is only a candidate. One cascade usually spans several bars as
the engine chews through positions, so candidates of the same direction within
a few bars of each other merge into one event carrying the summed volume and
the extreme prices. The follow-through return after the cluster says whether
the flush marked a reversal or continued.

The math is pure, so a fixed window always produces the same events.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle

ATR_PERIOD = 14
VOLUME_WINDOW = 20

# A candidate needs this many earlier bars before the volume baseline is
# meaningful at all.
MIN_VOLUME_SAMPLES = 5

# Candidates this many bars apart or less belong to the same cascade.
CLUSTER_GAP = 3

DEFAULT_WICK_BODY = 2.0
MIN_WICK_BODY = 0.5
MAX_WICK_BODY = 10.0

DEFAULT_WICK_ATR = 1.5
MIN_WICK_ATR = 0.5
MAX_WICK_ATR = 10.0

DEFAULT_VOLUME_MULT = 2.0
MIN_VOLUME_MULT = 1.0
MAX_VOLUME_MULT = 20.0

DEFAULT_FOLLOW_BARS = 5
MIN_FOLLOW_BARS = 1
MAX_FOLLOW_BARS = 50


@dataclass(frozen=True)
class CascadeEvent:
    """One clustered flush and what happened after it."""

    direction: str
    start_ms: int
    end_ms: int
    # Candidate bars in the cluster.
    bars: int
    volume: float
    # Largest wick in the cluster as a percentage of its bar's close.
    max_wick_pct: float
    low: float
    high: float
    # Close-to-close return over the follow-through bars, None near the end.
    follow_through_pct: float | None


@dataclass(frozen=True)
class CascadeReport:
    """Every event in the window, oldest first, with per-direction counts."""

    bars: int
    events: tuple[CascadeEvent, ...]
    long_events: int
    short_events: int


@dataclass
class _Candidate:
    index: int
    direction: str
    wick: float
    volume: float
    price: float


def checked_params(
    wick_body_ratio: float,
    wick_atr: float,
    volume_mult: float,
    follow_bars: int,
) -> tuple[float, float, float, int]:
    """Reject thresholds outside their supported ranges."""
    if not MIN_WICK_BODY <= wick_body_ratio <= MAX_WICK_BODY:
        raise ValidationError(
            f"wick_body_ratio must be between {MIN_WICK_BODY:g} and {MAX_WICK_BODY:g}"
        )
    if not MIN_WICK_ATR <= wick_atr <= MAX_WICK_ATR:
        raise ValidationError(
            f"wick_atr must be between {MIN_WICK_ATR:g} and {MAX_WICK_ATR:g}"
        )
    if not MIN_VOLUME_MULT <= volume_mult <= MAX_VOLUME_MULT:
        raise ValidationError(
            f"volume_mult must be between {MIN_VOLUME_MULT:g} and {MAX_VOLUME_MULT:g}"
        )
    if not MIN_FOLLOW_BARS <= follow_bars <= MAX_FOLLOW_BARS:
        raise ValidationError(
            f"follow_bars must be between {MIN_FOLLOW_BARS} and {MAX_FOLLOW_BARS}"
        )
    return wick_body_ratio, wick_atr, volume_mult, follow_bars


def build(
    candles: list[Candle],
    wick_body_ratio: float = DEFAULT_WICK_BODY,
    wick_atr: float = DEFAULT_WICK_ATR,
    volume_mult: float = DEFAULT_VOLUME_MULT,
    follow_bars: int = DEFAULT_FOLLOW_BARS,
) -> CascadeReport:
    """Detect wick-and-volume flushes and cluster them into events."""
    candidates = _candidates(candles, wick_body_ratio, wick_atr, volume_mult)
    events = _cluster(candles, candidates, follow_bars)
    return CascadeReport(
        bars=len(candles),
        events=tuple(events),
        long_events=sum(1 for event in events if event.direction == "long-liquidation"),
        short_events=sum(1 for event in events if event.direction == "short-liquidation"),
    )


def _candidates(
    candles: list[Candle],
    wick_body_ratio: float,
    wick_atr: float,
    volume_mult: float,
) -> list[_Candidate]:
    candidates: list[_Candidate] = []
    true_ranges: list[float] = []
    for index, candle in enumerate(candles):
        if index == 0:
            true_ranges.append(candle.high - candle.low)
        else:
            previous = candles[index - 1].close
            true_ranges.append(
                max(
                    candle.high - candle.low,
                    abs(candle.high - previous),
                    abs(candle.low - previous),
                )
            )
        window = true_ranges[max(0, index - ATR_PERIOD + 1) : index + 1]
        atr = sum(window) / len(window)
        if atr <= 0 or index < MIN_VOLUME_SAMPLES:
            continue

        history = candles[max(0, index - VOLUME_WINDOW) : index]
        mean_volume = sum(bar.volume for bar in history) / len(history)
        if mean_volume <= 0 or candle.volume < volume_mult * mean_volume:
            continue

        body = abs(candle.close - candle.open)
        upper = candle.high - max(candle.open, candle.close)
        lower = min(candle.open, candle.close) - candle.low
        if lower >= upper:
            direction, wick = "long-liquidation", lower
        else:
            direction, wick = "short-liquidation", upper
        if wick < wick_body_ratio * body or wick < wick_atr * atr:
            continue
        candidates.append(
            _Candidate(
                index=index,
                direction=direction,
                wick=wick,
                volume=candle.volume,
                price=candle.close,
            )
        )
    return candidates


def _cluster(
    candles: list[Candle], candidates: list[_Candidate], follow_bars: int
) -> list[CascadeEvent]:
    events: list[CascadeEvent] = []
    cluster: list[_Candidate] = []

    def flush() -> None:
        if not cluster:
            return
        first, last = cluster[0], cluster[-1]
        end_index = last.index
        follow: float | None = None
        if end_index + follow_bars < len(candles):
            start_close = candles[end_index].close
            if start_close > 0:
                follow = (
                    candles[end_index + follow_bars].close / start_close - 1
                ) * 100
        events.append(
            CascadeEvent(
                direction=first.direction,
                start_ms=candles[first.index].open_time_ms,
                end_ms=candles[last.index].open_time_ms,
                bars=len(cluster),
                volume=sum(item.volume for item in cluster),
                max_wick_pct=max(
                    item.wick / item.price * 100
                    for item in cluster
                    if item.price > 0
                )
                if any(item.price > 0 for item in cluster)
                else 0.0,
                low=min(candles[item.index].low for item in cluster),
                high=max(candles[item.index].high for item in cluster),
                follow_through_pct=follow,
            )
        )
        cluster.clear()

    for candidate in candidates:
        if (
            cluster
            and (
                candidate.direction != cluster[-1].direction
                or candidate.index - cluster[-1].index > CLUSTER_GAP
            )
        ):
            flush()
        cluster.append(candidate)
    flush()
    return events
