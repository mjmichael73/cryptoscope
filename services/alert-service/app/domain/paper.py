"""Paper-trading decisions.

Pure so the sizing and P&L rules are testable without a database: the store
loads the portfolio and position, asks this module what the newest candle
means, and persists the answer.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PaperDecision:
    """What to do with the newest candle: nothing, open, or close."""

    action: str | None  # "entry", "exit", or None
    price: float
    size: float = 0.0
    reason: str = ""


def decide(
    *,
    has_position: bool,
    entry_triggered: bool,
    exit_triggered: bool,
    cash: float,
    position_size: float,
    close: float,
    position_units: float = 0.0,
    fee_bps: float = 0.0,
    slippage_bps: float = 0.0,
) -> PaperDecision:
    """Decide the next paper action for one portfolio.

    A long-only model mirrors the strategy backtest: the entry tree opens a
    position sized as ``cash * position_size``, the exit tree closes it, and an
    entry while long or an exit while flat is ignored.

    Sizing reserves the entry's costs: the fill pays ``close`` marked up by
    ``slippage_bps`` and a fee of ``fee_bps`` on its notional, so the cash
    committed (notional plus fee) never exceeds the position's budget. The
    decision price stays the raw close; the store applies the costs.
    """
    if close <= 0:
        return PaperDecision(action=None, price=close)
    if has_position:
        if exit_triggered and position_units > 0:
            return PaperDecision(
                action="exit", price=close, size=position_units, reason="exit"
            )
        return PaperDecision(action=None, price=close)
    if entry_triggered:
        fee_rate = fee_bps / 10_000.0
        entry_price = close * (1 + slippage_bps / 10_000.0)
        budget = max(cash, 0.0) * position_size
        size = budget / (entry_price * (1 + fee_rate)) if entry_price > 0 else 0.0
        if size > 0:
            return PaperDecision(action="entry", price=close, size=size, reason="entry")
    return PaperDecision(action=None, price=close)


@dataclass(frozen=True)
class BracketExit:
    """A protective order the candle hit."""

    reason: str  # "stop_loss", "take_profit", or "trailing_stop"
    price: float


def bracket_exit(
    *,
    entry_price: float,
    peak_price: float | None,
    low: float,
    high: float,
    stop_loss_pct: float | None,
    take_profit_pct: float | None,
    trailing_stop_pct: float | None,
) -> BracketExit | None:
    """Which protective exit a long position's candle hit, if any.

    The candle only tells us its low and high, not the path between them, so
    when a bar could have hit a stop and a target the conservative answer wins:
    the stop-loss is booked before the trailing stop and both before the take
    profit. Levels are exact percentages of the entry price; the trailing
    level follows the highest price seen since entry.
    """
    if entry_price <= 0 or low <= 0 or high <= 0:
        return None

    if stop_loss_pct:
        stop = entry_price * (1 - stop_loss_pct / 100.0)
        if low <= stop:
            return BracketExit("stop_loss", stop)

    if trailing_stop_pct:
        peak = max(peak_price or entry_price, high)
        trail = peak * (1 - trailing_stop_pct / 100.0)
        if low <= trail:
            return BracketExit("trailing_stop", trail)

    if take_profit_pct:
        target = entry_price * (1 + take_profit_pct / 100.0)
        if high >= target:
            return BracketExit("take_profit", target)

    return None
