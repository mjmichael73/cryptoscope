from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.api.schemas import (
    CreateAlertRuleRequest,
    CreatedResponse,
    CreateWatchlistRequest,
)


def test_create_watchlist_request_valid() -> None:
    req = CreateWatchlistRequest(name="Majors", symbols=["BTCUSDT", "ETHUSDT"])
    assert req.name == "Majors"
    assert len(req.symbols) == 2


def test_create_watchlist_request_default_symbols() -> None:
    req = CreateWatchlistRequest(name="Empty")
    assert req.symbols == []


def test_create_watchlist_request_rejects_blank_name() -> None:
    with pytest.raises(ValidationError):
        CreateWatchlistRequest(name="", symbols=[])


def test_create_watchlist_request_rejects_long_name() -> None:
    with pytest.raises(ValidationError):
        CreateWatchlistRequest(name="x" * 129, symbols=[])


def test_create_alert_rule_request_valid() -> None:
    req = CreateAlertRuleRequest(
        symbol="BTCUSDT", comparator="above", threshold=50000.0
    )
    assert req.symbol == "BTCUSDT"
    assert req.threshold == 50000.0
    assert req.interval == "1m"
    assert req.window_seconds is None
    assert req.cooldown_seconds == 300


def test_create_alert_rule_request_accepts_new_comparator_and_window() -> None:
    req = CreateAlertRuleRequest(
        symbol="BTCUSDT", comparator="pct_change_below", threshold=5.0, window_seconds=3600
    )
    assert req.comparator == "pct_change_below"
    assert req.window_seconds == 3600


def test_create_alert_rule_request_accepts_a_spread_pair() -> None:
    req = CreateAlertRuleRequest(
        symbol="BTCUSDT", symbol_b="BTCUSD", comparator="spread_above", threshold=25.0
    )
    assert req.symbol_b == "BTCUSD"
    assert req.comparator == "spread_above"


def test_create_alert_rule_request_accepts_percentile_spread_comparators() -> None:
    for comparator in ("spread_percentile_above", "spread_percentile_below"):
        req = CreateAlertRuleRequest(
            symbol="BTCUSDT",
            symbol_b="BTCUSD",
            comparator=comparator,
            threshold=95.0,
        )
        assert req.comparator == comparator


def test_create_alert_rule_request_rejects_bad_comparator() -> None:
    with pytest.raises(ValidationError):
        CreateAlertRuleRequest(
            symbol="BTCUSDT", comparator="invalid", threshold=100.0
        )


def test_create_alert_rule_request_rejects_window_out_of_range() -> None:
    with pytest.raises(ValidationError):
        CreateAlertRuleRequest(
            symbol="BTCUSDT", comparator="pct_change_below", threshold=5.0, window_seconds=30
        )


def test_create_alert_rule_request_rejects_unsupported_interval() -> None:
    with pytest.raises(ValidationError):
        CreateAlertRuleRequest(
            symbol="BTCUSDT", comparator="above", threshold=100.0, interval="4h"
        )


def test_create_alert_rule_request_rejects_empty_symbol() -> None:
    with pytest.raises(ValidationError):
        CreateAlertRuleRequest(symbol="", comparator="above", threshold=100.0)


def test_created_response() -> None:
    resp = CreatedResponse(id="resource-1")
    assert resp.id == "resource-1"


def test_create_alert_rule_request_accepts_expression_only() -> None:
    req = CreateAlertRuleRequest(
        expression={
            "type": "and",
            "children": [
                {"type": "condition", "symbol": "BTCUSDT", "comparator": "above", "threshold": 1},
                {"type": "condition", "symbol": "ETHUSDT", "comparator": "below", "threshold": 2},
            ],
        }
    )
    assert req.expression is not None
    assert req.symbol is None


def test_create_alert_rule_request_requires_flat_fields_or_expression() -> None:
    with pytest.raises(ValidationError, match="required"):
        CreateAlertRuleRequest(symbol="BTCUSDT", comparator="above")


def test_create_alert_rule_request_rejects_flat_fields_with_expression() -> None:
    with pytest.raises(ValidationError, match="derives symbol"):
        CreateAlertRuleRequest(
            symbol="BTCUSDT",
            comparator="above",
            threshold=1.0,
            expression={"type": "and", "children": []},
        )


def test_create_alert_rule_request_accepts_an_explicit_interval() -> None:
    req = CreateAlertRuleRequest(
        symbol="BTCUSDT", comparator="above", threshold=1.0, interval="5m"
    )
    assert req.interval == "5m"


def test_create_alert_rule_request_rejects_symbol_b_for_non_spread() -> None:
    with pytest.raises(ValidationError, match="only valid for spread"):
        CreateAlertRuleRequest(
            symbol="BTCUSDT",
            symbol_b="BTCUSD",
            comparator="above",
            threshold=1.0,
        )
