"""Anomaly radar: rank unusual market events across every tracked symbol.

Every detector compares a series' newest observation with the distribution of
the bars before it, so a hit means "unusual for this symbol", not "big number".
The math is pure and runs over one tenant-scoped candle read, which keeps a
radar refresh to a single storage query and makes a fixed window produce a
fixed ranking.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass

from app.domain.models import Candle, LargePrint

# Bars in the reference distribution a detector compares against.
WINDOW = 20
# A z-score needs a distribution to be meaningful; fewer samples report nothing.
MIN_SAMPLES = 10
MAX_HITS = 100
DEFAULT_SIGMA = 2.5

KINDS = (
    "volume_spike",
    "volatility_burst",
    "price_jump",
    "spread_blowout",
    "large_print",
)


@dataclass(frozen=True)
class AnomalyHit:
    """One unusual observation, scored against its own recent history."""

    symbol: str
    kind: str
    open_time_ms: int
    price: float
    value: float
    mean: float
    stddev: float
    score: float
    severity: str

    @property
    def key(self) -> tuple[str, str, int]:
        return (self.symbol, self.kind, self.open_time_ms)


def scan(
    series: dict[str, list[Candle]],
    *,
    sigma: float = DEFAULT_SIGMA,
    benchmark: str | None = None,
    prints: dict[str, list[LargePrint]] | None = None,
    window: int = WINDOW,
    max_hits: int = MAX_HITS,
) -> list[AnomalyHit]:
    """Run every detector and return the ranked hits.

    ``series`` is one symbol's candles per key (as the screener read returns
    them), ``benchmark`` enables the cross-symbol spread detector, and
    ``prints`` enables the large-print detector for the symbols it covers.
    """
    hits: list[AnomalyHit] = []
    for symbol, candles in series.items():
        hits.extend(_symbol_hits(symbol, candles, sigma, window))
    if benchmark:
        hits.extend(_spread_hits(series, benchmark, sigma, window))
    for symbol, rows in (prints or {}).items():
        hit = _print_hit(symbol, rows, sigma, window)
        if hit is not None:
            hits.append(hit)

    hits.sort(key=lambda hit: (-abs(hit.score), hit.symbol, hit.kind))
    return hits[:max_hits]


async def stream_hits(
    scan: Callable[[], Awaitable[list[AnomalyHit]]],
    *,
    every_seconds: float = 5.0,
    once: bool = False,
    max_cycles: int | None = None,
    sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
) -> AsyncIterator[list[AnomalyHit]]:
    """Yield only hits not already sent on this stream.

    A hit stays in the ranked scan for as long as its bar is the newest, so the
    connection remembers what it sent instead of repeating it every cycle.
    ``once`` and ``max_cycles`` bound the loop for tests and one-shot callers.
    """
    seen: set[tuple[str, str, int]] = set()
    cycles = 0
    while True:
        hits = await scan()
        fresh = [hit for hit in hits if hit.key not in seen]
        for hit in fresh:
            seen.add(hit.key)
        yield fresh
        cycles += 1
        if once or (max_cycles is not None and cycles >= max_cycles):
            return
        await sleep(every_seconds)


def _severity(score: float, sigma: float) -> str:
    return "extreme" if abs(score) >= sigma * 2 else "high"


def _zscore(values: list[float], window: int) -> tuple[float, float, float] | None:
    """Z-score of the newest value against the ``window`` before it.

    The newest value is excluded from the reference distribution so an anomaly
    is measured against normal behavior rather than against itself. A flat
    history has no spread, so it reports nothing instead of dividing by zero.
    """
    history = values[-(window + 1) : -1]
    if len(history) < MIN_SAMPLES:
        return None
    mean = sum(history) / len(history)
    variance = sum((value - mean) ** 2 for value in history) / len(history)
    std = math.sqrt(variance)
    if std == 0:
        return None
    return (values[-1] - mean) / std, mean, std


def _symbol_hits(
    symbol: str, candles: list[Candle], sigma: float, window: int
) -> list[AnomalyHit]:
    if len(candles) < MIN_SAMPLES + 1:
        return []

    volumes = [candle.volume for candle in candles]
    ranges = [
        (candle.high - candle.low) / candle.close * 100.0 if candle.close > 0 else 0.0
        for candle in candles
    ]
    returns = [0.0]
    for index in range(1, len(candles)):
        previous = candles[index - 1].close
        returns.append(
            (candles[index].close - previous) / previous * 100.0
            if previous > 0
            else 0.0
        )

    hits: list[AnomalyHit] = []
    last = candles[-1]
    for kind, values in (
        ("volume_spike", volumes),
        ("volatility_burst", ranges),
        ("price_jump", returns),
    ):
        stat = _zscore(values, window)
        if stat is None:
            continue
        score, mean, std = stat
        if abs(score) < sigma:
            continue
        hits.append(
            AnomalyHit(
                symbol=symbol,
                kind=kind,
                open_time_ms=last.open_time_ms,
                price=last.close,
                value=values[-1],
                mean=mean,
                stddev=std,
                score=score,
                severity=_severity(score, sigma),
            )
        )
    return hits


def _spread_hits(
    series: dict[str, list[Candle]],
    benchmark: str,
    sigma: float,
    window: int,
) -> list[AnomalyHit]:
    """Flag a symbol whose spread over the benchmark jumps out of its history.

    Only candles with identical open times are paired, and the spread is the
    same basis-point form the spread alert comparators use.
    """
    base = {candle.open_time_ms: candle.close for candle in series.get(benchmark, [])}
    if not base:
        return []

    hits: list[AnomalyHit] = []
    for symbol, candles in series.items():
        if symbol == benchmark:
            continue
        spreads = [
            (
                candle.open_time_ms,
                (candle.close - base[candle.open_time_ms])
                / base[candle.open_time_ms]
                * 10000.0,
                candle.close,
            )
            for candle in candles
            if base.get(candle.open_time_ms, 0) > 0
        ]
        if not spreads:
            continue
        stat = _zscore([spread for _, spread, _ in spreads], window)
        if stat is None:
            continue
        score, mean, std = stat
        if abs(score) < sigma:
            continue
        last_time, last_spread, last_close = spreads[-1]
        hits.append(
            AnomalyHit(
                symbol=symbol,
                kind="spread_blowout",
                open_time_ms=last_time,
                price=last_close,
                value=last_spread,
                mean=mean,
                stddev=std,
                score=score,
                severity=_severity(score, sigma),
            )
        )
    return hits


def _print_hit(
    symbol: str, prints: list[LargePrint], sigma: float, window: int
) -> AnomalyHit | None:
    if not prints:
        return None
    stat = _zscore([row.notional for row in prints], window)
    if stat is None:
        return None
    score, mean, std = stat
    if abs(score) < sigma:
        return None
    newest = prints[-1]
    return AnomalyHit(
        symbol=symbol,
        kind="large_print",
        open_time_ms=newest.ts_ms,
        price=newest.price,
        value=newest.notional,
        mean=mean,
        stddev=std,
        score=score,
        severity=_severity(score, sigma),
    )
