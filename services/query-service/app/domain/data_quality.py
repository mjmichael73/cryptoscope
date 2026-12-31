"""Candle data-quality audit.

A candle series is only as trustworthy as its grid. Indicators, backtests, and
alert evaluation all assume one bar per interval with no holes, so this module
compares each symbol's stored candles against the expected interval grid and
reports what is missing or suspect:

- coverage: stored bars over the span from the first to the last bar;
- gaps: runs of missing bars, their count, total, and longest run;
- duplicates: repeated open times (harmless for a ReplacingMergeTree read but
  still a signal that something is writing twice);
- zero-volume bars, which usually mean an empty aggregation rather than a
  quiet market;
- staleness: the newest bar is older than a tolerance against a reference
  time.

Nothing here modifies data; the audit only describes it.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass

from app.domain.models import Candle

# Statuses, worst last. A series is `empty`, `ok`, `degraded`, or `stale`.
STATUSES = ("ok", "degraded", "stale", "empty")

MAX_ROWS = 200
# A series is stale when its newest bar is more than this many intervals old
# relative to the reference time; one interval of lag is normal (the bar that
# just closed may not be written yet).
STALE_AFTER_INTERVALS = 2
MIN_COVERAGE = 0.0
MAX_COVERAGE = 100.0
WORST_ROWS = 5


@dataclass(frozen=True)
class SeriesAudit:
    """One symbol's grid check."""

    symbol: str
    bars: int
    expected_bars: int
    missing_bars: int
    gap_count: int
    max_gap_ms: int
    duplicates: int
    off_grid: int
    zero_volume: int
    coverage_pct: float
    stale: bool
    stale_after_ms: int
    status: str


@dataclass(frozen=True)
class QualityReport:
    """Every audited series plus the summary across them."""

    step_ms: int
    symbols: int
    healthy: int
    degraded: int
    stale: int
    empty: int
    total_bars: int
    total_missing: int
    rows: tuple[SeriesAudit, ...]
    worst: tuple[SeriesAudit, ...]


def checked_min_coverage(value: float) -> float:
    if not MIN_COVERAGE <= value <= MAX_COVERAGE:
        raise ValueError(f"min_coverage_pct must be between {MIN_COVERAGE} and {MAX_COVERAGE}")
    return value


def checked_limit(limit: int) -> int:
    if limit < 1 or limit > MAX_ROWS:
        raise ValueError(f"limit must be between 1 and {MAX_ROWS}")
    return limit


def audit_series(
    symbol: str,
    candles: list[Candle],
    step_ms: int,
    now_ms: int | None = None,
) -> SeriesAudit:
    """Compare one symbol's candles with the expected interval grid.

    The grid is anchored on the first bar, so a late start is not a gap; only
    holes between stored bars are. When ``now_ms`` is given, the newest bar is
    also checked for staleness.
    """
    if not candles:
        return SeriesAudit(
            symbol, 0, 0, 0, 0, 0, 0, 0, 0, 0.0, False, 0, "empty"
        )

    times = [candle.open_time_ms for candle in candles]
    first, last = min(times), max(times)
    unique = sorted(set(times))
    expected = (last - first) // step_ms + 1
    # A timestamp that is not a whole number of steps from the first bar
    # cannot fill a grid position; counting it as stored would push coverage
    # above 100 and missing below zero, hiding exactly the corruption the
    # audit exists to find.
    off_grid = sum(1 for moment in unique if (moment - first) % step_ms != 0)
    aligned = len(unique) - off_grid
    missing = max(expected - aligned, 0)
    gap_count = 0
    max_gap_ms = 0
    for previous, current in itertools.pairwise(unique):
        gap = current - previous
        if gap > step_ms:
            gap_count += 1
            max_gap_ms = max(max_gap_ms, gap)

    stale_after_ms = STALE_AFTER_INTERVALS * step_ms
    stale = now_ms is not None and now_ms - last > stale_after_ms
    coverage = min(aligned / expected * 100.0, 100.0) if expected else 0.0
    status = (
        "stale"
        if stale
        else "degraded"
        if missing > 0 or off_grid > 0 or len(times) != len(unique)
        else "ok"
    )
    return SeriesAudit(
        symbol=symbol,
        bars=len(candles),
        expected_bars=expected,
        missing_bars=missing,
        gap_count=gap_count,
        max_gap_ms=max_gap_ms,
        duplicates=len(times) - len(unique),
        off_grid=off_grid,
        zero_volume=sum(1 for candle in candles if candle.volume <= 0),
        coverage_pct=round(coverage, 2),
        stale=stale,
        stale_after_ms=stale_after_ms,
        status=status,
    )


def build(
    series: dict[str, list[Candle]],
    step_ms: int,
    now_ms: int | None = None,
    min_coverage_pct: float = MIN_COVERAGE,
    limit: int = MAX_ROWS,
) -> QualityReport:
    """Audit every symbol, summarize, and rank the worst series.

    ``min_coverage_pct`` filters the returned rows but not the summary, so a
    caller can ask for only the suspicious series while still seeing how many
    were scanned. ``worst`` is always the lowest-coverage non-empty series.
    """
    min_coverage_pct = checked_min_coverage(min_coverage_pct)
    limit = checked_limit(limit)

    audits = [
        audit_series(symbol, candles, step_ms, now_ms)
        for symbol, candles in series.items()
    ]
    filtered = tuple(
        audit
        for audit in audits
        if audit.status == "empty" or audit.coverage_pct >= min_coverage_pct
    )
    non_empty = [audit for audit in audits if audit.status != "empty"]
    worst = tuple(
        sorted(non_empty, key=lambda audit: (audit.coverage_pct, audit.symbol))[
            :WORST_ROWS
        ]
    )
    return QualityReport(
        step_ms=step_ms,
        symbols=len(audits),
        healthy=sum(1 for audit in audits if audit.status == "ok"),
        degraded=sum(1 for audit in audits if audit.status == "degraded"),
        stale=sum(1 for audit in audits if audit.status == "stale"),
        empty=sum(1 for audit in audits if audit.status == "empty"),
        total_bars=sum(audit.bars for audit in audits),
        total_missing=sum(audit.missing_bars for audit in audits),
        rows=filtered[:limit],
        worst=worst,
    )
