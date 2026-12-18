"""Multi-timeframe structure alignment.

Each interval is analyzed on its own candles with the same swings and
structure engine as the chart, then weighted by duration: a daily trend
outweighs a one-minute wiggle. A timeframe with too little history is omitted
rather than scored flat - "no opinion" is not "range", and counting it as
range would dilute the consensus. Intervals whose trends disagree are named
explicitly, because that disagreement is the useful signal.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.domain import screening
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.price_action import structure, swings
from app.domain.price_action.models import MtfConsensus, MtfInterval, MtfReport

# Duration order is the weight order.
INTERVAL_ORDER = tuple(
    sorted(screening.INTERVAL_MS, key=lambda interval: screening.INTERVAL_MS[interval])
)

MIN_BARS = 30
MAX_BARS = 500
MAX_INTERVALS = 4
DEFAULT_INTERVALS = ("5m", "1h", "1d")
DEFAULT_BARS = 200

# A consensus inside this band has no direction.
CONSENSUS_THRESHOLD = 0.2
MAX_CONFLICTS = 3

_TREND_SCORE = {"up": 1.0, "down": -1.0, "range": 0.0}


def checked_intervals(intervals: Sequence[str]) -> list[str]:
    """De-duplicate the ladder and reject unsupported or too many intervals."""
    requested = list(dict.fromkeys(intervals))
    if not requested:
        raise ValidationError("at least one interval is required")
    if len(requested) > MAX_INTERVALS:
        raise ValidationError(f"at most {MAX_INTERVALS} intervals per request")
    for interval in requested:
        if interval not in INTERVAL_ORDER:
            raise ValidationError(f"unsupported interval: {interval}")
    return requested


def checked_bars(bars: int) -> int:
    if bars < MIN_BARS or bars > MAX_BARS:
        raise ValidationError(f"bars must be between {MIN_BARS} and {MAX_BARS}")
    return bars


def build(series: dict[str, list[Candle]]) -> MtfReport:
    """Analyze every supplied interval and weight them into one consensus."""
    ordered = [interval for interval in INTERVAL_ORDER if interval in series]
    weights = {interval: rank + 1 for rank, interval in enumerate(ordered)}

    rows: list[MtfInterval] = []
    for interval in ordered:
        candles = series[interval]
        if len(candles) < MIN_BARS:
            continue
        sequence = swings.detect(candles, swings.DEFAULT_LOOKBACK)
        report = structure.build(candles, sequence)
        rows.append(
            MtfInterval(
                interval=interval,
                bars=len(candles),
                trend=report.trend,
                last_event=report.events[-1].kind if report.events else None,
                bias=report.bias,
                score=_TREND_SCORE[report.trend],
            )
        )

    total_weight = sum(weights[row.interval] for row in rows)
    score = (
        round(sum(row.score * weights[row.interval] for row in rows) / total_weight, 4)
        if total_weight
        else 0.0
    )
    label = (
        "bullish"
        if score >= CONSENSUS_THRESHOLD
        else "bearish"
        if score <= -CONSENSUS_THRESHOLD
        else "mixed"
    )
    direction = 1 if label == "bullish" else -1 if label == "bearish" else 0
    aligned = sum(1 for row in rows if direction and row.score * direction > 0)

    return MtfReport(
        intervals=tuple(rows),
        consensus=MtfConsensus(
            score=score, label=label, aligned=aligned, total=len(rows)
        ),
        conflicts=_conflicts(rows),
    )


def _conflicts(rows: list[MtfInterval]) -> tuple[str, ...]:
    """Name opposing non-range trends, longest timeframe first."""
    found: list[str] = []
    for long_at in range(len(rows) - 1, -1, -1):
        longer = rows[long_at]
        if longer.trend == "range":
            continue
        for short_at in range(long_at):
            shorter = rows[short_at]
            if shorter.trend in ("range", longer.trend):
                continue
            found.append(
                f"{longer.interval} {longer.trend} while {shorter.interval} {shorter.trend}"
            )
            if len(found) == MAX_CONFLICTS:
                return tuple(found)
    return tuple(found)
