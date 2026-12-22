"""Composite alert-rule expressions shared by the command and alert services.

A rule is either a single flat comparator (the original schema) or an
expression tree stored in ``alert_rules.expression``. This module owns the tree
vocabulary, the cost limits, validation, and the canonical serialization so the
write side and the evaluation side cannot disagree about what a stored rule
means.

Node shapes (schema version 1)::

    {"type": "condition", "symbol": "BTCUSDT", "symbol_b": null,
     "comparator": "above", "threshold": 100.0, "window_seconds": null}

    {"type": "and" | "or", "children": [<node>, <node>, ...]}
    {"type": "not", "children": [<node>]}

``condition`` nodes use the same comparator vocabulary as flat rules, so a
spread comparator still requires ``symbol_b``. Single-node rules stay flat in
the database; an expression is only stored when a tenant combines conditions.
"""

from __future__ import annotations

import json
import math
from typing import Any

from cryptoscope_shared.comparators import (
    BOOK_IMBALANCE_COMPARATORS,
    LARGE_PRINT_COMPARATORS,
    LIQUIDATION_COMPARATORS,
    spread_pair_required,
    validate_rule_params,
    window_required,
)

# Bump only when the tree shape changes incompatibly. Stored rules carry the
# version they were written with so a reader can refuse an unknown shape.
SCHEMA_VERSION = 1

# Evaluation cost is bounded at create time: one candle event must stay cheap
# to evaluate, and the UI builder stays readable.
MAX_NODES = 10
MAX_DEPTH = 3
MAX_SYMBOLS = 5
MIN_CHILDREN = 2
MAX_CHILDREN = 6

LOGIC_TYPES = {"and", "or", "not"}
NODE_TYPES = {"condition", *LOGIC_TYPES}

_SYMBOL_MIN = 3
_SYMBOL_MAX = 24


class ExpressionError(ValueError):
    """Raised when an expression violates the schema or its cost limits."""


def validate_expression(tree: Any) -> None:
    """Validate an expression tree. Raises ``ExpressionError`` when invalid."""
    if not isinstance(tree, dict):
        raise ExpressionError("expression must be an object")

    state = _Budget()
    _validate_node(tree, state, path="expression", depth=1)
    if state.symbols and len(state.symbols) > MAX_SYMBOLS:
        raise ExpressionError(
            f"expression uses {len(state.symbols)} symbols, at most {MAX_SYMBOLS} are allowed"
        )


def canonical_expression(tree: Any) -> dict[str, Any]:
    """Return the canonical, JSON-stable form of a valid expression.

    Symbols are upper-cased, optional keys are always present, and children keep
    their order (``and``/``or`` order is meaningful to a reader even though it
    does not change the result). Validation runs first, so a canonical tree is
    always valid.
    """
    validate_expression(tree)
    return _canonicalize(tree)


def expression_json(tree: Any) -> str:
    """Canonical compact JSON, used as a fingerprint by the services."""
    return json.dumps(canonical_expression(tree), sort_keys=True, separators=(",", ":"))


def expression_symbols(tree: Any) -> list[str]:
    """Every distinct symbol the expression reads, sorted for stable output."""
    validate_expression(tree)
    return sorted(_collect_symbols(tree))


def primary_condition(tree: Any) -> dict[str, Any]:
    """The first condition in depth-first order.

    Flat rule columns (``symbol``, ``comparator``, ``threshold``) stay populated
    for composite rules so listings, cooldowns, and older clients keep working;
    they mirror this condition.
    """
    validate_expression(tree)
    return _first_condition(_canonicalize(tree))


def _validate_node(node: Any, state: _Budget, *, path: str, depth: int) -> None:
    if not isinstance(node, dict):
        raise ExpressionError(f"{path} must be an object")
    if depth > MAX_DEPTH:
        raise ExpressionError(f"expression is deeper than {MAX_DEPTH} levels")

    state.nodes += 1
    if state.nodes > MAX_NODES:
        raise ExpressionError(f"expression has more than {MAX_NODES} nodes")

    node_type = node.get("type")
    if node_type not in NODE_TYPES:
        raise ExpressionError(f"{path}.type must be one of: {', '.join(sorted(NODE_TYPES))}")

    if node_type == "condition":
        _validate_condition(node, state, path=path)
        return

    children = node.get("children")
    if not isinstance(children, list):
        raise ExpressionError(f"{path}.children must be a list")
    if node_type == "not":
        if len(children) != 1:
            raise ExpressionError(f"{path} must have exactly one child")
    elif not MIN_CHILDREN <= len(children) <= MAX_CHILDREN:
        raise ExpressionError(
            f"{path} must have between {MIN_CHILDREN} and {MAX_CHILDREN} children"
        )

    for index, child in enumerate(children):
        _validate_node(child, state, path=f"{path}.children[{index}]", depth=depth + 1)


def _validate_condition(node: dict[str, Any], state: _Budget, *, path: str) -> None:
    unknown = set(node) - {
        "type",
        "symbol",
        "symbol_b",
        "comparator",
        "threshold",
        "window_seconds",
    }
    if unknown:
        raise ExpressionError(f"{path} has unknown fields: {', '.join(sorted(unknown))}")

    symbol = _normalize_symbol(node.get("symbol"), f"{path}.symbol")
    comparator = node.get("comparator")
    if not isinstance(comparator, str):
        raise ExpressionError(f"{path}.comparator must be a string")

    threshold = node.get("threshold")
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
        raise ExpressionError(f"{path}.threshold must be a number")
    if not math.isfinite(float(threshold)):
        raise ExpressionError(f"{path}.threshold must be finite")

    window_seconds = node.get("window_seconds")
    if window_seconds is not None and (
        isinstance(window_seconds, bool) or not isinstance(window_seconds, int)
    ):
        raise ExpressionError(f"{path}.window_seconds must be an integer or null")
    if (
        comparator in LIQUIDATION_COMPARATORS
        or comparator in BOOK_IMBALANCE_COMPARATORS
        or comparator in LARGE_PRINT_COMPARATORS
    ):
        # A composite expression is evaluated on candle events, which carry no
        # forced-order, depth, or large-print feed; accepting one would create
        # a rule that can never fire. Flat rules are the supported shape.
        raise ExpressionError(
            f"{path}: {comparator} is evaluated on a market-data feed and "
            "cannot be part of a composite expression"
        )
    try:
        validate_rule_params(comparator, window_seconds, float(threshold))
    except ValueError as exc:
        raise ExpressionError(f"{path}: {exc}") from exc

    symbol_b = node.get("symbol_b")
    if symbol_b is not None:
        symbol_b = _normalize_symbol(symbol_b, f"{path}.symbol_b")
    if spread_pair_required(comparator):
        if symbol_b is None:
            raise ExpressionError(f"{path}.symbol_b is required for {comparator}")
        if symbol_b == symbol:
            raise ExpressionError(f"{path}.symbol_b must differ from symbol")
    elif symbol_b is not None:
        raise ExpressionError(f"{path}.symbol_b is only valid for spread comparators")

    if window_required(comparator) and window_seconds is None:  # defensive
        raise ExpressionError(f"{path}.window_seconds is required for {comparator}")

    state.symbols.add(symbol)
    if symbol_b is not None:
        state.symbols.add(symbol_b)


def _normalize_symbol(value: Any, path: str) -> str:
    if not isinstance(value, str):
        raise ExpressionError(f"{path} must be a string")
    symbol = value.strip().upper()
    if not _SYMBOL_MIN <= len(symbol) <= _SYMBOL_MAX or not symbol.isalnum():
        raise ExpressionError(
            f"{path} must be {_SYMBOL_MIN}-{_SYMBOL_MAX} alphanumeric characters"
        )
    return symbol


def _canonicalize(node: dict[str, Any]) -> dict[str, Any]:
    if node["type"] == "condition":
        return {
            "type": "condition",
            "symbol": node["symbol"].strip().upper(),
            "symbol_b": (node["symbol_b"].strip().upper() if node.get("symbol_b") else None),
            "comparator": node["comparator"],
            "threshold": float(node["threshold"]),
            "window_seconds": node.get("window_seconds"),
        }
    return {
        "type": node["type"],
        "children": [_canonicalize(child) for child in node["children"]],
    }


def _collect_symbols(node: dict[str, Any]) -> set[str]:
    if node["type"] == "condition":
        symbols = {node["symbol"]}
        if node.get("symbol_b"):
            symbols.add(node["symbol_b"])
        return symbols
    result: set[str] = set()
    for child in node["children"]:
        result |= _collect_symbols(child)
    return result


def _first_condition(node: dict[str, Any]) -> dict[str, Any]:
    if node["type"] == "condition":
        return node
    return _first_condition(node["children"][0])


class _Budget:
    def __init__(self) -> None:
        self.nodes = 0
        self.symbols: set[str] = set()
