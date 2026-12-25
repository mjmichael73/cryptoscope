"""N-bar breakout scanner for tracked symbols.

A breakout is reported when the latest close moves beyond the previous
``lookback`` bars' high/low range. Pure and stateless so it can be unit-tested
without ClickHouse.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.models import Candle

MAX_SYMBOLS = 30
DEFAULT_LOOKBACK = 20
MAX_LOOKBACK = 200
MIN_LOOKBACK = 5
# Enough bars for the lookback window plus the current bar.
MAX_BARS = MAX_LOOKBACK + 2
INTERVAL_MS = {
    "1m": 60_000,
    "5m": 300_000,
    "1h": 3_600_000,
    "1d": 86_400_000,
}


@dataclass(frozen=True)
class BreakoutRow:
    symbol: str
    direction: str  # "up", "down", or "none"
    close: float
    level: float | None
    magnitude_pct: float | None
    lookback: int
    bars: int
    latest_time_ms: int | None


@dataclass(frozen=True)
class BreakoutReport:
    interval: str
    lookback: int
    from_ms: int
    to_ms: int
    rows: list[BreakoutRow]


def bounded_from_ms(to_ms: int, interval: str, lookback: int) -> int:
    step = INTERVAL_MS.get(interval)
    if step is None:
        return 0
    return max(0, to_ms - (lookback + 2) * step)


def _scan_one(symbol: str, candles: list[Candle], lookback: int) -> BreakoutRow:
    ordered = sorted(candles, key=lambda c: c.open_time_ms)
    if len(ordered) < lookback + 1:
        latest = ordered[-1] if ordered else None
        return BreakoutRow(
            symbol=symbol,
            direction="none",
            close=latest.close if latest else 0.0,
            level=None,
            magnitude_pct=None,
            lookback=lookback,
            bars=len(ordered),
            latest_time_ms=latest.open_time_ms if latest else None,
        )
    window = ordered[-(lookback + 1) : -1]
    latest = ordered[-1]
    high_level = max(c.high for c in window)
    low_level = min(c.low for c in window)
    direction = "none"
    level: float | None = None
    magnitude_pct: float | None = None
    if latest.close > high_level and high_level > 0:
        direction = "up"
        level = high_level
        magnitude_pct = ((latest.close - high_level) / high_level) * 100.0
    elif latest.close < low_level and low_level > 0:
        direction = "down"
        level = low_level
        magnitude_pct = ((latest.close - low_level) / low_level) * 100.0
    return BreakoutRow(
        symbol=symbol,
        direction=direction,
        close=latest.close,
        level=level,
        magnitude_pct=magnitude_pct,
        lookback=lookback,
        bars=len(ordered),
        latest_time_ms=latest.open_time_ms,
    )


def build(
    symbols: list[str],
    candles_by_symbol: dict[str, list[Candle]],
    lookback: int,
) -> list[BreakoutRow]:
    rows = [_scan_one(s, candles_by_symbol.get(s, []), lookback) for s in symbols]
    # Breakouts first (larger absolute magnitude), then non-breakouts by symbol.
    def key(r: BreakoutRow) -> tuple[int, float, str]:
        mag = abs(r.magnitude_pct) if r.magnitude_pct is not None else -1.0
        is_breakout = 0 if r.direction != "none" else 1
        return (is_breakout, -mag, r.symbol)
    return sorted(rows, key=key)
