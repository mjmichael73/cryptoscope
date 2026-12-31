"""Rank saved strategies against each other over one time window.

Each strategy is simulated by the same close-based engine a single backtest
uses, on its own symbol and interval, so the comparison answers "which of my
strategies is doing best" without pretending different markets are one.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

from app.domain.strategy import StrategyResult


@dataclass(frozen=True)
class ComparisonRow:
    strategy_id: str
    name: str
    symbol: str
    interval: str
    total_return_pct: float
    max_drawdown_pct: float
    sharpe: float | None
    trades: int
    win_rate_pct: float | None
    final_equity: float


def bar_sharpe(curve: list[tuple[int, float]]) -> float | None:
    """Per-bar Sharpe of the marked equity curve, unannualized.

    Mean bar return over its sample standard deviation. Fewer than three bars
    or a flat curve has no meaningful ratio, so it answers ``None``.
    """
    if len(curve) < 3:
        return None
    returns = [
        (later - earlier) / earlier
        for (_, earlier), (_, later) in itertools.pairwise(curve)
        if earlier > 0
    ]
    if len(returns) < 2:
        return None
    mean = sum(returns) / len(returns)
    variance = sum((value - mean) ** 2 for value in returns) / (len(returns) - 1)
    deviation = math.sqrt(variance)
    return mean / deviation if deviation > 0 else None


def rank_comparisons(
    entries: list[tuple[str, str, str, str, StrategyResult]],
) -> list[ComparisonRow]:
    """Rank ``(id, name, symbol, interval, result)`` rows for the comparison.

    Order is total return (best first), then the smaller max drawdown, then
    the better Sharpe. The list order is the rank, so the caller does not
    need a separate rank column.
    """
    rows = [
        ComparisonRow(
            strategy_id=strategy_id,
            name=name,
            symbol=symbol,
            interval=interval,
            total_return_pct=result.total_return_pct,
            max_drawdown_pct=result.max_drawdown_pct,
            sharpe=bar_sharpe(result.equity_curve),
            trades=len(result.trades),
            win_rate_pct=result.win_rate_pct,
            final_equity=result.final_equity,
        )
        for strategy_id, name, symbol, interval, result in entries
    ]
    rows.sort(
        key=lambda row: (
            -row.total_return_pct,
            row.max_drawdown_pct,
            -(row.sharpe if row.sharpe is not None else float("-inf")),
        )
    )
    return rows
