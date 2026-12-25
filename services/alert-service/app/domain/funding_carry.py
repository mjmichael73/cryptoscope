"""Project perpetual funding carry from stored derivatives samples.

Binance USD-M settles funding every eight hours. A short perpetual paired with
spot long earns positive funding; a long perpetual earns negative funding.
This module turns a bounded sample history into a carry projection, its annual
equivalent, the adverse price move that would erase it, and how consistently
the observed sign paid the chosen side. It is a projection, not a trade.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.derivatives import annualized_funding_pct

PERIOD_HOURS = 8
MAX_HOURS = 720
MAX_SAMPLES = 500


@dataclass(frozen=True)
class FundingCarryReport:
    symbol: str
    position: str
    hours: int
    periods: float
    notional: float
    samples_used: int
    mean_rate: float
    latest_rate: float
    annualized_funding_pct: float
    projected_carry: float
    break_even_move_pct: float
    consistency_pct: float


def project(
    symbol: str,
    samples: list,
    hours: int = 24,
    notional: float = 10_000.0,
    position: str = "short_perp",
) -> FundingCarryReport:
    """Project carry over ``hours`` using the mean of the observed rates."""
    symbol = symbol.strip().upper()
    position = position.strip().lower()
    if not symbol:
        raise ValueError("symbol is required")
    if position not in ("short_perp", "long_perp"):
        raise ValueError("position must be 'short_perp' or 'long_perp'")
    if not 1 <= hours <= MAX_HOURS:
        raise ValueError(f"hours must be between 1 and {MAX_HOURS}")
    if notional <= 0:
        raise ValueError("notional must be positive")
    rates = [float(s.funding_rate) for s in samples[:MAX_SAMPLES]]
    if not rates:
        raise ValueError("no funding samples available for symbol")

    sign = 1.0 if position == "short_perp" else -1.0
    # Multiply the exchange-native 8h rate by the signed position and the
    # number of 8h settlements in the requested horizon.
    effective_rates = [sign * rate for rate in rates]
    mean_rate = sum(effective_rates) / len(effective_rates)
    periods = hours / PERIOD_HOURS
    projected_carry = notional * mean_rate * periods
    consistency_pct = (
        sum(1 for rate in effective_rates if rate > 0) / len(effective_rates) * 100.0
    )
    return FundingCarryReport(
        symbol=symbol,
        position=position,
        hours=hours,
        periods=periods,
        notional=notional,
        samples_used=len(rates),
        mean_rate=mean_rate,
        latest_rate=effective_rates[-1],
        annualized_funding_pct=annualized_funding_pct(mean_rate),
        projected_carry=projected_carry,
        # The adverse perp move (in %) that cancels the carry; negative means
        # the position is already paying funding rather than earning it.
        break_even_move_pct=mean_rate * periods * 100.0,
        consistency_pct=consistency_pct,
    )
