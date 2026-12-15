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
) -> PaperDecision:
    """Decide the next paper action for one portfolio.

    A long-only model mirrors the strategy backtest: the entry tree opens a
    position sized as ``cash * position_size``, the exit tree closes it, and an
    entry while long or an exit while flat is ignored.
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
        notional = max(cash, 0.0) * position_size
        size = notional / close
        if size > 0:
            return PaperDecision(action="entry", price=close, size=size, reason="entry")
    return PaperDecision(action=None, price=close)
