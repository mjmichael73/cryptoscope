"""Portfolio valuation: mark holdings to the latest candle closes.

Pure arithmetic only. The service fetches one price per symbol and this module
turns holdings into market value, cost basis, and unrealized PnL, so the PnL
contract is unit tested without storage.

A short position's market value is its gross exposure (quantity times price)
while its PnL is inverted: a short gains when the price falls below its
average cost. Allocation is the share of gross exposure, so it sums to 100%
across the priced positions.
"""

from __future__ import annotations

from dataclasses import dataclass

# One request may value this many holdings. It bounds the batched price read
# while leaving room for a large hand-tracked book.
MAX_PORTFOLIO_HOLDINGS = 50

POSITION_SIDES = ("long", "short")


@dataclass(frozen=True)
class Holding:
    symbol: str
    quantity: float
    average_cost: float
    side: str = "long"


@dataclass(frozen=True)
class PricePoint:
    """The newest known price for one symbol and the candle it came from."""

    open_time_ms: int
    price: float


@dataclass(frozen=True)
class PositionValuation:
    symbol: str
    side: str
    quantity: float
    average_cost: float
    price: float
    market_value: float
    cost_basis: float
    unrealized_pnl: float
    unrealized_pnl_pct: float
    allocation_pct: float


@dataclass(frozen=True)
class PortfolioValuation:
    as_of_ms: int
    positions: tuple[PositionValuation, ...]
    total_market_value: float
    total_cost_basis: float
    total_unrealized_pnl: float
    missing_symbols: tuple[str, ...]


def value(
    holdings: list[Holding], prices: dict[str, PricePoint]
) -> PortfolioValuation:
    """Mark every holding that has a price; report the rest as missing."""
    priced = [(holding, prices[holding.symbol]) for holding in holdings if holding.symbol in prices]
    missing = tuple(holding.symbol for holding in holdings if holding.symbol not in prices)

    total_market = sum(holding.quantity * point.price for holding, point in priced)
    positions: list[PositionValuation] = []
    for holding, point in priced:
        market = holding.quantity * point.price
        basis = holding.quantity * holding.average_cost
        if holding.side == "short":
            pnl = (holding.average_cost - point.price) * holding.quantity
        else:
            pnl = market - basis
        positions.append(
            PositionValuation(
                symbol=holding.symbol,
                side=holding.side,
                quantity=holding.quantity,
                average_cost=holding.average_cost,
                price=point.price,
                market_value=market,
                cost_basis=basis,
                unrealized_pnl=pnl,
                unrealized_pnl_pct=(pnl / basis * 100.0) if basis > 0 else 0.0,
                allocation_pct=(market / total_market * 100.0) if total_market > 0 else 0.0,
            )
        )

    return PortfolioValuation(
        as_of_ms=max((point.open_time_ms for _, point in priced), default=0),
        positions=tuple(positions),
        total_market_value=total_market,
        total_cost_basis=sum(position.cost_basis for position in positions),
        total_unrealized_pnl=sum(position.unrealized_pnl for position in positions),
        missing_symbols=missing,
    )
