"""Alternative chart forms: Heikin-Ashi, Renko, and Kagi.

The raw candle series is authoritative, but each of these forms filters it
differently, and traders read them for different reasons:

- Heikin-Ashi smooths each bar into the average of the last one and this
  one, so a run of same-colored bars is a trend and a color flip is the
  first warning of a turn.
- Renko ignores time entirely: a brick is only drawn when price moves a
  fixed distance from the last brick's close, so noise smaller than a brick
  disappears and support/resistance reads as clean steps.
- Kagi draws one line that changes direction only after a fixed reversal,
  and the line's thickness changes when the price exceeds the previous
  extreme, marking yang (demand won) against yin (supply won).

Every transform is deterministic and pure. Renko and Kagi need a size for
their threshold, so a percentage of the first usable close is used unless
the caller asks for another one, and the derived absolute size is reported
back so the output can be interpreted without re-deriving it.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle

KINDS = ("heikin-ashi", "renko", "kagi")
DEFAULT_KIND = "heikin-ashi"

DEFAULT_BRICK_PCT = 1.0
DEFAULT_REVERSAL_PCT = 1.0
MIN_PCT = 0.01
MAX_PCT = 20.0

# Renko bricks can multiply a candle window; keep the newest ones only.
MAX_BARS = 1000


@dataclass(frozen=True)
class TransformedBar:
    """One output bar; direction is set for Renko bricks and Kagi segments."""

    open_time_ms: int
    open: float
    high: float
    low: float
    close: float
    direction: str | None


@dataclass(frozen=True)
class ChartTransform:
    """The transformed series plus the parameters it was built with."""

    kind: str
    source_bars: int
    output_bars: int
    truncated: bool
    brick_size: float | None
    reversal_size: float | None
    bars: tuple[TransformedBar, ...]


def checked_kind(kind: str) -> str:
    """Normalize a chart kind or reject it."""
    normalized = kind.strip().lower()
    if normalized not in KINDS:
        raise ValidationError(f"kind must be one of {', '.join(KINDS)}")
    return normalized


def checked_pct(value: float, name: str) -> float:
    """Reject a brick or reversal percentage outside the supported range."""
    if not MIN_PCT <= value <= MAX_PCT:
        raise ValidationError(f"{name} must be between {MIN_PCT:g} and {MAX_PCT:g}")
    return value


def build(
    candles: list[Candle],
    kind: str = DEFAULT_KIND,
    brick_pct: float = DEFAULT_BRICK_PCT,
    reversal_pct: float = DEFAULT_REVERSAL_PCT,
) -> ChartTransform:
    """Transform one candle window into the requested chart form."""
    if kind == "heikin-ashi":
        bars = _heikin_ashi(candles)
        brick = None
        reversal = None
    elif kind == "renko":
        brick = (candles[0].close * brick_pct / 100) if candles and candles[0].close > 0 else None
        bars = _renko(candles, brick) if brick else ()
        reversal = None
    else:
        reversal = (
            candles[0].close * reversal_pct / 100
            if candles and candles[0].close > 0
            else None
        )
        bars = _kagi(candles, reversal) if reversal else ()
        brick = None

    truncated = len(bars) > MAX_BARS
    kept = bars[-MAX_BARS:]
    return ChartTransform(
        kind=kind,
        source_bars=len(candles),
        output_bars=len(kept),
        truncated=truncated,
        brick_size=brick,
        reversal_size=reversal,
        bars=tuple(kept),
    )


def _heikin_ashi(candles: list[Candle]) -> list[TransformedBar]:
    bars: list[TransformedBar] = []
    previous_open: float | None = None
    previous_close: float | None = None
    for candle in candles:
        close = (candle.open + candle.high + candle.low + candle.close) / 4
        if previous_open is None or previous_close is None:
            open_ = (candle.open + candle.close) / 2
        else:
            open_ = (previous_open + previous_close) / 2
        bars.append(
            TransformedBar(
                open_time_ms=candle.open_time_ms,
                open=open_,
                high=max(candle.high, open_, close),
                low=min(candle.low, open_, close),
                close=close,
                direction=None,
            )
        )
        previous_open = open_
        previous_close = close
    return bars


def _renko(candles: list[Candle], brick: float) -> list[TransformedBar]:
    bars: list[TransformedBar] = []
    anchor = candles[0].close
    for candle in candles[1:]:
        while candle.close >= anchor + brick:
            bars.append(
                TransformedBar(
                    open_time_ms=candle.open_time_ms,
                    open=anchor,
                    high=anchor + brick,
                    low=anchor,
                    close=anchor + brick,
                    direction="up",
                )
            )
            anchor += brick
        while candle.close <= anchor - brick:
            bars.append(
                TransformedBar(
                    open_time_ms=candle.open_time_ms,
                    open=anchor,
                    high=anchor,
                    low=anchor - brick,
                    close=anchor - brick,
                    direction="down",
                )
            )
            anchor -= brick
    return bars


def _kagi(candles: list[Candle], reversal: float) -> list[TransformedBar]:
    if not candles:
        return []
    bars: list[TransformedBar] = []
    line_start = candles[0].close
    extreme = line_start
    direction = "up"
    for candle in candles[1:]:
        close = candle.close
        if direction == "up":
            if close > extreme:
                extreme = close
            elif close <= extreme - reversal:
                bars.append(_segment(line_start, extreme, direction, candle.open_time_ms))
                direction = "down"
                line_start = extreme
                extreme = close
        else:
            if close < extreme:
                extreme = close
            elif close >= extreme + reversal:
                bars.append(_segment(line_start, extreme, direction, candle.open_time_ms))
                direction = "up"
                line_start = extreme
                extreme = close
    bars.append(_segment(line_start, extreme, direction, candles[-1].open_time_ms))
    return bars


def _segment(
    open_: float, close: float, direction: str, open_time_ms: int
) -> TransformedBar:
    return TransformedBar(
        open_time_ms=open_time_ms,
        open=open_,
        high=max(open_, close),
        low=min(open_, close),
        close=close,
        direction=direction,
    )
