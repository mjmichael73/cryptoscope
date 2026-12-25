"""Stateless portfolio rebalance planner.

Computes current weights and the trades needed to reach target weights.
No storage, no orders - purely a planning calculation.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class HoldingInput:
    symbol: str
    side: str  # "long" or "short"
    quantity: float
    price: float


@dataclass(frozen=True)
class TargetInput:
    symbol: str
    weight: float  # fraction 0..1


@dataclass(frozen=True)
class RebalanceRow:
    symbol: str
    side: str
    quantity: float
    price: float
    value: float
    current_weight: float
    target_weight: float
    delta_value: float
    delta_quantity: float
    action: str  # "buy" | "sell" | "hold"


@dataclass(frozen=True)
class RebalanceResult:
    total_value: float
    rows: list[RebalanceRow]


def plan(holdings: list[HoldingInput], targets: list[TargetInput] | None, mode: str) -> RebalanceResult:
    if mode not in ("equal_weight", "targets"):
        raise ValueError("mode must be 'equal_weight' or 'targets'")
    cleaned: list[HoldingInput] = []
    for h in holdings:
        sym = h.symbol.strip().upper()
        if not sym or h.quantity <= 0 or h.price <= 0 or h.side not in ("long", "short"):
            continue
        cleaned.append(HoldingInput(sym, h.side, h.quantity, h.price))
    # aggregate by symbol+side into value
    values: dict[tuple[str, str, float], float] = {}
    # keep order
    keys: list[tuple[str, str]] = []
    qty_price: dict[tuple[str, str], tuple[float, float]] = {}
    for h in cleaned:
        k = (h.symbol, h.side)
        val = h.quantity * h.price
        if k not in qty_price:
            keys.append(k)
            qty_price[k] = (0.0, h.price)
        q, _p = qty_price[k]
        qty_price[k] = (q + h.quantity, h.price)
        values[k] = values.get(k, 0.0) + val

    total = sum(values.values())
    if mode == "equal_weight":
        symbols = list(dict.fromkeys([k[0] for k in keys]))
        n = len(symbols) or 1
        target_map = {s: 1.0 / n for s in symbols}
    else:
        target_map = {}
        for t in (targets or []):
            sym = t.symbol.strip().upper()
            if sym and t.weight >= 0:
                target_map[sym] = t.weight
        # normalize if sums to something > 0
        s = sum(target_map.values())
        if s > 0:
            target_map = {k: v / s for k, v in target_map.items()}

    # include target-only symbols (not currently held) as long rows with zero qty
    all_symbols = list(dict.fromkeys([k[0] for k in keys] + list(target_map.keys())))
    rows: list[RebalanceRow] = []
    for sym in all_symbols:
        # use long leg for planning (portfolio positions are typically long)
        side = "long"
        for k in keys:
            if k[0] == sym:
                side = k[1]
                break
        qty, price = qty_price.get((sym, side), (0.0, 0.0))
        # if we only know price from targets? leave 0
        if price == 0.0:
            # try other side
            for k in keys:
                if k[0] == sym:
                    qty, price = qty_price[k]
                    side = k[1]
                    break
        value = qty * price
        current_weight = (value / total) if total > 0 else 0.0
        target_weight = target_map.get(sym, 0.0)
        target_value = total * target_weight
        delta_value = target_value - value
        delta_qty = (delta_value / price) if price > 0 else 0.0
        if abs(delta_value) < 1e-9:
            action = "hold"
        elif delta_value > 0:
            action = "buy"
        else:
            action = "sell"
        rows.append(RebalanceRow(
            symbol=sym, side=side, quantity=qty, price=price, value=value,
            current_weight=current_weight, target_weight=target_weight,
            delta_value=delta_value, delta_quantity=delta_qty, action=action,
        ))
    return RebalanceResult(total_value=total, rows=rows)
