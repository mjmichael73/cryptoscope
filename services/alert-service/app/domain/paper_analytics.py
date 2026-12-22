"""Paper-portfolio analytics.

Pure metrics over the closed trades a paper portfolio already stores, so the
numbers are testable without a database. The store loads the rows, decides the
current marked equity, and hands both to :func:`compute_analytics`.

Definitions used here:

- ``R`` for one trade is ``pnl / entry_notional``: the profit as a fraction of
  the capital committed at entry, which is the most a long-only position can
  lose in this model.
- ``sharpe`` is the per-trade Sharpe (mean over sample standard deviation of
  the R series, unannualized), not an annualized time-series ratio.
- The equity curve is realized: it starts at the initial equity, steps by each
  closed trade's PnL at its exit time, and ends at the current marked equity.
- ``fees_paid`` and ``slippage_paid`` are the costs booked on the portfolio's
  fills, reported beside the trade metrics rather than folded into them: the
  trade PnLs already net them, and the split shows where a result went.
"""

from __future__ import annotations

import bisect
import statistics
from dataclasses import dataclass


@dataclass(frozen=True)
class ClosedTrade:
    """One closed position, reduced to what the metrics read."""

    pnl: float
    entry_notional: float
    exit_time_ms: int


@dataclass(frozen=True)
class EquityPoint:
    time_ms: int
    equity: float


@dataclass(frozen=True)
class PaperAnalytics:
    initial_equity: float
    equity: float
    realized_pnl: float
    unrealized_pnl: float
    total_return_pct: float
    closed_trades: int
    wins: int
    losses: int
    win_rate_pct: float | None
    avg_win: float | None
    avg_loss: float | None
    profit_factor: float | None
    expectancy: float | None
    average_r: float | None
    max_drawdown_pct: float
    sharpe: float | None
    equity_curve: list[EquityPoint]
    fees_paid: float = 0.0
    slippage_paid: float = 0.0


@dataclass(frozen=True)
class BenchmarkAnalysis:
    """Buy-and-hold result for the same window and initial equity.

    ``return_pct`` is the hold's own return, ``alpha_pct`` is the strategy's
    total return minus it (percentage points), ``excess_return`` is the ending
    equity minus what the hold would be worth, and ``curve`` is sampled at the
    strategy equity curve's timestamps so both fit one axis.
    """

    return_pct: float
    alpha_pct: float
    excess_return: float
    curve: list[EquityPoint]


def compute_benchmark(
    *,
    initial_equity: float,
    closes: list[tuple[int, float]],
    equity_curve: list[EquityPoint],
    equity: float,
) -> BenchmarkAnalysis | None:
    """Compare the portfolio against buying and holding the same symbol.

    The benchmark invests ``initial_equity`` at the first usable close and
    holds. It is sampled at each strategy equity-curve timestamp with the
    newest close at or before it, and its final value uses the newest close.
    Returns ``None`` when no usable close exists.
    """
    usable = [(time_ms, close) for time_ms, close in closes if close > 0]
    if not usable or initial_equity <= 0:
        return None

    times = [time_ms for time_ms, _ in usable]
    units = initial_equity / usable[0][1]
    curve: list[EquityPoint] = []
    for point in equity_curve:
        index = bisect.bisect_right(times, point.time_ms) - 1
        close = usable[max(index, 0)][1]
        curve.append(EquityPoint(time_ms=point.time_ms, equity=units * close))

    last_close = usable[-1][1]
    return_pct = (last_close / usable[0][1] - 1.0) * 100.0
    strategy_return_pct = (equity - initial_equity) / initial_equity * 100.0
    return BenchmarkAnalysis(
        return_pct=return_pct,
        alpha_pct=strategy_return_pct - return_pct,
        excess_return=equity - units * last_close,
        curve=curve,
    )


def compute_analytics(
    *,
    initial_equity: float,
    equity: float,
    realized_pnl: float,
    unrealized_pnl: float,
    trades: list[ClosedTrade],
    fees_paid: float = 0.0,
    slippage_paid: float = 0.0,
) -> PaperAnalytics:
    ordered = sorted(trades, key=lambda trade: trade.exit_time_ms)
    returns = [
        trade.pnl / trade.entry_notional
        for trade in ordered
        if trade.entry_notional > 0
    ]
    wins = [trade.pnl for trade in ordered if trade.pnl > 0]
    losses = [trade.pnl for trade in ordered if trade.pnl < 0]
    gross_profit = sum(wins)
    gross_loss = -sum(losses)

    curve: list[EquityPoint] = [
        EquityPoint(
            time_ms=ordered[0].exit_time_ms if ordered else 0,
            equity=initial_equity,
        )
    ]
    running = initial_equity
    for trade in ordered:
        running += trade.pnl
        curve.append(EquityPoint(time_ms=trade.exit_time_ms, equity=running))
    if curve[-1].equity != equity:
        curve.append(
            EquityPoint(
                time_ms=ordered[-1].exit_time_ms if ordered else 0,
                equity=equity,
            )
        )

    peak = curve[0].equity
    max_drawdown_pct = 0.0
    for point in curve:
        peak = max(peak, point.equity)
        if peak > 0:
            max_drawdown_pct = max(
                max_drawdown_pct, (peak - point.equity) / peak * 100.0
            )

    sharpe: float | None = None
    if len(returns) >= 2:
        deviation = statistics.stdev(returns)
        if deviation > 0:
            sharpe = statistics.mean(returns) / deviation

    return PaperAnalytics(
        initial_equity=initial_equity,
        equity=equity,
        realized_pnl=realized_pnl,
        unrealized_pnl=unrealized_pnl,
        total_return_pct=(
            (equity - initial_equity) / initial_equity * 100.0
            if initial_equity > 0
            else 0.0
        ),
        closed_trades=len(ordered),
        wins=len(wins),
        losses=len(losses),
        win_rate_pct=(
            len(wins) / len(ordered) * 100.0 if ordered else None
        ),
        avg_win=statistics.mean(wins) if wins else None,
        avg_loss=statistics.mean(losses) if losses else None,
        profit_factor=gross_profit / gross_loss if gross_loss > 0 else None,
        expectancy=(
            statistics.mean(trade.pnl for trade in ordered) if ordered else None
        ),
        average_r=statistics.mean(returns) if returns else None,
        max_drawdown_pct=max_drawdown_pct,
        sharpe=sharpe,
        equity_curve=curve,
        fees_paid=fees_paid,
        slippage_paid=slippage_paid,
    )
