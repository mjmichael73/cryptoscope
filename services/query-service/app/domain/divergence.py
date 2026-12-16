"""RSI divergence detection.

A divergence is a disagreement between price and momentum at two consecutive
swing pivots of the same type. Pivots are confirmed, not live: a swing high
needs ``right`` bars after it that stayed below, so the newest bars can never
create a pivot that a later bar would invalidate.

Four kinds, from the price and RSI directions between the two pivots:

- ``bearish_regular``: higher price high, lower RSI high (momentum fading).
- ``bullish_regular``: lower price low, higher RSI low (selling exhausting).
- ``bearish_hidden``: lower price high, higher RSI high (downtrend resuming).
- ``bullish_hidden``: higher price low, lower RSI low (uptrend resuming).

Strength is the RSI gap scaled by recency, so a fresh, large disagreement
outranks an old, small one.
"""

from __future__ import annotations

from dataclasses import dataclass

from cryptoscope_shared.indicators import rsi_series

from app.domain.models import Candle

DEFAULT_PERIOD = 14
DEFAULT_LEFT = 3
DEFAULT_RIGHT = 2
MAX_PERIOD = 100
MAX_SWING = 50
DEFAULT_MAX_AGE_BARS = 50
MAX_AGE_BARS = 500
MAX_RADAR_ROWS = 200
# A gap this wide in RSI already scores full marks before recency.
FULL_CREDIT_RSI_GAP = 15.0


@dataclass(frozen=True)
class Pivot:
    index: int
    time_ms: int
    price: float
    rsi: float
    kind: str  # "high" or "low"


@dataclass(frozen=True)
class Divergence:
    """One confirmed disagreement at a pivot."""

    kind: str
    time_ms: int
    index: int
    price: float
    rsi: float
    previous_time_ms: int
    price_delta: float
    rsi_delta: float
    strength: float


def checked_period(period: int) -> int:
    if period < 2 or period > MAX_PERIOD:
        raise ValueError(f"period must be between 2 and {MAX_PERIOD}")
    return period


def checked_swing(value: int, name: str) -> int:
    if value < 1 or value > MAX_SWING:
        raise ValueError(f"{name} must be between 1 and {MAX_SWING}")
    return value


def checked_max_age(max_age_bars: int) -> int:
    if max_age_bars < 1 or max_age_bars > MAX_AGE_BARS:
        raise ValueError(f"max_age_bars must be between 1 and {MAX_AGE_BARS}")
    return max_age_bars


def checked_limit(limit: int) -> int:
    if limit < 1 or limit > MAX_RADAR_ROWS:
        raise ValueError(f"limit must be between 1 and {MAX_RADAR_ROWS}")
    return limit


@dataclass(frozen=True)
class RadarHit:
    """The newest divergence for one symbol, ready for a ranked list."""

    symbol: str
    kind: str
    time_ms: int
    index: int
    price: float
    rsi: float
    price_delta: float
    rsi_delta: float
    strength: float
    bars_ago: int

    @property
    def direction(self) -> str:
        return "bullish" if self.kind.startswith("bullish") else "bearish"


def strength(rsi_delta: float, age_bars: int) -> float:
    """A 0-100 score: the RSI gap, discounted by how old the pivot is."""
    recency = 1.0 / (1.0 + max(age_bars, 0) / 10.0)
    gap = min(abs(rsi_delta) / FULL_CREDIT_RSI_GAP, 1.0)
    return round(gap * recency * 100.0, 2)


def _pivots(
    candles: list[Candle], rsi: list[float | None], left: int, right: int
) -> list[Pivot]:
    pivots: list[Pivot] = []
    for index in range(left, len(candles) - right):
        value = rsi[index]
        if value is None:
            continue
        neighbours = candles[index - left : index + right + 1]
        current = candles[index]
        # Independent checks, not elif: an outside (engulfing) bar can be a
        # strict swing high and a strict swing low at once, and dropping the
        # low would hide every low-side divergence at that bar.
        if current.high >= max(c.high for c in neighbours) and sum(
            1 for c in neighbours if c.high == current.high
        ) == 1:
            pivots.append(Pivot(index, current.open_time_ms, current.high, value, "high"))
        if current.low <= min(c.low for c in neighbours) and sum(
            1 for c in neighbours if c.low == current.low
        ) == 1:
            pivots.append(Pivot(index, current.open_time_ms, current.low, value, "low"))
    return pivots


def _kind(previous: Pivot, current: Pivot) -> str | None:
    price_up = current.price > previous.price
    rsi_up = current.rsi > previous.rsi
    if previous.kind == "high":
        if price_up and not rsi_up:
            return "bearish_regular"
        if not price_up and rsi_up:
            return "bearish_hidden"
        return None
    if not price_up and rsi_up:
        return "bullish_regular"
    if price_up and not rsi_up:
        return "bullish_hidden"
    return None


def detect(
    candles: list[Candle],
    period: int = DEFAULT_PERIOD,
    left: int = DEFAULT_LEFT,
    right: int = DEFAULT_RIGHT,
) -> tuple[Divergence, ...]:
    """Every confirmed divergence in the window, oldest first."""
    period = checked_period(period)
    left = checked_swing(left, "left")
    right = checked_swing(right, "right")

    rsi = rsi_series([candle.close for candle in candles], period)
    pivots = _pivots(candles, rsi, left, right)
    last_seen: dict[str, Pivot] = {}
    found: list[Divergence] = []
    newest = len(candles) - 1
    for pivot in pivots:
        previous = last_seen.get(pivot.kind)
        last_seen[pivot.kind] = pivot
        if previous is None:
            continue
        kind = _kind(previous, pivot)
        if kind is None:
            continue
        rsi_delta = pivot.rsi - previous.rsi
        found.append(
            Divergence(
                kind=kind,
                time_ms=pivot.time_ms,
                index=pivot.index,
                price=pivot.price,
                rsi=round(pivot.rsi, 2),
                previous_time_ms=previous.time_ms,
                price_delta=round(pivot.price - previous.price, 6),
                rsi_delta=round(rsi_delta, 2),
                strength=strength(rsi_delta, newest - pivot.index),
            )
        )
    return tuple(found)


def radar(
    series: dict[str, list[Candle]],
    period: int = DEFAULT_PERIOD,
    left: int = DEFAULT_LEFT,
    right: int = DEFAULT_RIGHT,
    max_age_bars: int = DEFAULT_MAX_AGE_BARS,
    limit: int = MAX_RADAR_ROWS,
) -> tuple[RadarHit, ...]:
    """Scan every symbol and keep its newest divergence, ranked.

    A symbol with several hits reports only the newest, because the radar
    answers "what is diverging right now" rather than listing history. Hits
    older than ``max_age_bars`` are dropped so a stale pivot cannot top the
    list, and ties on strength sort by symbol so a fixed input ranks the same
    way every time.
    """
    max_age_bars = checked_max_age(max_age_bars)
    limit = checked_limit(limit)

    rows: list[RadarHit] = []
    for symbol, candles in series.items():
        if len(candles) < period + left + right:
            continue
        hits = detect(candles, period, left, right)
        if not hits:
            continue
        newest = hits[-1]
        bars_ago = len(candles) - 1 - newest.index
        if bars_ago > max_age_bars:
            continue
        rows.append(
            RadarHit(
                symbol=symbol,
                kind=newest.kind,
                time_ms=newest.time_ms,
                index=newest.index,
                price=newest.price,
                rsi=newest.rsi,
                price_delta=newest.price_delta,
                rsi_delta=newest.rsi_delta,
                strength=newest.strength,
                bars_ago=bars_ago,
            )
        )
    rows.sort(key=lambda row: (-row.strength, row.symbol))
    return tuple(rows[:limit])
