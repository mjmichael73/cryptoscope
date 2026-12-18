"""Frozen value objects for the price-action report."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Swing:
    """One confirmed swing pivot, labeled against the previous same-kind pivot."""

    # "high" or "low".
    kind: str
    price: float
    open_time_ms: int
    # The bar that completes the right half of the fractal window; the pivot is
    # not usable before this time.
    confirmed_at_ms: int
    # "HH", "HL", "LH", "LL", or None for the first pivot of its kind or a tie.
    label: str | None


@dataclass(frozen=True)
class PatternPoint:
    """One anchor of a drawn pattern or trendline."""

    open_time_ms: int
    price: float


@dataclass(frozen=True)
class ConfluenceFactor:
    """One nearby analysis object that reinforces (or contradicts) an anchor."""

    # "levels", "smc", "fibonacci", "candle", or "mtf".
    source: str
    detail: str
    distance_pct: float
    # The source's own directional meaning: "bullish", "bearish", or "neutral".
    direction: str


@dataclass(frozen=True)
class StructureEvent:
    """One candle close through a confirmed swing level."""

    # "bos" (break of structure, with the trend) or "choch" (change of character).
    kind: str
    # "bullish" or "bearish".
    direction: str
    level: float
    # The broken swing and the candle that closed through it.
    swing_time_ms: int
    open_time_ms: int
    close: float
    confluence: tuple[ConfluenceFactor, ...] = ()


@dataclass(frozen=True)
class StructureReport:
    """Trend state plus the labeled swings and breaks behind it."""

    # "up", "down", or "range".
    trend: str
    # "bullish", "bearish", or "neutral".
    bias: str
    swings: tuple[Swing, ...]
    events: tuple[StructureEvent, ...]


@dataclass(frozen=True)
class ChartPattern:
    """One detected classical pattern and its lifecycle state."""

    name: str
    # "reversal", "continuation", or "bilateral".
    family: str
    # "bullish", "bearish", or "neutral" while a bilateral shape is forming.
    direction: str
    # "forming", "confirmed", or "invalidated".
    status: str
    points: tuple[PatternPoint, ...]
    trigger: float | None
    invalidation: float | None
    target: float | None
    breakout_ms: int | None
    touches: int
    confluence: tuple[ConfluenceFactor, ...] = ()


@dataclass(frozen=True)
class Trendline:
    """One fitted support or resistance line with its parallel channel."""

    # "support" or "resistance".
    kind: str
    slope_per_bar: float
    start_ms: int
    end_ms: int
    points: tuple[PatternPoint, ...]
    touches: int
    broken: bool
    broken_at_ms: int | None
    # Distance from the primary line to the parallel channel line.
    channel_offset: float | None
    channel_points: tuple[PatternPoint, ...]


@dataclass(frozen=True)
class MtfInterval:
    """One timeframe's structural reading."""

    interval: str
    bars: int
    # "up", "down", or "range".
    trend: str
    # The most recent structure event kind, if any.
    last_event: str | None
    bias: str
    # +1 for an uptrend, -1 for a downtrend, 0 for a range.
    score: float


@dataclass(frozen=True)
class MtfConsensus:
    """Duration-weighted agreement across the intervals."""

    score: float
    # "bullish", "bearish", or "mixed".
    label: str
    aligned: int
    total: int


@dataclass(frozen=True)
class MtfReport:
    """Per-interval structure plus the consensus and its conflicts."""

    intervals: tuple[MtfInterval, ...]
    consensus: MtfConsensus
    conflicts: tuple[str, ...]


@dataclass(frozen=True)
class PriceActionReport:
    """The complete price-action read for one candle window."""

    bars: int
    close: float
    structure: StructureReport
    patterns: tuple[ChartPattern, ...]
    trendlines: tuple[Trendline, ...]
    mtf: MtfReport
    # The resolved window; the service fills these after reading.
    from_ms: int = 0
    to_ms: int = 0
