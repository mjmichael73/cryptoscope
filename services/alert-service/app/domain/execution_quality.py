"""Execution quality read model for paper fills.

Derives slippage and fee drag from recorded fills. This is a reporting read:
it never simulates fills, only summarizes what was already booked.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FillQualityInput:
    side: str
    price: float
    raw_price: float | None
    size: float
    notional: float
    fee: float
    fill_time_ms: int
    reason: str


@dataclass(frozen=True)
class ExecutionQualityReport:
    fills: int
    buy_fills: int
    sell_fills: int
    total_notional: float
    total_fees: float
    avg_fee_bps: float
    avg_slippage_bps: float
    worst_slippage_bps: float
    total_cost_drag: float
    cost_drag_bps: float
    grade: str


def _slippage_bps(fill: FillQualityInput) -> float | None:
    market = fill.raw_price
    if market is None or market <= 0 or fill.price <= 0:
        return None
    # Positive means worse than the decision price.
    if fill.side == "buy":
        return (fill.price - market) / market * 10_000
    return (market - fill.price) / market * 10_000


def build_execution_quality(fills: list[FillQualityInput]) -> ExecutionQualityReport:
    if not fills:
        return ExecutionQualityReport(
            fills=0,
            buy_fills=0,
            sell_fills=0,
            total_notional=0.0,
            total_fees=0.0,
            avg_fee_bps=0.0,
            avg_slippage_bps=0.0,
            worst_slippage_bps=0.0,
            total_cost_drag=0.0,
            cost_drag_bps=0.0,
            grade="no_data",
        )

    total_notional = sum(max(fill.notional, 0.0) for fill in fills)
    total_fees = sum(max(fill.fee, 0.0) for fill in fills)
    slippages = [bps for fill in fills for bps in [_slippage_bps(fill)] if bps is not None]
    avg_slippage = sum(slippages) / len(slippages) if slippages else 0.0
    worst_slippage = max(slippages) if slippages else 0.0

    # Cost drag is fees plus adverse slippage cost; favorable slippage reduces it.
    slippage_cost = 0.0
    for fill in fills:
        bps = _slippage_bps(fill)
        market = fill.raw_price
        if bps is None or market is None or market <= 0:
            continue
        slippage_cost += (bps / 10_000) * abs(fill.notional)
    total_cost_drag = total_fees + slippage_cost
    avg_fee_bps = (total_fees / total_notional * 10_000) if total_notional > 0 else 0.0
    cost_drag_bps = (total_cost_drag / total_notional * 10_000) if total_notional > 0 else 0.0

    if cost_drag_bps <= 5:
        grade = "good"
    elif cost_drag_bps <= 20:
        grade = "fair"
    else:
        grade = "poor"

    return ExecutionQualityReport(
        fills=len(fills),
        buy_fills=sum(1 for fill in fills if fill.side == "buy"),
        sell_fills=sum(1 for fill in fills if fill.side == "sell"),
        total_notional=total_notional,
        total_fees=total_fees,
        avg_fee_bps=avg_fee_bps,
        avg_slippage_bps=avg_slippage,
        worst_slippage_bps=worst_slippage,
        total_cost_drag=total_cost_drag,
        cost_drag_bps=cost_drag_bps,
        grade=grade,
    )
