"""Classic candlestick patterns.

Each bar is read as a body plus its upper and lower wicks, and multi-bar
patterns look back at the two bars before it. Patterns are not exclusive: a
small-bodied bar with a long lower wick can be both a doji and a hammer, and
every match is reported. The rules are pure and depend only on OHLC, so a fixed
window always yields the same hits.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass

from app.domain.models import Candle

# A body at most this share of the range reads as a doji.
DOJI_BODY_RATIO = 0.1

# A wick must be this many bodies long to dominate a candle.
DOMINANT_WICK_BODY_RATIO = 2.0


@dataclass(frozen=True)
class PatternHit:
    """One detected pattern on one bar."""

    open_time_ms: int
    pattern: str
    # "bullish", "bearish", or "neutral".
    direction: str
    price: float


def detect(candles: list[Candle]) -> tuple[PatternHit, ...]:
    """Every pattern hit in the window, ordered by bar time then name."""
    hits: list[PatternHit] = []

    for index, candle in enumerate(candles):
        span = _range(candle)
        body = _body(candle)

        if span > 0 and body <= span * DOJI_BODY_RATIO:
            hits.append(_hit(candle, "doji", "neutral"))

        if body > 0:
            if _lower_wick(candle) >= DOMINANT_WICK_BODY_RATIO * body and (
                _upper_wick(candle) <= body
            ):
                hits.append(_hit(candle, "hammer", "bullish"))
            if _upper_wick(candle) >= DOMINANT_WICK_BODY_RATIO * body and (
                _lower_wick(candle) <= body
            ):
                hits.append(_hit(candle, "shooting_star", "bearish"))

        if index >= 1:
            hits.extend(_engulfing(candles[index - 1], candle))

        if index >= 2:
            hits.extend(_three_bar(candles[index - 2 : index + 1]))

    return tuple(sorted(hits, key=lambda hit: (hit.open_time_ms, hit.pattern)))


def _engulfing(previous: Candle, candle: Candle) -> list[PatternHit]:
    if (
        _bearish(previous)
        and _bullish(candle)
        and candle.open <= previous.close
        and candle.close >= previous.open
    ):
        return [_hit(candle, "bullish_engulfing", "bullish")]
    if (
        _bullish(previous)
        and _bearish(candle)
        and candle.open >= previous.close
        and candle.close <= previous.open
    ):
        return [_hit(candle, "bearish_engulfing", "bearish")]
    return []


def _three_bar(window: list[Candle]) -> list[PatternHit]:
    first, middle, last = window
    hits: list[PatternHit] = []
    first_body = _body(first)
    midpoint = (first.open + first.close) / 2

    if (
        _bearish(first)
        and first_body > 0
        and _body(middle) <= first_body * 0.5
        and _bullish(last)
        and last.close > midpoint
    ):
        hits.append(_hit(last, "morning_star", "bullish"))

    if (
        _bullish(first)
        and first_body > 0
        and _body(middle) <= first_body * 0.5
        and _bearish(last)
        and last.close < midpoint
    ):
        hits.append(_hit(last, "evening_star", "bearish"))

    if _rising_run(window):
        hits.append(_hit(last, "three_white_soldiers", "bullish"))
    if _falling_run(window):
        hits.append(_hit(last, "three_black_crows", "bearish"))

    return hits


def _rising_run(window: list[Candle]) -> bool:
    """Three bullish bars, each closing higher and opening inside the last body."""
    if not all(_bullish(candle) for candle in window):
        return False
    for previous, candle in itertools.pairwise(window):
        if candle.close <= previous.close:
            return False
        if not min(previous.open, previous.close) <= candle.open <= max(
            previous.open, previous.close
        ):
            return False
    return True


def _falling_run(window: list[Candle]) -> bool:
    """Three bearish bars, each closing lower and opening inside the last body."""
    if not all(_bearish(candle) for candle in window):
        return False
    for previous, candle in itertools.pairwise(window):
        if candle.close >= previous.close:
            return False
        if not min(previous.open, previous.close) <= candle.open <= max(
            previous.open, previous.close
        ):
            return False
    return True


def _hit(candle: Candle, pattern: str, direction: str) -> PatternHit:
    return PatternHit(
        open_time_ms=candle.open_time_ms,
        pattern=pattern,
        direction=direction,
        price=candle.close,
    )


def _body(candle: Candle) -> float:
    return abs(candle.close - candle.open)


def _range(candle: Candle) -> float:
    return max(candle.high - candle.low, 0.0)


def _upper_wick(candle: Candle) -> float:
    return candle.high - max(candle.open, candle.close)


def _lower_wick(candle: Candle) -> float:
    return min(candle.open, candle.close) - candle.low


def _bullish(candle: Candle) -> bool:
    return candle.close > candle.open


def _bearish(candle: Candle) -> bool:
    return candle.close < candle.open
