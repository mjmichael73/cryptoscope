"""Plan and score a walk-forward sweep for one saved strategy.

Same honesty rules as the alert-rule optimizer: the grid is expanded and
capped before any fetch, each half of the window is simulated independently,
and every row keeps its in-sample metrics so the overfit delta is visible next
to the out-of-sample winner rather than hidden behind it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.domain.strategy import StrategyResult

# Every combination simulates twice, so one run stays bounded.
MAX_COMBINATIONS = 25


@dataclass(frozen=True)
class Combination:
    """One point of the grid: an entry and an exit threshold."""

    entry_threshold: float
    exit_threshold: float


@dataclass(frozen=True)
class CombinationResult:
    """One combination's outcome on both sides of the split."""

    entry_threshold: float
    exit_threshold: float
    in_sample_return_pct: float
    out_sample_return_pct: float
    in_sample_trades: int
    out_sample_trades: int
    in_sample_drawdown_pct: float
    out_sample_drawdown_pct: float
    # In-sample minus out-of-sample return; large positive values are the
    # smell of thresholds fitted to noise.
    overfit_delta: float


def expand_grid(
    *,
    base_entry: float,
    base_exit: float,
    entry_thresholds: list[float],
    exit_thresholds: list[float],
    cap: int = MAX_COMBINATIONS,
) -> tuple[Combination, ...]:
    """The cartesian product of the swept values, base values always included.

    Duplicates collapse, so passing the strategy's current thresholds does not
    simulate them twice. The cap is checked here, before any fetch or
    simulation: an oversized grid is a rejected request, not a half-finished
    run.
    """
    entries = sorted({base_entry, *entry_thresholds})
    exits = sorted({base_exit, *exit_thresholds})
    combinations = tuple(
        Combination(entry_threshold=entry, exit_threshold=exit)
        for entry in entries
        for exit in exits
    )
    if len(combinations) > cap:
        raise ValueError(
            f"grid expands to {len(combinations)} combinations, more than the {cap} cap"
        )
    return combinations


def first_threshold(tree: dict[str, Any]) -> float:
    """The threshold of the tree's first condition, 0.0 when it has none."""
    if tree.get("type") == "condition":
        return float(tree.get("threshold", 0.0))
    for child in tree.get("children", []):
        found = first_threshold(child)
        if found:
            return found
    return 0.0


def with_threshold(tree: dict[str, Any], value: float) -> dict[str, Any]:
    """Copy of ``tree`` with its first condition's threshold replaced.

    Only the first condition is swept, matching where the strategy form puts
    the signal; every other node is copied unchanged so the tree stays valid.
    """
    replaced = False

    def walk(node: dict[str, Any]) -> dict[str, Any]:
        nonlocal replaced
        if node.get("type") == "condition":
            if replaced:
                return dict(node)
            replaced = True
            return {**node, "threshold": value}
        return {**node, "children": [walk(child) for child in node.get("children", [])]}

    return walk(tree)


def summarize(
    combination: Combination,
    *,
    train_result: StrategyResult,
    test_result: StrategyResult,
) -> CombinationResult:
    in_return = train_result.total_return_pct
    out_return = test_result.total_return_pct
    return CombinationResult(
        entry_threshold=combination.entry_threshold,
        exit_threshold=combination.exit_threshold,
        in_sample_return_pct=round(in_return, 4),
        out_sample_return_pct=round(out_return, 4),
        in_sample_trades=len(train_result.trades),
        out_sample_trades=len(test_result.trades),
        in_sample_drawdown_pct=round(train_result.max_drawdown_pct, 4),
        out_sample_drawdown_pct=round(test_result.max_drawdown_pct, 4),
        overfit_delta=round(in_return - out_return, 4),
    )


def rank(rows: list[CombinationResult]) -> list[CombinationResult]:
    """Best out-of-sample first; ties by in-sample, then fully deterministic."""
    return sorted(
        rows,
        key=lambda row: (
            -row.out_sample_return_pct,
            -row.in_sample_return_pct,
            row.entry_threshold,
            row.exit_threshold,
        ),
    )
