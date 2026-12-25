"""Pair basis/spread series between two symbols.

Computes an aligned basis in basis points and a price ratio so a trader can see
how one venue/asset dislocates relative to another over time. Distinct from
normalized comparison (which rebases each series to 0%).
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.models import Candle


@dataclass(frozen=True)
class BasisPoint:
    time_ms: int
    bps: float
    ratio: float
    close_a: float
    close_b: float


@dataclass(frozen=True)
class BasisSummary:
    current_bps: float | None
    mean_bps: float | None
    std_bps: float | None
    min_bps: float | None
    max_bps: float | None
    current_ratio: float | None


@dataclass(frozen=True)
class BasisResult:
    symbol_a: str
    symbol_b: str
    points: list[BasisPoint]
    summary: BasisSummary


def _std(values: list[float]) -> float | None:
    if len(values) < 2:
        return 0.0 if len(values) == 1 else None
    mean = sum(values) / len(values)
    var = sum((v - mean) ** 2 for v in values) / (len(values) - 1)
    return var ** 0.5


def compute(symbol_a: str, candles_a: list[Candle], symbol_b: str, candles_b: list[Candle]) -> BasisResult:
    """Align by open_time_ms and compute bps/ratio where both closes exist."""
    by_time_b = {c.open_time_ms: c.close for c in candles_b}
    points: list[BasisPoint] = []
    for c in candles_a:
        b_close = by_time_b.get(c.open_time_ms)
        if b_close is None or b_close == 0 or c.close <= 0:
            continue
        bps = (c.close - b_close) / b_close * 10_000.0
        ratio = c.close / b_close
        points.append(BasisPoint(time_ms=c.open_time_ms, bps=bps, ratio=ratio, close_a=c.close, close_b=b_close))

    values = [p.bps for p in points]
    summary = BasisSummary(
        current_bps=values[-1] if values else None,
        mean_bps=(sum(values) / len(values)) if values else None,
        std_bps=_std(values),
        min_bps=min(values) if values else None,
        max_bps=max(values) if values else None,
        current_ratio=points[-1].ratio if points else None,
    )
    return BasisResult(symbol_a=symbol_a, symbol_b=symbol_b, points=points, summary=summary)
