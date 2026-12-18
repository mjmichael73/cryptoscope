"""Canonical swing pivots shared by every price-action detector.

A pivot is a fractal: a bar whose high (or low) strictly beats every bar in a
symmetric window around it. Strict comparison matters - a flat top is not a
pivot. Because the right half of the window is future data, a pivot is only
*confirmed* ``lookback`` bars later, and callers must not use it before then.

Two more rules keep the sequence usable for structure and pattern reading:
consecutive same-kind pivots collapse to the more extreme one (so the result
alternates high/low), and each pivot is labeled against the previous pivot of
its own kind.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.price_action.models import Swing

DEFAULT_LOOKBACK = 3
MIN_LOOKBACK = 1
MAX_LOOKBACK = 50


def checked_lookback(lookback: int) -> int:
    """Reject a fractal window outside the supported range."""
    if lookback < MIN_LOOKBACK or lookback > MAX_LOOKBACK:
        raise ValidationError(
            f"lookback must be between {MIN_LOOKBACK} and {MAX_LOOKBACK}"
        )
    return lookback


def detect(candles: Sequence[Candle], lookback: int) -> tuple[Swing, ...]:
    """The alternating, labeled swing sequence for one candle window."""
    checked = checked_lookback(lookback)
    return _label(_collapse(_pivots(candles, checked)))


def _pivots(candles: Sequence[Candle], lookback: int) -> list[Swing]:
    found: list[Swing] = []
    for index in range(lookback, len(candles) - lookback):
        window = list(candles[index - lookback : index + lookback + 1])
        candle = window[lookback]
        others = window[:lookback] + window[lookback + 1 :]
        confirmed = candles[index + lookback].open_time_ms
        if candle.high > max(other.high for other in others):
            found.append(
                Swing(
                    kind="high",
                    price=candle.high,
                    open_time_ms=candle.open_time_ms,
                    confirmed_at_ms=confirmed,
                    label=None,
                )
            )
        if candle.low < min(other.low for other in others):
            found.append(
                Swing(
                    kind="low",
                    price=candle.low,
                    open_time_ms=candle.open_time_ms,
                    confirmed_at_ms=confirmed,
                    label=None,
                )
            )
    return found


def _collapse(pivots: list[Swing]) -> list[Swing]:
    """Keep one pivot per run of the same kind: the most extreme."""
    kept: list[Swing] = []
    for pivot in pivots:
        if kept and kept[-1].kind == pivot.kind:
            if _more_extreme(pivot, kept[-1]):
                kept[-1] = pivot
        else:
            kept.append(pivot)
    return kept


def _more_extreme(candidate: Swing, current: Swing) -> bool:
    if candidate.kind == "high":
        return candidate.price > current.price
    return candidate.price < current.price


def _label(pivots: list[Swing]) -> tuple[Swing, ...]:
    labeled: list[Swing] = []
    previous: dict[str, float] = {}
    for pivot in pivots:
        last = previous.get(pivot.kind)
        if last is None or pivot.price == last:
            label = None
        elif pivot.kind == "high":
            label = "HH" if pivot.price > last else "LH"
        else:
            label = "HL" if pivot.price > last else "LL"
        previous[pivot.kind] = pivot.price
        labeled.append(replace(pivot, label=label))
    return tuple(labeled)
