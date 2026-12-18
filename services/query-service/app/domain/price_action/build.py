"""Assemble the complete price-action report for one candle window.

The window is read once. Every section is derived from the same swing list so
the structure labels, the patterns, and the trendlines cannot disagree about
which pivots exist. Sections are capped newest-first: a report is for reading
the current chart, and an uncapped history would bloat the payload without
telling the trader anything the recent part does not.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import TypeVar

from app.domain.models import Candle
from app.domain.price_action import (
    chart_patterns,
    confluence,
    mtf,
    structure,
    swings,
    trendlines,
)
from app.domain.price_action.models import (
    ChartPattern,
    PriceActionReport,
    StructureEvent,
    StructureReport,
)

MAX_SWINGS = 200
MAX_EVENTS = 50
MAX_PATTERNS = 20
MAX_TRENDLINES = 6

# The default chart window when a caller gives no range: enough bars for
# structure and patterns to be meaningful, well inside the 5,000-bar cap.
DEFAULT_WINDOW_BARS = 500


def assemble(
    candles: Sequence[Candle],
    mtf_series: dict[str, list[Candle]] | None = None,
    lookback: int = swings.DEFAULT_LOOKBACK,
    tolerance_pct: float = chart_patterns.DEFAULT_TOLERANCE_PCT,
) -> PriceActionReport:
    """Run every detector over one window and cap the result."""
    mtf_report = mtf.build(mtf_series or {})
    if not candles:
        return PriceActionReport(
            bars=0,
            close=0.0,
            structure=StructureReport(trend="range", bias="neutral", swings=(), events=()),
            patterns=(),
            trendlines=(),
            mtf=mtf_report,
        )

    sequence = swings.detect(candles, lookback)
    structure_report = structure.build(candles, sequence)
    context = confluence.context(candles, mtf_report.consensus.label)

    patterns = _annotate_patterns(
        chart_patterns.detect(candles, sequence, tolerance_pct), context
    )
    events = _annotate_events(structure_report.events, context)

    return PriceActionReport(
        bars=len(candles),
        close=candles[-1].close,
        structure=StructureReport(
            trend=structure_report.trend,
            bias=structure_report.bias,
            swings=_cap(sequence, MAX_SWINGS),
            events=_cap(events, MAX_EVENTS),
        ),
        patterns=_cap(patterns, MAX_PATTERNS),
        trendlines=_cap(
            trendlines.fit(candles, sequence, tolerance_pct), MAX_TRENDLINES
        ),
        mtf=mtf_report,
    )


def _annotate_patterns(
    patterns: Sequence[ChartPattern], context: confluence.ConfluenceContext
) -> list[ChartPattern]:
    return [
        replace(
            pattern,
            confluence=confluence.factors(
                context,
                pattern.breakout_ms or pattern.points[-1].open_time_ms,
                pattern.trigger if pattern.trigger is not None else pattern.points[-1].price,
            ),
        )
        for pattern in patterns
    ]


def _annotate_events(
    events: Sequence[StructureEvent], context: confluence.ConfluenceContext
) -> list[StructureEvent]:
    return [
        replace(
            event,
            confluence=confluence.factors(context, event.open_time_ms, event.level),
        )
        for event in events
    ]


Items = TypeVar("Items")


def _cap(items: Sequence[Items], limit: int) -> tuple[Items, ...]:
    """Keep the newest entries, preserving their order."""
    return tuple(items[-limit:]) if len(items) > limit else tuple(items)
