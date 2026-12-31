"""Dollar-cost averaging (DCA) versus an equal lump-sum investment.

The simulation is close-based and deterministic: a fixed cash amount is
"invested" at every Nth candle close, fees (in basis points) are deducted from
each contribution, and the accumulated units are marked to the final close. A
lump-sum benchmark invests the same total cash at the first contribution's
close with the same fee. There is no intrabar path, slippage, or interest.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.screening import INTERVAL_MS

MAX_LOOKBACK_DAYS = 365
MAX_BARS = 2_000
MIN_EVERY_BARS = 1
MAX_EVERY_BARS = 1_000
DEFAULT_EVERY_BARS = 24
MIN_CONTRIBUTIONS = 1
MAX_CONTRIBUTIONS = 500
DEFAULT_CONTRIBUTIONS = 500
MAX_FEE_BPS = 100.0


@dataclass(frozen=True)
class DcaBuy:
    index: int
    ts_ms: int
    price: float
    investment_usd: float
    fee_usd: float
    units: float
    cumulative_units: float
    cumulative_invested_usd: float


@dataclass(frozen=True)
class DcaCurvePoint:
    ts_ms: int
    invested_usd: float
    value_usd: float


@dataclass(frozen=True)
class DcaLumpSum:
    invested_usd: float
    fee_usd: float
    units: float
    entry_price: float
    average_cost: float
    final_value_usd: float
    return_usd: float
    return_pct: float


@dataclass(frozen=True)
class DcaResult:
    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    investment_usd: float
    every_bars: int
    fee_bps: float
    contributions: int
    total_invested_usd: float
    total_fees_usd: float
    units: float
    average_cost: float
    final_price: float
    final_ts_ms: int
    final_value_usd: float
    return_usd: float
    return_pct: float
    lump_sum: DcaLumpSum
    buys: tuple[DcaBuy, ...]
    curve: tuple[DcaCurvePoint, ...]


def _finite_positive(value: float, name: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        raise ValidationError(f"{name} must be a finite number")
    if value <= 0:
        raise ValidationError(f"{name} must be greater than zero")
    return float(value)


def _bounded_int(value: int, name: str, low: int, high: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValidationError(f"{name} must be an integer")
    if value < low or value > high:
        raise ValidationError(f"{name} must be between {low} and {high}")
    return value


def simulate(
    candles: list[Candle],
    *,
    symbol: str,
    interval: str,
    investment_usd: float,
    every_bars: int = DEFAULT_EVERY_BARS,
    fee_bps: float = 0.0,
    max_contributions: int = DEFAULT_CONTRIBUTIONS,
) -> DcaResult:
    """Run the DCA/lump-sum math over ordered candles (oldest first)."""
    if interval not in INTERVAL_MS:
        raise ValidationError(f"unsupported interval: {interval}")
    if not candles:
        raise ValidationError("no candles available for the requested window")

    investment = _finite_positive(investment_usd, "investment_usd")
    every = _bounded_int(every_bars, "every_bars", MIN_EVERY_BARS, MAX_EVERY_BARS)
    cap = _bounded_int(
        max_contributions, "max_contributions", MIN_CONTRIBUTIONS, MAX_CONTRIBUTIONS
    )
    if not isinstance(fee_bps, (int, float)) or isinstance(fee_bps, bool) or not math.isfinite(fee_bps):
        raise ValidationError("fee_bps must be a finite number")
    if fee_bps < 0 or fee_bps > MAX_FEE_BPS:
        raise ValidationError(f"fee_bps must be between 0 and {MAX_FEE_BPS:g}")
    fee_rate = float(fee_bps) / 10_000.0

    closes = [c.close for c in candles]
    if any(price <= 0 for price in closes):
        raise ValidationError("candle closes must be positive")

    buy_indices = list(range(0, len(candles), every))[:cap]
    if not buy_indices:
        # range() always yields index 0 for a non-empty list, but keep the
        # invariant explicit for future callers.
        raise ValidationError("the schedule produced no contributions")

    buys: list[DcaBuy] = []
    curve: list[DcaCurvePoint] = []
    units = 0.0
    total_invested = 0.0
    total_fees = 0.0

    for index in buy_indices:
        candle = candles[index]
        price = candle.close
        fee = investment * fee_rate
        acquired = (investment - fee) / price
        units += acquired
        total_invested += investment
        total_fees += fee
        buys.append(
            DcaBuy(
                index=index,
                ts_ms=candle.open_time_ms,
                price=price,
                investment_usd=round(investment, 8),
                fee_usd=round(fee, 8),
                units=acquired,
                cumulative_units=units,
                cumulative_invested_usd=total_invested,
            )
        )
        curve.append(
            DcaCurvePoint(
                ts_ms=candle.open_time_ms,
                invested_usd=round(total_invested, 8),
                value_usd=round(units * price, 8),
            )
        )

    final_candle = candles[-1]
    final_price = final_candle.close
    final_value = units * final_price
    return_usd = final_value - total_invested
    return_pct = return_usd / total_invested * 100.0
    average_cost = total_invested / units if units > 0 else 0.0

    # Lump sum: the same total cash, all deployed at the first buy's close.
    first_price = candles[buy_indices[0]].close
    lump_fee = total_invested * fee_rate
    lump_units = (total_invested - lump_fee) / first_price
    lump_final_value = lump_units * final_price
    lump_return = lump_final_value - total_invested
    lump = DcaLumpSum(
        invested_usd=round(total_invested, 8),
        fee_usd=round(lump_fee, 8),
        units=lump_units,
        entry_price=first_price,
        average_cost=total_invested / lump_units if lump_units > 0 else 0.0,
        final_value_usd=lump_final_value,
        return_usd=lump_return,
        return_pct=lump_return / total_invested * 100.0,
    )

    # Mark the final bar when the last contribution was earlier.
    if curve and curve[-1].ts_ms != final_candle.open_time_ms:
        curve.append(
            DcaCurvePoint(
                ts_ms=final_candle.open_time_ms,
                invested_usd=round(total_invested, 8),
                value_usd=round(final_value, 8),
            )
        )

    return DcaResult(
        symbol=symbol,
        interval=interval,
        from_ms=candles[0].open_time_ms,
        to_ms=final_candle.open_time_ms,
        investment_usd=investment,
        every_bars=every,
        fee_bps=float(fee_bps),
        contributions=len(buys),
        total_invested_usd=round(total_invested, 8),
        total_fees_usd=round(total_fees, 8),
        units=units,
        average_cost=average_cost,
        final_price=final_price,
        final_ts_ms=final_candle.open_time_ms,
        final_value_usd=final_value,
        return_usd=return_usd,
        return_pct=return_pct,
        lump_sum=lump,
        buys=tuple(buys),
        curve=tuple(curve),
    )
