"""Stateless portfolio drift report.

Compares current holding weights to target weights (equal-weight or supplied).
No storage, no orders.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class HoldingInput:
    symbol: str
    side: str
    quantity: float
    price: float


@dataclass(frozen=True)
class TargetInput:
    symbol: str
    weight: float


@dataclass(frozen=True)
class DriftRow:
    symbol: str
    side: str
    value: float
    current_weight: float
    target_weight: float
    drift_pct: float  # (current-target)*100 percentage points


@dataclass(frozen=True)
class DriftResult:
    total_value: float
    max_abs_drift_pct: float
    rows: list[DriftRow]


def compute(holdings: list[HoldingInput], targets: list[TargetInput] | None, mode: str) -> DriftResult:
    if mode not in ("equal_weight", "targets"):
        raise ValueError("mode must be 'equal_weight' or 'targets'")
    cleaned: list[HoldingInput] = []
    for h in holdings:
        sym = h.symbol.strip().upper()
        if not sym or h.quantity <= 0 or h.price <= 0 or h.side not in ("long", "short"):
            continue
        cleaned.append(HoldingInput(sym, h.side, h.quantity, h.price))

    keys: list[tuple[str, str]] = []
    qty_price: dict[tuple[str, str], tuple[float, float]] = {}
    values: dict[tuple[str, str], float] = {}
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
        s = sum(target_map.values())
        if s > 0:
            target_map = {k: v / s for k, v in target_map.items()}

    all_symbols = list(dict.fromkeys([k[0] for k in keys] + list(target_map.keys())))
    rows: list[DriftRow] = []
    for sym in all_symbols:
        side = "long"
        for k in keys:
            if k[0] == sym:
                side = k[1]
                break
        qty, price = qty_price.get((sym, side), (0.0, 0.0))
        if price == 0.0:
            for k in keys:
                if k[0] == sym:
                    qty, price = qty_price[k]
                    side = k[1]
                    break
        value = qty * price
        current_weight = (value / total) if total > 0 else 0.0
        target_weight = target_map.get(sym, 0.0)
        drift_pct = (current_weight - target_weight) * 100.0
        rows.append(DriftRow(symbol=sym, side=side, value=value, current_weight=current_weight, target_weight=target_weight, drift_pct=drift_pct))

    max_abs = max((abs(r.drift_pct) for r in rows), default=0.0)
    # sort by absolute drift desc
    rows.sort(key=lambda r: (-abs(r.drift_pct), r.symbol))
    return DriftResult(total_value=total, max_abs_drift_pct=max_abs, rows=rows)
