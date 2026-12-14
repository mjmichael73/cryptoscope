"""Simulate a long-only entry/exit strategy over historical closes.

The same pure expression evaluator as the live alert engine decides when the
entry and exit trees fire, so a backtest cannot disagree with production about
what a condition means. Fills happen at the close of the bar that triggered
them: this is a close-based simulation, not an intrabar fill model.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.domain.evaluation import Close, evaluate_expression

# The live engine keeps a bounded rolling window; the simulation replays with
# the same bound so a rule that could never fire in production does not look
# good here.
DEFAULT_HISTORY_MAXLEN = 480


@dataclass(frozen=True)
class Fill:
    side: str  # "buy" or "sell"
    open_time_ms: int
    price: float
    reason: str  # "entry", "exit", or "end" for the forced close


@dataclass(frozen=True)
class Trade:
    entry_time_ms: int
    entry_price: float
    exit_time_ms: int
    exit_price: float
    pnl_pct: float


@dataclass(frozen=True)
class StrategyResult:
    fills: list[Fill]
    trades: list[Trade]
    # Mark-to-market equity after every bar, so a chart can draw the curve.
    equity_curve: list[tuple[int, float]] = field(default_factory=list)
    final_equity: float = 0.0
    total_return_pct: float = 0.0
    win_rate_pct: float | None = None
    max_drawdown_pct: float = 0.0
    exposure_pct: float = 0.0


def simulate(
    closes: list[Close],
    entry_tree: dict[str, Any],
    exit_tree: dict[str, Any],
    *,
    symbol: str,
    initial_equity: float = 10_000.0,
    position_size: float = 1.0,
    history_maxlen: int = DEFAULT_HISTORY_MAXLEN,
) -> StrategyResult:
    """Run one long-only strategy over ``closes`` (oldest first).

    ``position_size`` is the fraction of equity committed on each entry. One
    position at a time: an entry signal while long is ignored, and an exit
    signal while flat is ignored. A position still open at the last bar is
    closed there and marked with reason ``end``.
    """
    if not closes:
        return StrategyResult(fills=[], trades=[], equity_curve=[])

    position_size = min(max(position_size, 0.0), 1.0)
    times = [open_time_ms for open_time_ms, _ in closes]
    cash = initial_equity
    units = 0.0
    in_position = False
    entry_price = 0.0
    entry_time = 0
    bars_in_position = 0

    fills: list[Fill] = []
    trades: list[Trade] = []
    equity_curve: list[tuple[int, float]] = []
    peak = initial_equity
    max_drawdown = 0.0

    def window_at(index: int) -> list[Close]:
        start = max(0, index - history_maxlen + 1)
        return closes[start : index + 1]

    for index, (open_time_ms, close) in enumerate(closes):
        window = window_at(index)
        series = {symbol: window}

        if not in_position:
            outcome = evaluate_expression(entry_tree, series)
            if outcome.triggered and close > 0:
                allocation = cash * position_size
                units = allocation / close
                cash -= allocation
                entry_price = close
                entry_time = open_time_ms
                in_position = True
                fills.append(Fill("buy", open_time_ms, close, "entry"))
        else:
            bars_in_position += 1
            outcome = evaluate_expression(exit_tree, series)
            if outcome.triggered:
                cash += units * close
                trades.append(_trade(entry_time, entry_price, open_time_ms, close))
                fills.append(Fill("sell", open_time_ms, close, "exit"))
                units = 0.0
                in_position = False

        marked = cash + units * close if in_position else cash
        equity_curve.append((open_time_ms, marked))
        peak = max(peak, marked)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - marked) / peak * 100.0)

    if in_position:
        last_time, last_close = closes[-1]
        cash += units * last_close
        trades.append(_trade(entry_time, entry_price, last_time, last_close))
        fills.append(Fill("sell", last_time, last_close, "end"))
        equity_curve[-1] = (last_time, cash)

    wins = sum(1 for trade in trades if trade.pnl_pct > 0)
    return StrategyResult(
        fills=fills,
        trades=trades,
        equity_curve=equity_curve,
        final_equity=round(cash, 4),
        total_return_pct=round((cash - initial_equity) / initial_equity * 100.0, 4),
        win_rate_pct=(round(wins / len(trades) * 100.0, 2) if trades else None),
        max_drawdown_pct=round(max_drawdown, 4),
        exposure_pct=round(
            bars_in_position / len(closes) * 100.0 if closes else 0.0, 2
        ),
    )


def _trade(
    entry_time_ms: int,
    entry_price: float,
    exit_time_ms: int,
    exit_price: float,
) -> Trade:
    pnl = (exit_price - entry_price) / entry_price * 100.0 if entry_price else 0.0
    return Trade(
        entry_time_ms=entry_time_ms,
        entry_price=entry_price,
        exit_time_ms=exit_time_ms,
        exit_price=exit_price,
        pnl_pct=round(pnl, 4),
    )


__all__ = [
    "DEFAULT_HISTORY_MAXLEN",
    "Fill",
    "StrategyResult",
    "Trade",
    "simulate",
]
