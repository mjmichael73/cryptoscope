"""Fair value gaps and order blocks.

A fair value gap is a three-candle imbalance: when a bar's low is above the
high of the bar two before it (or the mirror), the range between them traded
nothing and price often returns to it. Later bars either mitigate a gap by
trading into it or fill it completely, so every gap keeps its fill fraction
and the bar that first touched it.

An order block is the last opposite-colored candle before a displacement bar -
one whose body spans at least ``displacement_atr`` average true ranges. The
block is the candle's high-low zone that aggressive flow left behind; it is
mitigated when a later bar trades back into it and invalidated when a close
goes through its far edge.

The math is pure and deterministic for a fixed window, so it produces the same
zones on every read.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle

DEFAULT_DISPLACEMENT_ATR = 1.0
MIN_DISPLACEMENT_ATR = 0.1
MAX_DISPLACEMENT_ATR = 10.0

# A displacement is measured against this many bars of average true range.
ATR_PERIOD = 14

# An order block is the nearest opposite candle within this many bars of the
# displacement; older candles are not the origin of the move.
ORDER_BLOCK_LOOKBACK = 10


@dataclass(frozen=True)
class FairValueGap:
    """One unfilled imbalance between two bars."""

    # "bullish" when price gapped up (bar low above the high two bars back).
    kind: str
    top: float
    bottom: float
    # Open time of the third bar, which completes the gap.
    open_time_ms: int
    # Share of the range later price has traded through, 0-100.
    filled_pct: float
    # True once any later bar traded into the gap.
    mitigated: bool
    # True once later price traded through the whole gap.
    filled: bool
    mitigated_at_ms: int | None


@dataclass(frozen=True)
class OrderBlock:
    """The last opposite candle before a displacement."""

    # "bullish" for a demand block (down candle before an up move).
    kind: str
    top: float
    bottom: float
    open_time_ms: int
    # True once a later bar traded back into the zone.
    mitigated: bool
    # True once a later close went through the far edge of the zone.
    invalidated: bool
    mitigated_at_ms: int | None


@dataclass(frozen=True)
class StructureReport:
    """The zones for one window plus the nearest live gap on each side."""

    bars: int
    close: float
    fvgs: tuple[FairValueGap, ...]
    order_blocks: tuple[OrderBlock, ...]
    nearest_gap_above: FairValueGap | None
    nearest_gap_below: FairValueGap | None


def checked_displacement(value: float) -> float:
    if not MIN_DISPLACEMENT_ATR <= value <= MAX_DISPLACEMENT_ATR:
        raise ValidationError(
            "displacement_atr must be between "
            f"{MIN_DISPLACEMENT_ATR:g} and {MAX_DISPLACEMENT_ATR:g}"
        )
    return value


def build(
    candles: list[Candle],
    displacement_atr: float = DEFAULT_DISPLACEMENT_ATR,
) -> StructureReport:
    """Detect gaps and order blocks, tracking how later bars consumed them."""
    if not candles:
        return StructureReport(
            bars=0,
            close=0.0,
            fvgs=(),
            order_blocks=(),
            nearest_gap_above=None,
            nearest_gap_below=None,
        )

    gaps = tuple(_fair_value_gaps(candles))
    blocks = tuple(_order_blocks(candles, displacement_atr))
    close = candles[-1].close
    live = [gap for gap in gaps if not gap.mitigated]
    above = [gap for gap in live if gap.bottom >= close]
    below = [gap for gap in live if gap.top <= close]

    return StructureReport(
        bars=len(candles),
        close=close,
        fvgs=gaps,
        order_blocks=blocks,
        nearest_gap_above=(
            min(above, key=lambda gap: (gap.bottom - close, gap.open_time_ms))
            if above
            else None
        ),
        nearest_gap_below=(
            min(below, key=lambda gap: (close - gap.top, gap.open_time_ms))
            if below
            else None
        ),
    )


def _fair_value_gaps(candles: list[Candle]) -> list[FairValueGap]:
    gaps: list[FairValueGap] = []
    for index in range(2, len(candles)):
        candle = candles[index]
        first = candles[index - 2]
        if candle.low > first.high:
            gaps.append(
                _track_gap(
                    candles,
                    index,
                    kind="bullish",
                    bottom=first.high,
                    top=candle.low,
                )
            )
        elif candle.high < first.low:
            gaps.append(
                _track_gap(
                    candles,
                    index,
                    kind="bearish",
                    bottom=candle.high,
                    top=first.low,
                )
            )
    return gaps


def _track_gap(
    candles: list[Candle],
    index: int,
    kind: str,
    bottom: float,
    top: float,
) -> FairValueGap:
    """Measure how far later bars traded into a gap."""
    span = top - bottom
    touched_at: int | None = None
    deepest = top if kind == "bullish" else bottom
    for later in candles[index + 1 :]:
        if kind == "bullish":
            deepest = min(deepest, later.low)
            touched = later.low <= top
        else:
            deepest = max(deepest, later.high)
            touched = later.high >= bottom
        if touched and touched_at is None:
            touched_at = later.open_time_ms

    if span <= 0:
        filled_pct = 100.0
    elif kind == "bullish":
        filled_pct = min(max((top - deepest) / span, 0.0), 1.0) * 100.0
    else:
        filled_pct = min(max((deepest - bottom) / span, 0.0), 1.0) * 100.0

    return FairValueGap(
        kind=kind,
        top=top,
        bottom=bottom,
        open_time_ms=candles[index].open_time_ms,
        filled_pct=filled_pct,
        mitigated=touched_at is not None,
        filled=filled_pct >= 100.0,
        mitigated_at_ms=touched_at,
    )


def _order_blocks(candles: list[Candle], displacement_atr: float) -> list[OrderBlock]:
    atr = _atr_series(candles)
    blocks: list[OrderBlock] = []
    seen: set[int] = set()

    for index in range(1, len(candles)):
        average = atr[index]
        if average is None or average <= 0:
            continue
        candle = candles[index]
        body = abs(candle.close - candle.open)
        if body < displacement_atr * average:
            continue
        up = candle.close > candle.open

        for origin in range(index - 1, max(-1, index - 1 - ORDER_BLOCK_LOOKBACK), -1):
            candidate = candles[origin]
            opposite = candidate.close < candidate.open if up else candidate.close > candidate.open
            if not opposite:
                continue
            if origin not in seen:
                seen.add(origin)
                blocks.append(
                    _track_block(
                        candles,
                        index,
                        origin,
                        kind="bullish" if up else "bearish",
                    )
                )
            break
    return blocks


def _track_block(
    candles: list[Candle],
    displacement: int,
    origin: int,
    kind: str,
) -> OrderBlock:
    source = candles[origin]
    top, bottom = source.high, source.low
    touched_at: int | None = None
    invalidated = False
    for later in candles[displacement + 1 :]:
        if kind == "bullish":
            if later.low <= top and touched_at is None:
                touched_at = later.open_time_ms
            if later.close < bottom:
                invalidated = True
                break
        else:
            if later.high >= bottom and touched_at is None:
                touched_at = later.open_time_ms
            if later.close > top:
                invalidated = True
                break
    return OrderBlock(
        kind=kind,
        top=top,
        bottom=bottom,
        open_time_ms=source.open_time_ms,
        mitigated=touched_at is not None,
        invalidated=invalidated,
        mitigated_at_ms=touched_at,
    )


def _atr_series(candles: list[Candle]) -> list[float | None]:
    """Simple average true range ending at each bar, or None without history."""
    true_ranges: list[float] = []
    series: list[float | None] = []
    for index, candle in enumerate(candles):
        if index == 0:
            true_ranges.append(candle.high - candle.low)
            series.append(None)
            continue
        previous = candles[index - 1].close
        true_ranges.append(
            max(
                candle.high - candle.low,
                abs(candle.high - previous),
                abs(candle.low - previous),
            )
        )
        window = true_ranges[max(0, index - ATR_PERIOD + 1) : index + 1]
        series.append(sum(window) / len(window))
    return series
