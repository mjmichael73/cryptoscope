"""Pure planning, tree rewriting, and ranking for strategy sweeps."""

from __future__ import annotations

import pytest

from app.domain.strategy import simulate
from app.domain.strategy_optimizer import (
    MAX_COMBINATIONS,
    Combination,
    expand_grid,
    first_threshold,
    rank,
    summarize,
    with_threshold,
)

ENTRY = {
    "type": "condition",
    "symbol": "BTCUSDT",
    "comparator": "above",
    "threshold": 100.0,
}
EXIT = {
    "type": "condition",
    "symbol": "BTCUSDT",
    "comparator": "below",
    "threshold": 90.0,
}


def test_expand_grid_keeps_base_values_and_caps():
    combinations = expand_grid(
        base_entry=100.0,
        base_exit=90.0,
        entry_thresholds=[105.0, 100.0],
        exit_thresholds=[95.0],
    )
    assert combinations == (
        Combination(entry_threshold=100.0, exit_threshold=90.0),
        Combination(entry_threshold=100.0, exit_threshold=95.0),
        Combination(entry_threshold=105.0, exit_threshold=90.0),
        Combination(entry_threshold=105.0, exit_threshold=95.0),
    )


def test_expand_grid_rejects_an_oversized_sweep():
    with pytest.raises(ValueError, match="cap"):
        expand_grid(
            base_entry=0.0,
            base_exit=0.0,
            entry_thresholds=list(range(MAX_COMBINATIONS)),
            exit_thresholds=[1.0],
        )


def test_first_threshold_reads_the_first_condition():
    tree = {
        "type": "and",
        "children": [ENTRY, {**ENTRY, "threshold": 50.0}],
    }
    assert first_threshold(tree) == 100.0
    assert first_threshold({"type": "and", "children": []}) == 0.0


def test_with_threshold_replaces_only_the_first_condition():
    tree = {"type": "and", "children": [ENTRY, {**ENTRY, "threshold": 50.0}]}
    updated = with_threshold(tree, 123.0)
    assert updated["children"][0]["threshold"] == 123.0
    assert updated["children"][1]["threshold"] == 50.0
    # The original tree is untouched.
    assert tree["children"][0]["threshold"] == 100.0


def test_with_threshold_keeps_the_tree_evaluable():
    updated = with_threshold(ENTRY, 10.0)
    closes = [(0, 100.0), (60_000, 50.0)]
    result = simulate(closes, updated, EXIT, symbol="BTCUSDT")
    assert result.fills and result.fills[0].side == "buy"


def test_summarize_reports_both_sides_and_the_overfit_delta():
    closes = [(0, 100.0), (60_000, 110.0), (120_000, 105.0)]
    train = simulate(closes, ENTRY, EXIT, symbol="BTCUSDT")
    test = simulate(closes[:2], ENTRY, EXIT, symbol="BTCUSDT")
    row = summarize(
        Combination(entry_threshold=100.0, exit_threshold=90.0),
        train_result=train,
        test_result=test,
    )
    assert row.in_sample_return_pct == pytest.approx(train.total_return_pct)
    assert row.out_sample_return_pct == pytest.approx(test.total_return_pct)
    assert row.overfit_delta == pytest.approx(
        row.in_sample_return_pct - row.out_sample_return_pct
    )


def test_rank_puts_the_best_out_of_sample_first():
    best = summarize(
        Combination(1.0, 1.0),
        train_result=simulate([(0, 100.0)], ENTRY, EXIT, symbol="X"),
        test_result=simulate([(0, 100.0)], ENTRY, EXIT, symbol="X"),
    )
    rows = rank([best])
    assert rows[0] is best
