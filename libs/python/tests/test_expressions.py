"""Tests for the shared composite alert-rule expression contract."""

from __future__ import annotations

import json

import pytest

from cryptoscope_shared.expressions import (
    MAX_CHILDREN,
    MAX_DEPTH,
    MAX_NODES,
    MAX_SYMBOLS,
    SCHEMA_VERSION,
    ExpressionError,
    canonical_expression,
    expression_json,
    expression_symbols,
    primary_condition,
    validate_expression,
)


def condition(**overrides: object) -> dict[str, object]:
    node: dict[str, object] = {
        "type": "condition",
        "symbol": "BTCUSDT",
        "symbol_b": None,
        "comparator": "above",
        "threshold": 100.0,
        "window_seconds": None,
    }
    node.update(overrides)
    return node


def test_flat_condition_is_valid() -> None:
    validate_expression(condition())
    assert SCHEMA_VERSION == 1


def test_nested_logic_tree_is_valid() -> None:
    tree = {
        "type": "and",
        "children": [
            condition(symbol="ETHUSDT", comparator="pct_change_below", threshold=3, window_seconds=3600),
            {
                "type": "not",
                "children": [condition(symbol="BTCUSDT", comparator="rsi_above", threshold=70)],
            },
        ],
    }
    validate_expression(tree)
    assert expression_symbols(tree) == ["BTCUSDT", "ETHUSDT"]


def test_spread_condition_requires_and_accepts_symbol_b() -> None:
    validate_expression(condition(comparator="spread_above", symbol_b="BTCUSD", threshold=50))
    with pytest.raises(ExpressionError, match="symbol_b is required"):
        validate_expression(condition(comparator="spread_above"))


def test_symbol_b_is_rejected_for_single_series_comparators() -> None:
    with pytest.raises(ExpressionError, match="only valid for spread comparators"):
        validate_expression(condition(symbol_b="BTCUSD"))


def test_symbol_b_must_differ_from_symbol() -> None:
    with pytest.raises(ExpressionError, match="must differ"):
        validate_expression(
            condition(comparator="spread_above", symbol="btcusdt", symbol_b="BTCUSDT")
        )


def test_window_rules_follow_the_shared_comparator_contract() -> None:
    with pytest.raises(ExpressionError, match="requires window_seconds"):
        validate_expression(condition(comparator="pct_change_above", window_seconds=None))
    with pytest.raises(ExpressionError, match="does not take window_seconds"):
        validate_expression(condition(window_seconds=3600))


def test_liquidation_condition_is_rejected_in_expressions() -> None:
    # A composite expression is evaluated on candle events, which carry no
    # forced-order feed, so accepting one would create a rule that never fires.
    with pytest.raises(ExpressionError, match="cannot be part of a composite expression"):
        validate_expression(
            condition(
                comparator="liquidation_above", threshold=1000, window_seconds=300
            )
        )
    with pytest.raises(ExpressionError, match="between 60 and 86400"):
        validate_expression(condition(comparator="pct_change_above", window_seconds=10))


def test_large_print_condition_is_rejected_in_expressions() -> None:
    # A composite expression is evaluated on candle events, which carry no
    # large-print feed, so accepting one would create a rule that never fires.
    with pytest.raises(ExpressionError, match="cannot be part of a composite expression"):
        validate_expression(
            condition(
                comparator="large_print_above", threshold=1000, window_seconds=300
            )
        )


def test_unknown_comparator_is_rejected() -> None:
    with pytest.raises(ExpressionError, match="unknown comparator"):
        validate_expression(condition(comparator="moon"))


def test_unknown_node_type_and_fields_are_rejected() -> None:
    with pytest.raises(ExpressionError, match=r"\.type must be one of"):
        validate_expression({"type": "xor", "children": [condition(), condition()]})
    with pytest.raises(ExpressionError, match="unknown fields"):
        validate_expression(condition(symbol_c="ETHUSDT"))


def test_threshold_must_be_finite() -> None:
    with pytest.raises(ExpressionError, match="must be a number"):
        validate_expression(condition(threshold="100"))
    with pytest.raises(ExpressionError, match="must be finite"):
        validate_expression(condition(threshold=float("nan")))
    with pytest.raises(ExpressionError, match="must be finite"):
        validate_expression(condition(threshold=float("inf")))


def test_symbols_are_normalized_and_bounded() -> None:
    tree = condition(symbol=" btcusdt ")
    assert canonical_expression(tree)["symbol"] == "BTCUSDT"
    with pytest.raises(ExpressionError, match="alphanumeric"):
        validate_expression(condition(symbol="BTC/USDT"))
    with pytest.raises(ExpressionError, match="alphanumeric"):
        validate_expression(condition(symbol="BT"))


def test_logic_nodes_enforce_their_arity() -> None:
    with pytest.raises(ExpressionError, match="exactly one child"):
        validate_expression({"type": "not", "children": [condition(), condition()]})
    with pytest.raises(ExpressionError, match="between 2 and"):
        validate_expression({"type": "and", "children": [condition()]})
    too_many = {"type": "or", "children": [condition() for _ in range(MAX_CHILDREN + 1)]}
    with pytest.raises(ExpressionError, match="between 2 and"):
        validate_expression(too_many)


def test_node_budget_is_enforced() -> None:
    # A depth-3 shape that stays inside the depth and arity limits but needs
    # more than MAX_NODES nodes: 1 + 6 + 36.
    inner = [
        {"type": "or", "children": [condition(symbol=f"SYM{index}USDT") for index in range(4)]}
        for index in range(MAX_CHILDREN)
    ]
    tree = {"type": "and", "children": inner}
    with pytest.raises(ExpressionError, match=f"more than {MAX_NODES} nodes"):
        validate_expression(tree)


def test_depth_budget_is_enforced() -> None:
    node: dict[str, object] = condition()
    for _ in range(MAX_DEPTH):
        node = {"type": "not", "children": [node]}
    with pytest.raises(ExpressionError, match="deeper than"):
        validate_expression(node)


def test_symbol_budget_is_enforced() -> None:
    children = [
        condition(symbol=f"SYM{index}USDT") for index in range(MAX_SYMBOLS + 1)
    ]
    tree = {"type": "and", "children": children[:MAX_CHILDREN]}
    with pytest.raises(ExpressionError):
        validate_expression(tree)


def test_canonical_form_is_stable_and_normalized() -> None:
    tree = {
        "type": "or",
        "children": [
            condition(threshold=100),
            condition(symbol="ethusdt", comparator="below", threshold=1),
        ],
    }
    canonical = canonical_expression(tree)
    assert canonical["children"][0]["threshold"] == 100.0
    assert canonical["children"][1]["symbol"] == "ETHUSDT"
    assert canonical["children"][0]["symbol_b"] is None
    # Re-validating the canonical form yields byte-identical JSON.
    once = expression_json(tree)
    assert once == expression_json(json.loads(once))
    # Key order does not change the fingerprint.
    reordered = json.loads(json.dumps(tree, sort_keys=False))
    assert expression_json(reordered) == once


def test_primary_condition_is_first_leaf() -> None:
    tree = {
        "type": "and",
        "children": [
            {"type": "not", "children": [condition(symbol="ETHUSDT", threshold=2)]},
            condition(symbol="BTCUSDT"),
        ],
    }
    primary = primary_condition(tree)
    assert primary["symbol"] == "ETHUSDT"
    assert primary["threshold"] == 2.0


def test_expression_symbols_rejects_invalid_input() -> None:
    with pytest.raises(ExpressionError):
        expression_symbols({"type": "and", "children": []})
