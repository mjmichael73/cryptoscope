"""Market structure from the swing sequence: trend state, BOS, and CHoCH.

The walk is bar by bar and only ever sees swings that are already confirmed at
the current candle, so an event can never be drawn from a pivot the chart has
not shown yet. A swing is consumed by its first break: the next event needs a
newer swing, which keeps one level from firing on every subsequent close.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.domain.models import Candle
from app.domain.price_action.models import StructureEvent, StructureReport, Swing

_BIAS = {"up": "bullish", "down": "bearish", "range": "neutral"}


def build(
    candles: Sequence[Candle], swings: Sequence[Swing]
) -> StructureReport:
    """Walk the candles and classify closes through confirmed swing levels."""
    ordered = sorted(
        swings, key=lambda swing: (swing.confirmed_at_ms, swing.open_time_ms, swing.kind)
    )
    events: list[StructureEvent] = []
    trend = "range"
    pending_high: Swing | None = None
    pending_low: Swing | None = None
    next_swing = 0

    for candle in candles:
        while (
            next_swing < len(ordered)
            and ordered[next_swing].confirmed_at_ms <= candle.open_time_ms
        ):
            swing = ordered[next_swing]
            if swing.kind == "high":
                pending_high = swing
            else:
                pending_low = swing
            next_swing += 1

        if pending_high is not None and candle.close > pending_high.price:
            events.append(
                StructureEvent(
                    kind="choch" if trend == "down" else "bos",
                    direction="bullish",
                    level=pending_high.price,
                    swing_time_ms=pending_high.open_time_ms,
                    open_time_ms=candle.open_time_ms,
                    close=candle.close,
                )
            )
            trend = "up"
            pending_high = None
        elif pending_low is not None and candle.close < pending_low.price:
            events.append(
                StructureEvent(
                    kind="choch" if trend == "up" else "bos",
                    direction="bearish",
                    level=pending_low.price,
                    swing_time_ms=pending_low.open_time_ms,
                    open_time_ms=candle.open_time_ms,
                    close=candle.close,
                )
            )
            trend = "down"
            pending_low = None

    return StructureReport(
        trend=trend,
        bias=_BIAS[trend],
        swings=tuple(swings),
        events=tuple(events),
    )
