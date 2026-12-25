"""Normalized multi-symbol performance comparison."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.models import Candle


MAX_SYMBOLS = 10


@dataclass(frozen=True)
class ComparePoint:
    time_ms: int
    value: float


@dataclass(frozen=True)
class CompareSeries:
    symbol: str
    points: list[ComparePoint]


def normalize(symbol: str, candles: list[Candle]) -> CompareSeries:
    """Percent-change series rebased to the first close (0% at start)."""
    if not candles:
        return CompareSeries(symbol=symbol, points=[])
    base = candles[0].close
    points: list[ComparePoint] = []
    for c in candles:
        if base == 0:
            pct = 0.0
        else:
            pct = ((c.close - base) / base) * 100.0
        points.append(ComparePoint(time_ms=c.open_time_ms, value=pct))
    return CompareSeries(symbol=symbol, points=points)
