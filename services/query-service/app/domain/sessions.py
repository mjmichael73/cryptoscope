"""Per-session behavior of a symbol.

Crypto trades around the clock, but liquidity and volatility rotate with the
traditional sessions. Every bar is assigned to one fixed, non-overlapping UTC
window (start inclusive, end exclusive), and each window accumulates its own
volume share, mean return, realized volatility, range, and VWAP. A session with
no bars reports zero and ``None`` means rather than a confident flat zero.

Returns are close-to-close and attributed to the bar that closed them, so the
first bar of the window contributes volume but no return. The windows are
constants, so a fixed series produces a fixed report.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import UTC, datetime

from app.domain.models import Candle

# (key, label, start hour UTC inclusive, end hour UTC exclusive)
SESSIONS: tuple[tuple[str, str, int, int], ...] = (
    ("asia", "Asia", 0, 8),
    ("london", "London", 8, 13),
    ("new_york", "New York", 13, 21),
    ("sydney", "Sydney", 21, 24),
)


@dataclass(frozen=True)
class SessionStats:
    """One session window over the requested candle series."""

    key: str
    label: str
    start_hour: int
    end_hour: int
    bars: int
    volume: float
    volume_share_pct: float
    mean_return_pct: float | None
    volatility_pct: float | None
    high: float | None
    low: float | None
    range_pct: float | None
    vwap: float | None
    hit_rate_pct: float | None


@dataclass(frozen=True)
class SessionReport:
    """All sessions plus the totals and the extremes."""

    bars: int
    returns: int
    total_volume: float
    sessions: tuple[SessionStats, ...]
    best: SessionStats | None
    worst: SessionStats | None


def session_for_hour(hour: int) -> tuple[str, str, int, int]:
    """The window containing one UTC hour."""
    for key, label, start, end in SESSIONS:
        if start <= hour < end:
            return key, label, start, end
    # Only reachable for an out-of-range hour; clamp into the last window.
    return SESSIONS[-1]


class _Accumulator:
    """Volume, returns, and price extremes for one session."""

    def __init__(self) -> None:
        self.bars = 0
        self.volume = 0.0
        self.returns: list[float] = []
        self.high: float | None = None
        self.low: float | None = None
        self.typical_volume = 0.0
        self.typical_weight = 0.0

    def add(self, candle: Candle, ret: float | None) -> None:
        self.bars += 1
        self.volume += candle.volume
        if ret is not None:
            self.returns.append(ret)
        self.high = candle.high if self.high is None else max(self.high, candle.high)
        self.low = candle.low if self.low is None else min(self.low, candle.low)
        typical = (candle.high + candle.low + candle.close) / 3.0
        if candle.volume > 0:
            self.typical_volume += typical * candle.volume
            self.typical_weight += candle.volume

    def stats(
        self,
        key: str,
        label: str,
        start: int,
        end: int,
        total_volume: float,
    ) -> SessionStats:
        mean = statistics.fmean(self.returns) * 100.0 if self.returns else None
        volatility = (
            statistics.pstdev(self.returns) * 100.0 if len(self.returns) > 1 else None
        )
        hit_rate = (
            sum(1 for value in self.returns if value > 0) / len(self.returns) * 100.0
            if self.returns
            else None
        )
        range_pct = (
            (self.high - self.low) / self.low * 100.0
            if self.high is not None and self.low is not None and self.low > 0
            else None
        )
        return SessionStats(
            key=key,
            label=label,
            start_hour=start,
            end_hour=end,
            bars=self.bars,
            volume=self.volume,
            volume_share_pct=(
                self.volume / total_volume * 100.0 if total_volume > 0 else 0.0
            ),
            mean_return_pct=mean,
            volatility_pct=volatility,
            high=self.high,
            low=self.low,
            range_pct=range_pct,
            vwap=(
                self.typical_volume / self.typical_weight
                if self.typical_weight > 0
                else None
            ),
            hit_rate_pct=hit_rate,
        )


def build(candles: list[Candle]) -> SessionReport:
    """Bucket every bar and return into its UTC session window."""
    accumulators = {key: _Accumulator() for key, _, _, _ in SESSIONS}
    returns = 0
    for index, candle in enumerate(candles):
        ret: float | None = None
        if index > 0 and candles[index - 1].close > 0:
            ret = (candle.close - candles[index - 1].close) / candles[index - 1].close
            returns += 1
        moment = datetime.fromtimestamp(candle.open_time_ms / 1000, tz=UTC)
        key = session_for_hour(moment.hour)[0]
        accumulators[key].add(candle, ret)

    total_volume = sum(candle.volume for candle in candles)
    stats = tuple(
        accumulators[key].stats(key, label, start, end, total_volume)
        for key, label, start, end in SESSIONS
    )
    populated = [row for row in stats if row.mean_return_pct is not None]
    return SessionReport(
        bars=len(candles),
        returns=returns,
        total_volume=total_volume,
        sessions=stats,
        best=(
            max(populated, key=lambda row: (row.mean_return_pct or 0.0, row.key))
            if populated
            else None
        ),
        worst=(
            min(populated, key=lambda row: (row.mean_return_pct or 0.0, row.key))
            if populated
            else None
        ),
    )
