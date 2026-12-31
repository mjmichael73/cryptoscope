"""Portfolio risk from stored closes: concentration, historical VaR, and beta.

Pure so the math is testable without ClickHouse: the service loads the close
series and this module reduces them to a report.

Definitions:

- Weights are each holding's absolute market value over the total, so a short
  does not cancel a long when measuring concentration. ``hhi`` is the sum of
  squared weights: 1/HHI is the effective number of holdings.
- Historical VaR at 95% is the negative 5th percentile of per-bar portfolio
  returns (dollar PnL over the prior bar's gross exposure), reported as a
  percentage of the book and in quote currency against the current market
  value. A window whose worst bar is a gain reports zero, never a negative
  loss.
- Beta is the covariance of the portfolio's per-bar returns with the
  benchmark's close returns over their variance. It is ``None`` when the
  benchmark moved too little to estimate one.

This is the portfolio-level read; the per-window market study lives in
:mod:`app.domain.risk`.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

from app.domain.portfolio import Holding

INTERVAL_MS = {"1m": 60_000, "5m": 300_000, "1h": 3_600_000, "1d": 86_400_000}
MIN_LOOKBACK = 20
MAX_LOOKBACK = 500
DEFAULT_LOOKBACK = 120
CONFIDENCE = 0.95


@dataclass(frozen=True)
class PortfolioRiskReport:
    as_of_ms: int
    bars: int
    holdings: int
    top_holding_pct: float
    hhi: float
    var_95_pct: float
    var_95: float
    beta: float | None
    benchmark: str
    missing_symbols: tuple[str, ...]


def _percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    position = q * (len(ordered) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def _aligned_times(closes: dict[str, dict[int, float]]) -> list[int]:
    """Timestamps every series shares, oldest first."""
    shared: set[int] | None = None
    for series in closes.values():
        shared = set(series) if shared is None else shared & set(series)
    return sorted(shared or set())


def _beta(returns: list[float], benchmark: list[float]) -> float | None:
    if len(returns) < 2 or len(benchmark) != len(returns):
        return None
    mean_r = sum(returns) / len(returns)
    mean_b = sum(benchmark) / len(benchmark)
    covariance = sum(
        (r - mean_r) * (b - mean_b) for r, b in zip(returns, benchmark)
    ) / (len(returns) - 1)
    variance = sum((b - mean_b) ** 2 for b in benchmark) / (len(benchmark) - 1)
    return covariance / variance if variance > 0 else None


def build_portfolio_risk(
    holdings: list[Holding],
    series: dict[str, list[tuple[int, float]]],
    *,
    benchmark: str,
) -> PortfolioRiskReport:
    """Reduce holdings and their close series to one risk report.

    ``series`` is keyed by symbol and holds ``(open_time_ms, close)`` points
    oldest first; it should carry every holding symbol and the benchmark. A
    holding without a usable series is listed in ``missing_symbols`` instead
    of being valued at zero.
    """
    closes = {
        symbol: {time_ms: close for time_ms, close in points if close > 0}
        for symbol, points in series.items()
    }
    usable = [holding for holding in holdings if closes.get(holding.symbol)]
    missing = tuple(
        holding.symbol for holding in holdings if not closes.get(holding.symbol)
    )

    latest_close = {
        symbol: closes[symbol][max(closes[symbol])]
        for symbol in closes
        if closes[symbol]
    }
    values = [abs(holding.quantity) * latest_close[holding.symbol] for holding in usable]
    total = sum(values)
    weights = [value / total for value in values] if total > 0 else []
    hhi = sum(weight * weight for weight in weights)

    tracked = {holding.symbol for holding in usable}
    if closes.get(benchmark):
        tracked.add(benchmark)
    aligned = _aligned_times(
        {symbol: closes[symbol] for symbol in tracked if closes.get(symbol)}
    )

    returns: list[float] = []
    benchmark_returns: list[float] = []
    for previous, current in itertools.pairwise(aligned):
        if total <= 0:
            break
        change = 0.0
        gross = 0.0
        for holding in usable:
            sign = -1.0 if holding.side == "short" else 1.0
            change += (
                sign
                * holding.quantity
                * (
                    closes[holding.symbol][current]
                    - closes[holding.symbol][previous]
                )
            )
            gross += holding.quantity * closes[holding.symbol][previous]
        # Returns are relative to the exposure the bar started with, so a
        # single long holding's series is exactly the benchmark's.
        returns.append(change / gross if gross > 0 else 0.0)
        if closes.get(benchmark):
            before = closes[benchmark][previous]
            after = closes[benchmark][current]
            if before > 0:
                benchmark_returns.append(after / before - 1.0)

    var_95_pct = (
        max(0.0, -_percentile(returns, 1 - CONFIDENCE)) * 100.0 if returns else 0.0
    )
    return PortfolioRiskReport(
        as_of_ms=aligned[-1] if aligned else 0,
        bars=len(returns),
        holdings=len(usable),
        top_holding_pct=max(weights) * 100.0 if weights else 0.0,
        hhi=hhi,
        var_95_pct=var_95_pct,
        var_95=var_95_pct / 100.0 * total,
        beta=_beta(returns, benchmark_returns),
        benchmark=benchmark,
        missing_symbols=missing,
    )
