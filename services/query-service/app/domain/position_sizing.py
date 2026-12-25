"""Volatility-aware position sizing for paper trading.

Translates an account equity and risk budget into a quantity using an ATR-based
(or explicit-percentage) stop distance, with an optional notional cap. Output is
pure arithmetic over stored candles: no order is placed and no portfolio state
is read or written.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain import indicators
from app.domain.errors import ValidationError
from app.domain.models import Candle

DEFAULT_ATR_PERIOD = 14
DEFAULT_ATR_MULTIPLE = 2.0
DEFAULT_RISK_PCT = 1.0
MAX_ATR_PERIOD = 100
MAX_LOOKBACK_BARS = 200


@dataclass(frozen=True)
class SizingTarget:
    r_multiple: float
    price: float


@dataclass(frozen=True)
class SizingResult:
    symbol: str
    interval: str
    side: str
    latest_close: float
    latest_time_ms: int
    atr: float | None
    stop_source: str
    stop_distance: float
    stop_distance_pct: float
    stop_price: float
    equity: float
    risk_pct: float
    requested_risk: float
    risk_amount: float
    quantity: float
    notional: float
    capped: bool
    targets: list[SizingTarget]


def size(
    symbol: str,
    candles: list[Candle],
    interval: str,
    equity: float,
    risk_pct: float = DEFAULT_RISK_PCT,
    atr_period: int = DEFAULT_ATR_PERIOD,
    atr_multiple: float = DEFAULT_ATR_MULTIPLE,
    stop_pct: float | None = None,
    max_notional_pct: float | None = None,
    side: str = "long",
) -> SizingResult:
    """Compute quantity and target prices from candle volatility and risk."""
    side = side.strip().lower()
    if side not in ("long", "short"):
        raise ValidationError("side must be 'long' or 'short'")
    if equity <= 0:
        raise ValidationError("equity must be positive")
    if not 0 < risk_pct <= 100:
        raise ValidationError("risk_pct must be between 0 and 100")
    if not 1 <= atr_period <= MAX_ATR_PERIOD:
        raise ValidationError(f"atr_period must be between 1 and {MAX_ATR_PERIOD}")
    if not 0.1 <= atr_multiple <= 10:
        raise ValidationError("atr_multiple must be between 0.1 and 10")
    if stop_pct is not None and not 0 < stop_pct <= 50:
        raise ValidationError("stop_pct must be between 0 and 50")
    if max_notional_pct is not None and not 0 < max_notional_pct <= 100:
        raise ValidationError("max_notional_pct must be between 0 and 100")
    if not candles:
        raise ValidationError("no candles available for position sizing")
    ordered = sorted(candles, key=lambda c: c.open_time_ms)
    latest = ordered[-1]
    if latest.close <= 0:
        raise ValidationError("latest close must be positive")

    atr: float | None = None
    if stop_pct is None:
        atr_points = indicators.average_true_range(ordered, atr_period)
        if not atr_points:
            raise ValidationError(
                f"at least {atr_period} candles are required for ATR sizing"
            )
        atr = atr_points[-1].value
        if atr <= 0:
            raise ValidationError("ATR is zero; supply an explicit stop_pct")
        stop_distance = atr * atr_multiple
        stop_source = "atr"
    else:
        stop_distance = latest.close * stop_pct / 100.0
        stop_source = "stop_pct"

    stop_distance_pct = stop_distance / latest.close * 100.0
    requested_risk = equity * risk_pct / 100.0
    quantity = requested_risk / stop_distance
    capped = False
    if max_notional_pct is not None:
        max_notional = equity * max_notional_pct / 100.0
        if quantity * latest.close > max_notional:
            quantity = max_notional / latest.close
            capped = True
    notional = quantity * latest.close
    risk_amount = quantity * stop_distance
    sign = -1.0 if side == "long" else 1.0
    stop_price = latest.close + sign * stop_distance
    targets = [
        SizingTarget(r_multiple=float(r), price=latest.close - sign * r * stop_distance)
        for r in (1, 2, 3)
    ]
    return SizingResult(
        symbol=symbol,
        interval=interval,
        side=side,
        latest_close=latest.close,
        latest_time_ms=latest.open_time_ms,
        atr=atr,
        stop_source=stop_source,
        stop_distance=stop_distance,
        stop_distance_pct=stop_distance_pct,
        stop_price=stop_price,
        equity=equity,
        risk_pct=risk_pct,
        requested_risk=requested_risk,
        risk_amount=risk_amount,
        quantity=quantity,
        notional=notional,
        capped=capped,
        targets=targets,
    )
