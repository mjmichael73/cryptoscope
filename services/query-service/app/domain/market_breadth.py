"""Market breadth snapshot for a bounded symbol set.

Pure and stateless: given candles per symbol, it classifies each symbol as an
advancer/decliner/unchanged over the window and aggregates counts and leaders.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.models import Candle

MAX_SYMBOLS = 30
DEFAULT_LOOKBACK_DAYS = 1
MAX_LOOKBACK_DAYS = 30
INTERVAL_MS = {
    "1m": 60_000,
    "5m": 300_000,
    "1h": 3_600_000,
    "1d": 86_400_000,
}


@dataclass(frozen=True)
class BreadthMover:
    symbol: str
    return_pct: float
    close: float
    volume: float


@dataclass(frozen=True)
class MarketBreadth:
    interval: str
    lookback_days: int
    from_ms: int
    to_ms: int
    symbols_evaluated: int
    advancers: int
    decliners: int
    unchanged: int
    avg_return_pct: float | None
    total_volume: float
    top_gainer: BreadthMover | None
    top_loser: BreadthMover | None


def bounded_from_ms(to_ms: int, interval: str, lookback_days: int) -> int:
    step = INTERVAL_MS.get(interval)
    if step is None:
        return 0
    bars_per_day = max(1, (24 * 60 * 60 * 1000) // step)
    # pad by one bar so the window has a base
    bars = lookback_days * bars_per_day + 1
    return max(0, to_ms - bars * step)


def _return_pct(candles: list[Candle], lookback_days: int, interval: str) -> tuple[float | None, float, float]:
    ordered = sorted(candles, key=lambda c: c.open_time_ms)
    if not ordered:
        return None, 0.0, 0.0
    latest = ordered[-1]
    step = INTERVAL_MS.get(interval, 3_600_000)
    bars_per_day = max(1, (24 * 60 * 60 * 1000) // step)
    target = lookback_days * bars_per_day
    idx = max(0, len(ordered) - 1 - target)
    base = ordered[idx].close
    ret = ((latest.close - base) / base) * 100.0 if base > 0 else None
    volume = sum(c.volume for c in ordered[idx + 1 :]) if len(ordered) > 1 else latest.volume
    return ret, latest.close, volume


def build(
    symbols: list[str],
    candles_by_symbol: dict[str, list[Candle]],
    interval: str,
    lookback_days: int,
    from_ms: int,
    to_ms: int,
) -> MarketBreadth:
    evaluated: list[BreadthMover] = []
    total_volume = 0.0
    for symbol in symbols:
        ret, close, volume = _return_pct(candles_by_symbol.get(symbol, []), lookback_days, interval)
        total_volume += volume
        if ret is None:
            continue
        evaluated.append(BreadthMover(symbol=symbol, return_pct=ret, close=close, volume=volume))

    advancers = sum(1 for m in evaluated if m.return_pct > 0)
    decliners = sum(1 for m in evaluated if m.return_pct < 0)
    unchanged = sum(1 for m in evaluated if m.return_pct == 0)
    avg = (sum(m.return_pct for m in evaluated) / len(evaluated)) if evaluated else None
    top_gainer = max(evaluated, key=lambda m: m.return_pct) if evaluated else None
    top_loser = min(evaluated, key=lambda m: m.return_pct) if evaluated else None
    # don't report same symbol as both gainer and loser when it's the only one / flat
    if top_gainer is not None and top_gainer.return_pct <= 0:
        top_gainer = None
    if top_loser is not None and top_loser.return_pct >= 0:
        top_loser = None

    return MarketBreadth(
        interval=interval,
        lookback_days=lookback_days,
        from_ms=from_ms,
        to_ms=to_ms,
        symbols_evaluated=len(evaluated),
        advancers=advancers,
        decliners=decliners,
        unchanged=unchanged,
        avg_return_pct=avg,
        total_volume=total_volume,
        top_gainer=top_gainer,
        top_loser=top_loser,
    )
