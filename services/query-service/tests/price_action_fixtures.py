"""Shared builders for the price-action detector tests.

Swings are passed directly so a fixture states the exact geometry a detector
must read; the candles carry the closes the lifecycle scanner sees.
"""

from __future__ import annotations

from app.domain.models import Candle
from app.domain.price_action.models import Swing

BAR_MS = 60_000


def candles(closes: list[float]) -> list[Candle]:
    """One candle per close, with the close as the whole range."""
    return [
        Candle(
            open_time_ms=index * BAR_MS,
            open=close,
            high=close,
            low=close,
            close=close,
            volume=1.0,
        )
        for index, close in enumerate(closes)
    ]


def swing_sequence(rows: list[tuple[str, float, int]]) -> list[Swing]:
    """Swings from ``(kind, price, bar index)`` rows, all confirmed at once."""
    return [
        Swing(
            kind=kind,
            price=price,
            open_time_ms=index * BAR_MS,
            confirmed_at_ms=index * BAR_MS,
            label=None,
        )
        for kind, price, index in rows
    ]


def flat(count: int, price: float) -> list[float]:
    return [price] * count


def candle_path(closes: list[float], wick: float = 0.3) -> list[Candle]:
    """Candles with a realistic range, so ATR-based detectors have a scale.

    Each bar opens at its close: the path is about the shape, and an open
    carried from the previous close would create ties at turning points that
    the strict pivot rule correctly rejects.
    """
    return [
        Candle(
            open_time_ms=index * BAR_MS,
            open=close,
            high=close + wick,
            low=close - wick,
            close=close,
            volume=1.0,
        )
        for index, close in enumerate(closes)
    ]
