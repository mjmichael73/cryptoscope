"""Daily market digest: movers, portfolio PnL, and alert activity in one text.

Pure: the worker owns the clock and the reads, this module ranks and renders,
so every notification channel sends the same words and the text is unit tested
without a database.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

# A digest is a summary, not a data dump: only the strongest movers.
TOP_MOVERS = 5


@dataclass(frozen=True)
class Mover:
    symbol: str
    close: float
    change_pct: float


@dataclass(frozen=True)
class PortfolioPnl:
    market_value: float
    cost_basis: float
    unrealized_pnl: float


def movers_from_screener(
    rows: list[dict[str, Any]], top_n: int = TOP_MOVERS
) -> list[Mover]:
    """Rank screener rows by absolute 24h change, ties by symbol.

    Absolute change surfaces both a crash and a squeeze in a short digest.
    Rows without a return (not enough history yet) are skipped.
    """
    movers: list[Mover] = []
    for row in rows:
        change = row.get("return_24h_pct")
        if change is None:
            continue
        movers.append(
            Mover(
                symbol=str(row.get("symbol", "")),
                close=float(row.get("close", 0.0)),
                change_pct=float(change),
            )
        )
    movers.sort(key=lambda mover: (-abs(mover.change_pct), mover.symbol))
    return movers[:top_n]


def portfolio_pnl(positions: list[Any], prices: dict[str, float]) -> PortfolioPnl:
    """Mark open positions to the newest known price of each symbol.

    A short's PnL is inverted, like the portfolio valuation endpoint. A
    position without a price is skipped rather than marked at zero.
    """
    market = 0.0
    basis = 0.0
    pnl = 0.0
    for position in positions:
        price = prices.get(position.symbol)
        if price is None:
            continue
        market_value = position.quantity * price
        cost = position.quantity * position.average_cost
        market += market_value
        basis += cost
        if position.side == "short":
            pnl += (position.average_cost - price) * position.quantity
        else:
            pnl += market_value - cost
    return PortfolioPnl(
        market_value=market, cost_basis=basis, unrealized_pnl=pnl
    )


def is_due(
    *,
    enabled: bool,
    hour: int,
    timezone: str,
    now: datetime,
    last_date: str | None,
) -> bool:
    """Whether a digest should be generated now.

    Due on the first poll inside the configured local hour that has no report
    for that local date yet. The once-a-day guard is the stored report date
    rather than an in-memory timer, so a restart mid-hour cannot double-send.
    """
    if not enabled:
        return False
    local = now.astimezone(ZoneInfo(timezone))
    if local.hour != hour:
        return False
    return last_date != local.date().isoformat()


def render_summary(
    *,
    digest_date: str,
    movers_: list[Mover],
    portfolio: PortfolioPnl | None,
    trigger_count: int,
    watchlist_size: int,
) -> str:
    """The plain-text digest every channel carries."""
    lines = [f"Market digest for {digest_date}", ""]
    if movers_:
        lines.append("Top movers (24h):")
        for row in movers_:
            sign = "+" if row.change_pct >= 0 else ""
            lines.append(
                f"  {row.symbol}: {row.close:.6g} ({sign}{row.change_pct:.2f}%)"
            )
    else:
        lines.append("No priced symbols in the window.")
    lines.append("")
    if portfolio is not None:
        lines.append(
            f"Portfolio: value {portfolio.market_value:.2f}, "
            f"cost {portfolio.cost_basis:.2f}, "
            f"unrealized {portfolio.unrealized_pnl:+.2f}"
        )
    lines.append(
        f"Watchlist symbols: {watchlist_size} · "
        f"alerts triggered (24h): {trigger_count}"
    )
    return "\n".join(lines)
