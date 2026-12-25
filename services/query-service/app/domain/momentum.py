"""Multi-horizon momentum rotation across a tenant's tracked symbols.

Returns the 1h, 24h, and 7d close-to-close return for each symbol plus a
recency-weighted hourly momentum score used to rank rotation leaders and
laggards. Horizons that cannot be expressed in the chosen candle interval, or
that lack enough bars in the bounded lookback, are reported as ``None`` rather
than approximated.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from app.domain.models import Candle

INTERVAL_MS = {
    "1m": 60_000,
    "5m": 300_000,
    "1h": 3_600_000,
    "1d": 86_400_000,
}
HOUR_MS = 3_600_000
DAY_MS = 24 * HOUR_MS
HORIZON_MS = {"1h": HOUR_MS, "24h": DAY_MS, "7d": 7 * DAY_MS}
# Weights favour recent moves; dividing by horizon length turns each return
# into percent-per-hour so the horizons stay comparable before weighting.
HORIZON_WEIGHTS = {"1h": 0.5, "24h": 0.3, "7d": 0.2}
MAX_SYMBOLS = 30
MAX_BARS = 2000


@dataclass(frozen=True)
class MomentumRow:
    symbol: str
    return_1h_pct: float | None
    return_24h_pct: float | None
    return_7d_pct: float | None
    score: float | None
    rank: int | None
    horizons: list[str]
    bars: int
    latest_close: float
    latest_time_ms: int


@dataclass(frozen=True)
class MomentumReport:
    interval: str
    from_ms: int
    to_ms: int
    rows: list[MomentumRow]


def horizon_bars(interval: str, horizon: str) -> int | None:
    """Number of interval bars spanning a horizon, or None if unrepresentable."""
    bars = HORIZON_MS[horizon] / INTERVAL_MS[interval]
    if bars < 1 or bars != int(bars):
        return None
    return int(bars)


def build(
    symbols: list[str],
    candles_by_symbol: dict[str, list[Candle]],
    interval: str,
) -> list[MomentumRow]:
    """Compute returns and rank rows by recency-weighted hourly momentum."""
    rows: list[MomentumRow] = []
    bars_by_horizon = {
        horizon: horizon_bars(interval, horizon) for horizon in HORIZON_WEIGHTS
    }
    for symbol in symbols:
        candles = sorted(candles_by_symbol.get(symbol, []), key=lambda c: c.open_time_ms)
        returns: dict[str, float | None] = {}
        horizons: list[str] = []
        score_terms: list[tuple[float, float]] = []
        for horizon, need in bars_by_horizon.items():
            value: float | None = None
            if need is not None and len(candles) > need:
                base = candles[-1 - need].close
                latest = candles[-1].close
                if base > 0 and latest > 0:
                    value = (latest / base - 1.0) * 100.0
                    horizons.append(horizon)
                    hours = HORIZON_MS[horizon] / HOUR_MS
                    score_terms.append((HORIZON_WEIGHTS[horizon], value / hours))
            returns[horizon] = value
        total_weight = sum(w for w, _ in score_terms)
        score = (
            sum(w * rate for w, rate in score_terms) / total_weight
            if total_weight > 0
            else None
        )
        rows.append(
            MomentumRow(
                symbol=symbol,
                return_1h_pct=returns["1h"],
                return_24h_pct=returns["24h"],
                return_7d_pct=returns["7d"],
                score=score,
                rank=None,
                horizons=horizons,
                bars=len(candles),
                latest_close=candles[-1].close if candles else 0.0,
                latest_time_ms=candles[-1].open_time_ms if candles else 0,
            )
        )
    ranked = sorted(
        rows,
        key=lambda r: (r.score is None, -(r.score or 0.0), r.symbol),
    )
    out: list[MomentumRow] = []
    rank = 0
    for row in ranked:
        if row.score is not None:
            rank += 1
        out.append(replace(row, rank=rank if row.score is not None else None))
    return out


def bounded_from_ms(to_ms: int, interval: str) -> int:
    """Look back at most seven days and at most MAX_BARS candles."""
    step = INTERVAL_MS[interval]
    return max(0, to_ms - min(7 * DAY_MS, MAX_BARS * step))
