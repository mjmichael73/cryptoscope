"""Market regime timeline: trend, range, or high volatility.

Each bar is classified from context rather than its own shape:

- Kaufman's efficiency ratio compares the net move over ``window`` bars with
  the path actually travelled. Near 1 the market moved in a straight line, so
  it is trending; near 0 it went nowhere net, so it is chopping.
- ATR as a percentage of close measures current turbulence. When it sits in
  the top quintile of its own trailing history, the bar is ``volatile`` even
  without direction.

Classification uses the trend test first (direction plus efficiency), then
volatility, then falls back to range. Consecutive bars with the same label are
merged into segments so the timeline reads as regimes rather than a per-bar
noise strip.
"""

from __future__ import annotations

import itertools
from bisect import bisect_left, insort
from collections import deque
from dataclasses import dataclass

from app.domain import indicators
from app.domain.models import Candle

REGIMES = ("trend_up", "trend_down", "range", "volatile")

DEFAULT_WINDOW = 20
MIN_WINDOW = 5
MAX_WINDOW = 100
DEFAULT_EFFICIENCY = 0.45
MIN_EFFICIENCY = 0.1
MAX_EFFICIENCY = 0.9

ATR_PERIOD = 14
VOL_LOOKBACK = 100
MIN_VOL_SAMPLES = 20
VOLATILE_PERCENTILE = 0.8
MAX_SEGMENTS = 50


@dataclass(frozen=True)
class Segment:
    """One uninterrupted run of the same regime."""

    regime: str
    start_ms: int
    end_ms: int
    bars: int
    change_pct: float


@dataclass(frozen=True)
class RegimeCount:
    """How much of the timeline one regime occupied."""

    regime: str
    bars: int
    share_pct: float
    avg_segment_bars: float


@dataclass(frozen=True)
class RegimeReport:
    """The newest regime, the recent timeline, and the distribution.

    ``from_ms``/``to_ms`` echo the window that was actually read; the domain
    build leaves them zero and the service fills them in.
    """

    bars: int
    window: int
    efficiency: float
    current: str | None
    current_segment: Segment | None
    segments: tuple[Segment, ...]
    distribution: tuple[RegimeCount, ...]
    from_ms: int = 0
    to_ms: int = 0


def checked_window(window: int) -> int:
    if window < MIN_WINDOW or window > MAX_WINDOW:
        raise ValueError(f"window must be between {MIN_WINDOW} and {MAX_WINDOW}")
    return window


def checked_efficiency(efficiency: float) -> float:
    if not MIN_EFFICIENCY <= efficiency <= MAX_EFFICIENCY:
        raise ValueError(
            f"efficiency must be between {MIN_EFFICIENCY} and {MAX_EFFICIENCY}"
        )
    return efficiency


def _classify(
    candles: list[Candle], window: int, efficiency: float
) -> list[tuple[int, str]]:
    atr_points = indicators.compute("atr", candles, ATR_PERIOD)
    atr_pct: dict[int, float] = {}
    for offset, point in enumerate(atr_points):
        index = ATR_PERIOD - 1 + offset
        close = candles[index].close
        atr_pct[index] = point.value / close * 100.0 if close > 0 else 0.0

    closes = [candle.close for candle in candles]
    # Prefix sums of the absolute bar-to-bar moves turn each window's path
    # length into one subtraction instead of a rescan.
    prefix = [0.0]
    for previous, current in itertools.pairwise(closes):
        prefix.append(prefix[-1] + abs(current - previous))

    labels: list[tuple[int, str]] = []
    # The trailing ATR% values are kept both in time order (for eviction) and
    # sorted (for the percentile), so each bar costs O(log lookback).
    pending: deque[tuple[int, float]] = deque()
    sorted_vols: list[float] = []
    for index in range(max(window, ATR_PERIOD), len(candles)):
        while pending and pending[0][0] < index - VOL_LOOKBACK:
            _, expired = pending.popleft()
            sorted_vols.pop(bisect_left(sorted_vols, expired))
        net = abs(closes[index] - closes[index - window])
        path = prefix[index] - prefix[index - window]
        ratio = net / path if path > 0 else 0.0
        direction = closes[index] - closes[index - window]

        current_vol = atr_pct.get(index)
        # Strictly-below ranking: a constant volatility history ranks 0, not
        # 1, so a quiet market is never labelled volatile by ties.
        vol_rank = (
            bisect_left(sorted_vols, current_vol) / len(sorted_vols)
            if current_vol is not None
            and len(sorted_vols) >= MIN_VOL_SAMPLES
            else None
        )

        if ratio >= efficiency and direction != 0:
            label = "trend_up" if direction > 0 else "trend_down"
        elif vol_rank is not None and vol_rank >= VOLATILE_PERCENTILE:
            label = "volatile"
        else:
            label = "range"
        labels.append((index, label))
        if current_vol is not None:
            insort(sorted_vols, current_vol)
            pending.append((index, current_vol))
    return labels


def _segments(candles: list[Candle], labels: list[tuple[int, str]]) -> list[Segment]:
    runs: list[list[int | str]] = []
    for index, label in labels:
        if runs and runs[-1][0] == label:
            runs[-1][2] = index
            runs[-1][3] = int(runs[-1][3]) + 1
        else:
            runs.append([label, index, index, 1])

    # The interval is not passed in, so it is inferred from the bars; a single
    # bar has no step and its segment ends where it starts.
    step_ms = (
        candles[1].open_time_ms - candles[0].open_time_ms if len(candles) > 1 else 0
    )
    segments: list[Segment] = []
    for run_label, start, end, bars in runs:
        start_index, end_index = int(start), int(end)
        base = candles[start_index].close
        last = candles[end_index].close
        segments.append(
            Segment(
                regime=str(run_label),
                start_ms=candles[start_index].open_time_ms,
                # Exclusive end: the run covers the last bar's whole interval,
                # so a start-to-end range display is not one bar short.
                end_ms=candles[end_index].open_time_ms + step_ms,
                bars=int(bars),
                change_pct=round((last - base) / base * 100.0, 4) if base else 0.0,
            )
        )
    return segments


def build(
    candles: list[Candle],
    window: int = DEFAULT_WINDOW,
    efficiency: float = DEFAULT_EFFICIENCY,
) -> RegimeReport:
    """Classify each bar after warm-up and merge the runs into segments."""
    window = checked_window(window)
    efficiency = checked_efficiency(efficiency)
    empty = RegimeReport(len(candles), window, efficiency, None, None, (), ())

    labels = _classify(candles, window, efficiency)
    if not labels:
        return empty

    segments = _segments(candles, labels)
    total = len(labels)
    distribution = tuple(
        RegimeCount(
            regime=name,
            bars=count,
            share_pct=round(count / total * 100.0, 2),
            avg_segment_bars=(
                round(count / sum(1 for segment in segments if segment.regime == name), 2)
                if count
                else 0.0
            ),
        )
        for name in REGIMES
        for count in [
            sum(1 for _, label in labels if label == name)
        ]
    )
    return RegimeReport(
        bars=len(candles),
        window=window,
        efficiency=efficiency,
        current=labels[-1][1],
        current_segment=segments[-1],
        segments=tuple(segments[-MAX_SEGMENTS:]),
        distribution=distribution,
    )
