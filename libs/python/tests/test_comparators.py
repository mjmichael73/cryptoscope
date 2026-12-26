"""Tests for the shared alert-rule comparator vocabulary."""

from __future__ import annotations

import pytest

from cryptoscope_shared.comparators import (
    ALLOWED_INTERVALS,
    SPREAD_COMPARATORS,
    Comparator,
    spread_pair_required,
    validate_rule_params,
    window_required,
)


def test_comparator_covers_every_kind() -> None:
    assert {c.value for c in Comparator} == {
        "above",
        "below",
        "crosses_above",
        "crosses_below",
        "pct_change_above",
        "pct_change_below",
        "rsi_above",
        "rsi_below",
        "spread_above",
        "spread_below",
        "spread_zscore_above",
        "spread_percentile_above",
        "spread_percentile_below",
        "delta_divergence",
        "absorption",
        "funding_above",
        "funding_below",
        "liquidation_above",
        "liquidation_below",
        "book_imbalance_above",
        "book_imbalance_below",
        "large_print_above",
        "large_print_below",
        "drawdown_pct_above",
        "drawdown_pct_below",
        "volume_spike_above",
        "volume_spike_below",
    }


def test_spread_pair_required_only_for_spread_comparators() -> None:
    assert spread_pair_required("spread_above") is True
    assert spread_pair_required("spread_zscore_above") is True
    assert spread_pair_required("above") is False
    assert SPREAD_COMPARATORS == {
        "spread_above",
        "spread_below",
        "spread_zscore_above",
        "spread_percentile_above",
        "spread_percentile_below",
    }


def test_percentile_threshold_must_be_a_rank() -> None:
    validate_rule_params("spread_percentile_above", None, 95.0)
    validate_rule_params("spread_percentile_below", None, 0.0)
    with pytest.raises(ValueError, match="between 0 and 100"):
        validate_rule_params("spread_percentile_above", None, 101.0)
    with pytest.raises(ValueError, match="between 0 and 100"):
        validate_rule_params("spread_percentile_below", None, -1.0)


def test_percentile_comparator_needs_a_pair_and_no_window() -> None:
    assert spread_pair_required("spread_percentile_above") is True
    assert window_required("spread_percentile_below") is False
    with pytest.raises(ValueError):
        validate_rule_params("spread_percentile_above", 3600, 95.0)


def test_spread_comparator_takes_no_window() -> None:
    validate_rule_params("spread_above", None)
    assert window_required("spread_above") is False
    with pytest.raises(ValueError):
        validate_rule_params("spread_above", 3600)


@pytest.mark.parametrize(
    ("comparator", "expected"),
    [
        ("above", False),
        ("below", False),
        ("crosses_above", False),
        ("crosses_below", False),
        ("pct_change_above", True),
        ("pct_change_below", True),
        ("rsi_above", False),
        ("rsi_below", False),
        ("liquidation_above", True),
        ("liquidation_below", True),
        ("large_print_above", True),
        ("large_print_below", True),
        ("drawdown_pct_above", True),
        ("drawdown_pct_below", True),
    ],
)
def test_window_required_by_comparator(comparator: str, expected: bool) -> None:
    assert window_required(comparator) is expected


def test_validate_accepts_liquidation_comparators_with_window() -> None:
    validate_rule_params("liquidation_above", 300)
    validate_rule_params("liquidation_below", 300)


def test_validate_rejects_liquidation_comparator_without_window() -> None:
    with pytest.raises(ValueError):
        validate_rule_params("liquidation_above", None)


def test_validate_accepts_large_print_comparators_with_window() -> None:
    validate_rule_params("large_print_above", 300)
    validate_rule_params("large_print_below", 300)


def test_validate_rejects_large_print_comparator_without_window() -> None:
    with pytest.raises(ValueError):
        validate_rule_params("large_print_above", None)


def test_validate_accepts_pct_change_with_window() -> None:
    validate_rule_params("pct_change_below", 3600)


@pytest.mark.parametrize("window", [None, 30, 90000])
def test_validate_rejects_bad_pct_change_window(window: int | None) -> None:
    with pytest.raises(ValueError):
        validate_rule_params("pct_change_below", window)


def test_validate_rejects_window_on_price_comparator() -> None:
    with pytest.raises(ValueError):
        validate_rule_params("above", 3600)


def test_validate_accepts_price_comparator_without_window() -> None:
    validate_rule_params("above", None)


def test_validate_rejects_unknown_comparator() -> None:
    with pytest.raises(ValueError):
        validate_rule_params("sideways", None)


def test_book_imbalance_threshold_must_be_a_fraction() -> None:
    validate_rule_params("book_imbalance_above", None, 0.5)
    validate_rule_params("book_imbalance_below", None, -1.0)
    with pytest.raises(ValueError):
        validate_rule_params("book_imbalance_above", None, 2.0)


def test_book_imbalance_comparator_takes_no_window() -> None:
    with pytest.raises(ValueError):
        validate_rule_params("book_imbalance_above", 300)


def test_allowed_intervals_match_stream_processor_output() -> None:
    # The stream-processor aggregates 1m, 5m and 1h candles; a rule for any
    # other interval would never be evaluated.
    assert ALLOWED_INTERVALS == {"1m", "5m", "1h"}


def test_validate_accepts_drawdown_comparators_with_window() -> None:
    validate_rule_params("drawdown_pct_above", 3600, 10.0)
    validate_rule_params("drawdown_pct_below", 3600, 10.0)


def test_validate_rejects_drawdown_comparator_without_window() -> None:
    with pytest.raises(ValueError):
        validate_rule_params("drawdown_pct_above", None, 10.0)


def test_drawdown_threshold_must_not_be_negative() -> None:
    with pytest.raises(ValueError, match="must not be negative"):
        validate_rule_params("drawdown_pct_above", 3600, -1.0)
