"""Market screener: relative strength and anomaly detection across symbols.

Every metric is computed from the candles of a single tenant-scoped read, so a
screener refresh costs one storage query no matter how many symbols are
tracked. The math here is pure, which keeps it testable without a datastore and
makes a fixed window of candles produce a fixed ranking.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.domain import indicators
from app.domain.errors import ValidationError
from app.domain.models import Candle

INTERVAL_MS: dict[str, int] = {
    "1m": 60_000,
    "5m": 300_000,
    "1h": 3_600_000,
    "1d": 86_400_000,
}

# One series per symbol is read for the whole window, so cap the bars a single
# request may pull: a fine interval over a long lookback would otherwise read an
# unbounded range into memory.
MAX_BARS = 5_000

# A z-score needs a distribution to be meaningful. Fewer observations than this
# report None rather than a number derived from a handful of samples.
MIN_ZSCORE_SAMPLES = 10

RSI_PERIOD = 14
ATR_PERIOD = 14
SPARKLINE_POINTS = 30

MAX_DAYS = 30
DEFAULT_SIGMA = 2.0
MIN_SIGMA = 0.5
MAX_SIGMA = 5.0

# The return columns the screener reports, with the lookback each one covers.
RETURN_WINDOWS: tuple[tuple[str, int], ...] = (
    ("1h", 3_600_000),
    ("24h", 86_400_000),
    ("7d", 604_800_000),
)


@dataclass(frozen=True)
class ScreenerRow:
    """One symbol's relative strength, volatility, and anomaly state."""

    symbol: str
    close: float
    return_1h_pct: float | None
    return_24h_pct: float | None
    return_7d_pct: float | None
    rsi: float | None
    atr_pct: float | None
    volume_zscore: float | None
    return_24h_zscore: float | None
    anomalies: tuple[str, ...]
    sparkline: tuple[float, ...]


def checked_window(interval: str, days: int) -> int:
    """Validate the request and return the window length in milliseconds."""
    if interval not in INTERVAL_MS:
        raise ValidationError(f"unsupported interval: {interval}")
    if days < 1 or days > MAX_DAYS:
        raise ValidationError(f"days must be between 1 and {MAX_DAYS}")
    bars = days * 86_400_000 // INTERVAL_MS[interval]
    if bars > MAX_BARS:
        raise ValidationError(
            f"{interval} over {days} days needs {bars} bars per symbol; "
            f"at most {MAX_BARS} are allowed, so use a coarser interval "
            "or a shorter window"
        )
    return days * 86_400_000


def checked_sigma(sigma: float) -> float:
    if not MIN_SIGMA <= sigma <= MAX_SIGMA:
        raise ValidationError(
            f"sigma must be between {MIN_SIGMA} and {MAX_SIGMA}"
        )
    return sigma


def row_for(
    symbol: str, candles: list[Candle], interval: str, sigma: float
) -> ScreenerRow:
    """Compute one symbol's screener row from its window of candles."""
    interval_ms = INTERVAL_MS[interval]
    close = candles[-1].close

    returns = {
        name: _return_pct(candles, window_ms, interval_ms)
        for name, window_ms in RETURN_WINDOWS
    }
    return_24h_zscore = _zscore(
        _rolling_return_series(candles, 86_400_000, interval_ms)
    )
    volume_zscore = _zscore([candle.volume for candle in candles])

    anomalies: list[str] = []
    if return_24h_zscore is not None and abs(return_24h_zscore) >= sigma:
        anomalies.append("return")
    if volume_zscore is not None and abs(volume_zscore) >= sigma:
        anomalies.append("volume")

    return ScreenerRow(
        symbol=symbol,
        close=close,
        return_1h_pct=returns["1h"],
        return_24h_pct=returns["24h"],
        return_7d_pct=returns["7d"],
        rsi=_last_value(indicators.rsi(candles, RSI_PERIOD)),
        atr_pct=_atr_pct(candles, close),
        volume_zscore=volume_zscore,
        return_24h_zscore=return_24h_zscore,
        anomalies=tuple(anomalies),
        sparkline=tuple(c.close for c in candles[-SPARKLINE_POINTS:]),
    )


def rank(rows: list[ScreenerRow]) -> list[ScreenerRow]:
    """Order rows by 24-hour return, strongest first.

    Sorting lives here rather than in a client so a fixed window of candles
    always produces the same ranking; ties fall back to the symbol so the order
    is total.
    """
    return sorted(
        rows,
        key=lambda row: (
            row.return_24h_pct is None,
            -(row.return_24h_pct or 0.0),
            row.symbol,
        ),
    )

@dataclass(frozen=True)
class LeaderboardRow:
    symbol: str
    close: float
    return_pct: float | None
    volume: float


def leaderboard_row(symbol: str, candles: list[Candle], interval: str, lookback_days: int) -> LeaderboardRow:
    interval_ms = INTERVAL_MS[interval]
    window_ms = lookback_days * 86_400_000
    close = candles[-1].close
    ret = _return_pct(candles, window_ms, interval_ms)
    bars_back = max(1, round(window_ms / interval_ms))
    volume = sum(c.volume for c in candles[-bars_back:])
    return LeaderboardRow(symbol=symbol, close=close, return_pct=ret, volume=volume)


def rank_leaderboard(rows: list[LeaderboardRow], direction: str) -> list[LeaderboardRow]:
    key: Callable[[LeaderboardRow], tuple[Any, ...]]
    if direction == "gainers":
        key = lambda row: (row.return_pct is None, -(row.return_pct or 0.0), row.symbol)
    elif direction == "losers":
        key = lambda row: (row.return_pct is None, (row.return_pct or 0.0), row.symbol)
    else:
        key = lambda row: (row.return_pct is None, -abs(row.return_pct or 0.0), -(row.return_pct or 0.0), row.symbol)
    return sorted(rows, key=key)


@dataclass(frozen=True)
class TickerRow:
    """Compact market snapshot for one symbol over a bounded window."""

    symbol: str
    last: float
    change_pct: float | None
    high: float
    low: float
    volume: float
    buy_volume: float


def ticker_row(symbol: str, candles: list[Candle], interval: str, window_hours: int) -> TickerRow:
    interval_ms = INTERVAL_MS[interval]
    window_ms = window_hours * 3_600_000
    bars_back = max(1, round(window_ms / interval_ms))
    window = candles[-bars_back:] if bars_back < len(candles) else candles
    last = candles[-1].close
    change = _return_pct(candles, window_ms, interval_ms)
    high = max(c.high for c in window)
    low = min(c.low for c in window)
    volume = sum(c.volume for c in window)
    buy_volume = sum(c.buy_volume for c in window)
    return TickerRow(
        symbol=symbol,
        last=last,
        change_pct=change,
        high=high,
        low=low,
        volume=volume,
        buy_volume=buy_volume,
    )


def rank_ticker(rows: list[TickerRow]) -> list[TickerRow]:
    return sorted(rows, key=lambda row: (row.change_pct is None, -(row.change_pct or 0.0), row.symbol))


@dataclass(frozen=True)
class VolumeLeaderRow:
    """One symbol ranked by traded volume over a bounded window."""

    symbol: str
    close: float
    volume: float
    buy_volume: float
    change_pct: float | None


def volume_leader_row(symbol: str, candles: list[Candle], interval: str, lookback_days: int) -> VolumeLeaderRow:
    interval_ms = INTERVAL_MS[interval]
    window_ms = lookback_days * 86_400_000
    bars_back = max(1, round(window_ms / interval_ms))
    window = candles[-bars_back:] if bars_back < len(candles) else candles
    close = candles[-1].close
    change = _return_pct(candles, window_ms, interval_ms)
    volume = sum(c.volume for c in window)
    buy_volume = sum(c.buy_volume for c in window)
    return VolumeLeaderRow(
        symbol=symbol,
        close=close,
        volume=volume,
        buy_volume=buy_volume,
        change_pct=change,
    )


def rank_volume_leaders(rows: list[VolumeLeaderRow]) -> list[VolumeLeaderRow]:
    return sorted(rows, key=lambda row: (-row.volume, row.symbol))



def _last_value(points: list) -> float | None:
    return points[-1].value if points else None


def _atr_pct(candles: list[Candle], close: float) -> float | None:
    """ATR as a percentage of the close, so it compares across price scales."""
    points = indicators.average_true_range(candles, ATR_PERIOD)
    if not points or close <= 0:
        return None
    return points[-1].value / close * 100.0


def _return_pct(
    candles: list[Candle], window_ms: int, interval_ms: int
) -> float | None:
    """Percent change of the close over the trailing window."""
    if window_ms < interval_ms:
        return None
    bars_back = max(1, round(window_ms / interval_ms))
    if len(candles) <= bars_back:
        return None
    start = candles[-1 - bars_back].close
    if start <= 0:
        return None
    return (candles[-1].close - start) / start * 100.0


def _rolling_return_series(
    candles: list[Candle], window_ms: int, interval_ms: int
) -> list[float]:
    """Every trailing-window return in the range, oldest first."""
    bars_back = max(1, round(window_ms / interval_ms))
    series: list[float] = []
    for i in range(bars_back, len(candles)):
        start = candles[i - bars_back].close
        if start > 0:
            series.append((candles[i].close - start) / start * 100.0)
    return series


def _zscore(series: list[float]) -> float | None:
    """Z-score of the newest observation against the ones before it.

    The newest value is excluded from the reference distribution so an anomaly
    is measured against the symbol's own normal behavior rather than against
    itself.
    """
    history = series[:-1]
    if len(history) < MIN_ZSCORE_SAMPLES:
        return None
    mean = sum(history) / len(history)
    variance = sum((value - mean) ** 2 for value in history) / len(history)
    std = math.sqrt(variance)
    if std == 0:
        return None
    return (series[-1] - mean) / std
