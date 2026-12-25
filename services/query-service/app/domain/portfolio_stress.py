"""Forward-looking what-if stress reads for manually tracked holdings."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.portfolio import Holding

MAX_SYMBOLS = 50
MAX_SHOCK_PCT = 95.0
MIN_SHOCK_PCT = -95.0


@dataclass(frozen=True)
class StressPosition:
    symbol: str
    side: str
    quantity: float
    base_price: float
    shocked_price: float
    base_value: float
    shocked_value: float
    pnl: float
    base_weight_pct: float
    shocked_weight_pct: float


@dataclass(frozen=True)
class StressReport:
    as_of_ms: int
    benchmark: str
    benchmark_shock_pct: float | None
    positions: tuple[StressPosition, ...]
    base_market_value: float
    stressed_market_value: float
    pnl: float
    pnl_pct: float
    missing_symbols: tuple[str, ...]


def _validate_shock(pct: float) -> float:
    if not MIN_SHOCK_PCT <= pct <= MAX_SHOCK_PCT:
        raise ValidationError(
            f"shock must be between {MIN_SHOCK_PCT} and {MAX_SHOCK_PCT} percent"
        )
    return pct


def build_stress(
    holdings: list[Holding],
    prices: dict[str, float],
    *,
    as_of_ms: int,
    benchmark: str,
    benchmark_shock_pct: float | None = None,
    shocks: dict[str, float] | None = None,
) -> StressReport:
    """Reprice signed holdings under a market-wide shock and per-symbol overrides.

    ``prices`` maps symbol to its latest close; symbols without a positive price
    are listed in ``missing_symbols`` instead of being valued at zero. Weights
    use absolute market value so a short does not cancel a long.
    """
    normalized_shocks = {
        symbol.strip().upper(): _validate_shock(pct)
        for symbol, pct in (shocks or {}).items()
    }
    if len(normalized_shocks) > MAX_SYMBOLS:
        raise ValidationError(f"at most {MAX_SYMBOLS} symbol shocks are supported")
    if benchmark_shock_pct is not None:
        benchmark_shock_pct = _validate_shock(benchmark_shock_pct)
    if benchmark_shock_pct is None and not normalized_shocks:
        raise ValidationError("a benchmark_shock_pct or symbol shock is required")

    priced: list[tuple[Holding, float]] = []
    missing: list[str] = []
    seen_missing: set[str] = set()
    for holding in holdings:
        price = prices.get(holding.symbol, 0.0)
        if price <= 0:
            if holding.symbol not in seen_missing:
                seen_missing.add(holding.symbol)
                missing.append(holding.symbol)
            continue
        priced.append((holding, price))

    base_values = [
        (-1.0 if h.side == "short" else 1.0) * h.quantity * price
        for h, price in priced
    ]
    gross_base = sum(abs(value) for value in base_values)

    shocked_values = [
        base_value
        * (
            1.0
            + normalized_shocks.get(
                holding.symbol,
                benchmark_shock_pct if benchmark_shock_pct is not None else 0.0,
            )
            / 100.0
        )
        for (holding, _), base_value in zip(priced, base_values)
    ]
    gross_stressed = sum(abs(value) for value in shocked_values)

    rows: list[StressPosition] = []
    for (holding, price), base_value, shocked_value in zip(
        priced, base_values, shocked_values
    ):
        effective_shock = normalized_shocks.get(
            holding.symbol,
            benchmark_shock_pct if benchmark_shock_pct is not None else 0.0,
        )
        rows.append(
            StressPosition(
                symbol=holding.symbol,
                side=holding.side,
                quantity=holding.quantity,
                base_price=price,
                shocked_price=price * (1.0 + effective_shock / 100.0),
                base_value=base_value,
                shocked_value=shocked_value,
                pnl=shocked_value - base_value,
                base_weight_pct=abs(base_value) / gross_base * 100.0
                if gross_base > 0
                else 0.0,
                shocked_weight_pct=abs(shocked_value) / gross_stressed * 100.0
                if gross_stressed > 0
                else 0.0,
            )
        )
    rows.sort(key=lambda row: (-abs(row.pnl), row.symbol))

    base_total = sum(base_values)
    stressed_total = sum(row.shocked_value for row in rows)
    return StressReport(
        as_of_ms=as_of_ms,
        benchmark=benchmark,
        benchmark_shock_pct=benchmark_shock_pct,
        positions=tuple(rows),
        base_market_value=base_total,
        stressed_market_value=stressed_total,
        pnl=stressed_total - base_total,
        pnl_pct=(stressed_total - base_total) / abs(base_total) * 100.0
        if base_total != 0
        else 0.0,
        missing_symbols=tuple(missing),
    )
