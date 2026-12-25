"""Tests for the pure alert-rule evaluation functions."""

from __future__ import annotations

import pytest

from app.domain.evaluation import (
    Bar,
    evaluate,
    evaluate_expression,
    evaluate_spread,
    rsi,
    spread_bps,
    spread_percentile_rank,
    spread_symbols,
)

MINUTE_MS = 60_000
HOUR_MS = 3_600_000


def closes(*prices: float, start_ms: int = 1_700_000_000_000, step_ms: int = MINUTE_MS):
    """Build a (open_time_ms, close) series, oldest first."""
    return [(start_ms + i * step_ms, price) for i, price in enumerate(prices)]


# ---------------------------------------------------------------------------
# Price level comparators
# ---------------------------------------------------------------------------


def test_above_triggers_when_close_above_threshold() -> None:
    assert evaluate("above", 100.0, None, closes(99.0, 101.0)) == (True, 101.0)


def test_above_does_not_trigger_at_threshold() -> None:
    assert evaluate("above", 100.0, None, closes(100.0)) == (False, 100.0)


def test_below_triggers_when_close_below_threshold() -> None:
    assert evaluate("below", 100.0, None, closes(101.0, 99.0)) == (True, 99.0)


def test_no_data_never_triggers() -> None:
    assert evaluate("above", 100.0, None, []) == (False, 0.0)


# ---------------------------------------------------------------------------
# Crossing comparators
# ---------------------------------------------------------------------------


def test_crosses_above_triggers_on_upward_cross() -> None:
    assert evaluate("crosses_above", 100.0, None, closes(99.0, 101.0)) == (True, 101.0)


def test_crosses_above_ignores_staying_above() -> None:
    assert evaluate("crosses_above", 100.0, None, closes(101.0, 102.0)) == (False, 102.0)


def test_crosses_above_ignores_staying_below() -> None:
    assert evaluate("crosses_above", 100.0, None, closes(98.0, 99.0)) == (False, 99.0)


def test_crosses_below_triggers_on_downward_cross() -> None:
    assert evaluate("crosses_below", 100.0, None, closes(101.0, 99.0)) == (True, 99.0)


def test_crosses_below_ignores_staying_below() -> None:
    assert evaluate("crosses_below", 100.0, None, closes(99.0, 98.0)) == (False, 98.0)


def test_crossing_needs_two_closes() -> None:
    assert evaluate("crosses_above", 100.0, None, closes(101.0)) == (False, 101.0)


# ---------------------------------------------------------------------------
# Percent-change comparators
# ---------------------------------------------------------------------------


def test_pct_change_below_triggers_on_big_drop() -> None:
    series = closes(100.0, start_ms=1_700_000_000_000)
    series += closes(94.0, start_ms=1_700_000_000_000 + HOUR_MS + MINUTE_MS)
    assert evaluate("pct_change_below", 5.0, 3600, series) == (True, -6.0)


def test_pct_change_below_ignores_small_drop() -> None:
    series = closes(100.0)
    series += closes(95.5, start_ms=1_700_000_000_000 + HOUR_MS + MINUTE_MS)
    assert evaluate("pct_change_below", 5.0, 3600, series) == (False, -4.5)


def test_pct_change_above_triggers_on_big_rally() -> None:
    series = closes(100.0)
    series += closes(106.0, start_ms=1_700_000_000_000 + HOUR_MS + MINUTE_MS)
    assert evaluate("pct_change_above", 5.0, 3600, series) == (True, 6.0)


def test_pct_change_requires_history_older_than_window() -> None:
    # Only 2 minutes of history: no baseline a full hour back exists yet.
    assert evaluate("pct_change_below", 5.0, 3600, closes(100.0, 90.0)) == (False, 90.0)


def test_pct_change_uses_latest_close_within_window_as_baseline() -> None:
    start = 1_700_000_000_000
    series = [(start, 100.0), (start + 2 * MINUTE_MS, 98.0)]
    series.append((start + HOUR_MS + MINUTE_MS, 93.1))
    # Baseline is the 100.0 close (the 98.0 close is newer than now-window).
    triggered, value = evaluate("pct_change_below", 5.0, 3600, series)
    assert triggered is True
    assert value == pytest.approx(-6.9)


# ---------------------------------------------------------------------------
# RSI comparators
# ---------------------------------------------------------------------------


def test_rsi_above_triggers_on_rising_series() -> None:
    rising = [100.0 + i for i in range(20)]
    assert evaluate("rsi_above", 70.0, None, closes(*rising)) == (True, 100.0)


def test_rsi_below_triggers_on_falling_series() -> None:
    falling = [200.0 - i for i in range(20)]
    assert evaluate("rsi_below", 30.0, None, closes(*falling)) == (True, 0.0)


def test_rsi_needs_period_plus_one_closes() -> None:
    rising = [100.0 + i for i in range(14)]  # one short of RSI(14)
    triggered, value = evaluate("rsi_above", 70.0, None, closes(*rising))
    assert triggered is False
    assert value == rising[-1]


def test_rsi_flat_series_is_neutral() -> None:
    flat = [100.0] * 20
    assert evaluate("rsi_above", 70.0, None, closes(*flat)) == (False, 50.0)
    assert evaluate("rsi_below", 30.0, None, closes(*flat)) == (False, 50.0)


def test_rsi_balanced_series_is_fifty() -> None:
    series = [100.0 + (i % 2) for i in range(15)]  # 7 gains, 7 losses of 1.0
    assert rsi(series) == pytest.approx(50.0)


# ---------------------------------------------------------------------------
# Robustness
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Cross-venue spread comparators
# ---------------------------------------------------------------------------


def test_spread_bps_is_relative_to_the_quote_leg() -> None:
    assert spread_bps(101.0, 100.0) == pytest.approx(100.0)
    assert spread_bps(99.0, 100.0) == pytest.approx(-100.0)


def test_spread_bps_handles_a_zero_quote() -> None:
    assert spread_bps(101.0, 0.0) == 0.0


def test_spread_above_triggers_on_an_aligned_pair() -> None:
    triggered, value = evaluate_spread(
        "spread_above", 50.0, closes(100.0, 101.0), closes(100.0, 100.0)
    )

    assert triggered is True
    assert value == pytest.approx(100.0)


def test_spread_below_triggers_on_a_discount() -> None:
    triggered, value = evaluate_spread("spread_below", 50.0, closes(99.0), closes(100.0))

    assert triggered is True
    assert value == pytest.approx(-100.0)


def test_spread_ignores_timestamps_only_one_leg_has() -> None:
    base = [(1_700_000_000_000, 101.0)]
    quote = [(1_700_000_060_000, 100.0)]

    assert evaluate_spread("spread_above", 1.0, base, quote) == (False, 0.0)


def test_spread_needs_both_legs() -> None:
    assert evaluate_spread("spread_above", 1.0, closes(101.0), []) == (False, 0.0)


def test_spread_zscore_triggers_on_an_outlier() -> None:
    # Nine flat pairs and one 100 bps print: mean 10 bps, population sd 30.
    base = closes(*([100.0] * 9 + [101.0]))
    quote = closes(*([100.0] * 10))

    triggered, value = evaluate_spread("spread_zscore_above", 2.0, base, quote)

    assert triggered is True
    assert value == pytest.approx(3.0)


def test_spread_zscore_needs_a_varying_baseline() -> None:
    flat_base = closes(*([100.0] * 5))
    flat_quote = closes(*([100.0] * 5))

    assert evaluate_spread("spread_zscore_above", 1.0, flat_base, flat_quote) == (
        False,
        0.0,
    )


def test_spread_percentile_rank_is_the_share_at_or_below_current() -> None:
    assert spread_percentile_rank([0.0, 10.0, 20.0, 30.0]) == pytest.approx(100.0)
    assert spread_percentile_rank([30.0, 10.0, 20.0, 0.0]) == pytest.approx(25.0)
    assert spread_percentile_rank([]) == 0.0


def test_spread_percentile_above_triggers_at_the_top_of_the_baseline() -> None:
    # Nine flat pairs and one 100 bps print: the newest spread is the maximum
    # of ten, so its rank is 100.
    base = closes(*([100.0] * 9 + [101.0]))
    quote = closes(*([100.0] * 10))

    triggered, value = evaluate_spread("spread_percentile_above", 95.0, base, quote)

    assert triggered is True
    assert value == pytest.approx(100.0)


def test_spread_percentile_below_triggers_at_the_bottom_of_the_baseline() -> None:
    base = closes(*([100.0] * 9 + [99.0]))
    quote = closes(*([100.0] * 10))

    triggered, value = evaluate_spread("spread_percentile_below", 10.0, base, quote)

    assert triggered is True
    assert value == pytest.approx(10.0)


def test_spread_percentile_needs_a_minimum_baseline() -> None:
    # Four aligned pairs: the newest is the maximum, but five points are the
    # floor before a rank means anything.
    base = closes(100.0, 100.0, 100.0, 101.0)
    quote = closes(100.0, 100.0, 100.0, 100.0)

    triggered, _ = evaluate_spread("spread_percentile_above", 50.0, base, quote)

    assert triggered is False


def test_composite_percentile_waits_for_the_minimum_baseline() -> None:
    tree = {
        "type": "and",
        "children": [
            condition(comparator="spread_percentile_above", threshold=95.0, symbol_b="BTCUSD"),
        ],
    }
    series = {
        "BTCUSDT": closes(100.0, 100.0, 101.0),
        "BTCUSD": closes(100.0, 100.0, 100.0),
    }

    result = evaluate_expression(tree, series)

    assert result.triggered is False
    assert result.ready is False


def test_spread_symbols_collects_only_spread_legs() -> None:
    tree = {
        "type": "and",
        "children": [
            condition(comparator="spread_percentile_above", threshold=95.0, symbol_b="BTCUSD"),
            condition(symbol="ETHUSDT", comparator="above", threshold=100.0),
        ],
    }

    assert spread_symbols(tree) == {"BTCUSDT", "BTCUSD"}


def test_unknown_comparator_never_triggers() -> None:
    assert evaluate("sideways", 1.0, None, closes(2.0)) == (False, 2.0)


def test_rsi_returns_none_for_short_series() -> None:
    assert rsi([100.0, 101.0]) is None


# ---------------------------------------------------------------------------
# Composite expressions
# ---------------------------------------------------------------------------


def condition(
    symbol: str = "BTCUSDT",
    comparator: str = "above",
    threshold: float = 100.0,
    window_seconds: int | None = None,
    symbol_b: str | None = None,
) -> dict:
    node: dict = {
        "type": "condition",
        "symbol": symbol,
        "comparator": comparator,
        "threshold": threshold,
        "window_seconds": window_seconds,
    }
    if symbol_b is not None:
        node["symbol_b"] = symbol_b
    return node


def _tree(**kwargs) -> dict:
    return {"type": "and", "children": [condition(**kwargs), condition(symbol="ETHUSDT")]}


def test_and_requires_every_condition() -> None:
    tree = _tree()
    series = {"BTCUSDT": closes(101.0), "ETHUSDT": closes(101.0)}

    result = evaluate_expression(tree, series)

    assert result.triggered is True
    assert result.ready is True
    assert result.symbol == "ETHUSDT"


def test_and_is_false_when_one_condition_misses() -> None:
    tree = _tree()
    series = {"BTCUSDT": closes(101.0), "ETHUSDT": closes(90.0)}

    result = evaluate_expression(tree, series)

    assert result.triggered is False
    assert result.symbol == "ETHUSDT"


def test_or_triggers_on_any_condition() -> None:
    tree = {
        "type": "or",
        "children": [
            condition(symbol="BTCUSDT", comparator="below", threshold=100.0),
            condition(symbol="ETHUSDT", comparator="above", threshold=100.0),
        ],
    }
    series = {"BTCUSDT": closes(101.0), "ETHUSDT": closes(101.0)}

    result = evaluate_expression(tree, series)

    assert result.triggered is True
    assert result.symbol == "ETHUSDT"


def test_not_inverts_a_decided_condition() -> None:
    tree = {"type": "not", "children": [condition(comparator="below", threshold=100.0)]}

    assert evaluate_expression(tree, {"BTCUSDT": closes(101.0)}).triggered is True


def test_not_does_not_fire_while_a_condition_is_unknown() -> None:
    """A crossing needs two closes; NOT of it must stay unknown, not true."""
    tree = {
        "type": "not",
        "children": [condition(comparator="crosses_above", threshold=100.0)],
    }

    result = evaluate_expression(tree, {"BTCUSDT": closes(101.0)})

    assert result.triggered is False
    assert result.ready is False


def test_missing_series_is_unknown_not_false() -> None:
    tree = _tree()
    series = {"BTCUSDT": closes(101.0)}

    result = evaluate_expression(tree, series)

    assert result.triggered is False
    assert result.ready is False


def test_and_with_a_false_child_is_false_even_when_another_is_unknown() -> None:
    """False dominates unknown for AND, so the tree can be decided early."""
    tree = {
        "type": "and",
        "children": [
            condition(symbol="BTCUSDT"),
            condition(symbol="ETHUSDT", comparator="crosses_above"),
        ],
    }

    result = evaluate_expression(tree, {"BTCUSDT": closes(50.0)})

    assert result.triggered is False
    assert result.ready is True


def test_or_with_a_true_child_is_true_even_when_another_is_unknown() -> None:
    tree = {
        "type": "or",
        "children": [
            condition(symbol="BTCUSDT", comparator="crosses_above", threshold=200.0),
            condition(symbol="ETHUSDT", comparator="above", threshold=100.0),
        ],
    }

    result = evaluate_expression(
        tree, {"BTCUSDT": closes(50.0), "ETHUSDT": closes(101.0)}
    )

    assert result.triggered is True
    assert result.symbol == "ETHUSDT"


def test_composite_condition_can_be_a_spread() -> None:
    tree = {
        "type": "and",
        "children": [
            condition(comparator="spread_above", threshold=50.0, symbol_b="BTCUSD"),
            condition(symbol="ETHUSDT", comparator="above", threshold=100.0),
        ],
    }
    series = {
        "BTCUSDT": closes(51_510.0),
        "BTCUSD": closes(51_000.0),
        "ETHUSDT": closes(101.0),
    }

    result = evaluate_expression(tree, series)

    assert result.triggered is True


def test_composite_spread_waits_for_an_aligned_quote_leg() -> None:
    tree = {"type": "and", "children": [condition(comparator="spread_above", threshold=1.0, symbol_b="BTCUSD")]}
    series = {
        "BTCUSDT": closes(52_000.0),
        "BTCUSD": closes(51_000.0, start_ms=1_700_000_000_000 - MINUTE_MS),
    }

    result = evaluate_expression(tree, series)

    assert result.triggered is False
    assert result.ready is False


def test_pct_change_condition_needs_the_window_baseline() -> None:
    tree = {
        "type": "and",
        "children": [condition(comparator="pct_change_below", threshold=5.0, window_seconds=3600)],
    }
    # Only one hour of 1m closes would be enough, one close is not.
    result = evaluate_expression(tree, {"BTCUSDT": closes(90.0)})

    assert result.triggered is False
    assert result.ready is False


# ---------------------------------------------------------------------------
# Order-flow comparators
# ---------------------------------------------------------------------------


def bars(*rows: tuple[float, float, float], start_ms: int = 1_700_000_000_000):
    """Build a Bar series from (close, buy_volume, volume), oldest first."""
    from app.domain.evaluation import Bar

    return [
        Bar(
            open_time_ms=start_ms + i * MINUTE_MS,
            close=close,
            buy_volume=buy,
            volume=volume,
        )
        for i, (close, buy, volume) in enumerate(rows)
    ]


def test_bar_delta_splits_volume_by_taker_side() -> None:
    from app.domain.evaluation import Bar

    bar = Bar(open_time_ms=0, close=100.0, buy_volume=3.0, volume=5.0)
    assert bar.sell_volume == 2.0
    assert bar.delta == 1.0


def test_delta_divergence_triggers_on_bullish_divergence() -> None:
    series = bars(
        (100.0, 0.0, 10.0),
        (99.0, 0.0, 0.0),
        (98.0, 0.0, 0.0),
        (97.0, 0.0, 0.0),
        (96.0, 0.0, 0.0),
        (90.0, 20.0, 20.0),
    )
    triggered, value = evaluate("delta_divergence", 0.0, None, [], series)
    assert triggered is True
    assert value == pytest.approx(20.0)


def test_delta_divergence_triggers_on_bearish_divergence() -> None:
    series = bars(
        (100.0, 10.0, 10.0),
        (101.0, 0.0, 0.0),
        (102.0, 0.0, 0.0),
        (103.0, 0.0, 0.0),
        (104.0, 0.0, 0.0),
        (110.0, 0.0, 20.0),
    )
    triggered, value = evaluate("delta_divergence", 0.0, None, [], series)
    assert triggered is True
    assert value == pytest.approx(-20.0)


def test_delta_divergence_threshold_filters_small_gaps() -> None:
    series = bars(
        (100.0, 0.0, 10.0),
        (99.0, 0.0, 0.0),
        (98.0, 0.0, 0.0),
        (97.0, 0.0, 0.0),
        (96.0, 0.0, 0.0),
        (90.0, 20.0, 20.0),
    )
    assert evaluate("delta_divergence", 25.0, None, [], series)[0] is False


def test_delta_divergence_needs_the_lookback_history() -> None:
    series = bars((100.0, 0.0, 10.0), (90.0, 20.0, 20.0))
    assert evaluate("delta_divergence", 0.0, None, [], series) == (False, 0.0)


def test_absorption_triggers_on_heavy_volume_without_a_move() -> None:
    series = bars(
        (100.0, 0.0, 10.0),
        (101.0, 0.0, 10.0),
        (102.0, 0.0, 10.0),
        (103.0, 0.0, 10.0),
        (104.0, 0.0, 10.0),
        (104.0, 5.0, 40.0),
    )
    triggered, value = evaluate("absorption", 3.0, None, [], series)
    assert triggered is True
    assert value == pytest.approx(4.0)


def test_absorption_requires_a_large_move_to_be_absorbed() -> None:
    series = bars(
        (100.0, 0.0, 10.0),
        (101.0, 0.0, 10.0),
        (102.0, 0.0, 10.0),
        (103.0, 0.0, 10.0),
        (104.0, 0.0, 10.0),
        (120.0, 5.0, 40.0),
    )
    assert evaluate("absorption", 3.0, None, [], series)[0] is False


def test_expression_orderflow_condition_waits_for_bars() -> None:
    tree = {
        "type": "not",
        "children": [
            {
                "type": "condition",
                "symbol": "BTCUSDT",
                "comparator": "delta_divergence",
                "threshold": 0.0,
            }
        ],
    }
    result = evaluate_expression(tree, {"BTCUSDT": closes(100.0, 90.0)}, {"BTCUSDT": []})
    assert result.triggered is False
    assert result.ready is False


def test_expression_orderflow_condition_fires_with_bars() -> None:
    tree = {
        "type": "condition",
        "symbol": "BTCUSDT",
        "comparator": "delta_divergence",
        "threshold": 0.0,
    }
    series = bars(
        (100.0, 0.0, 10.0),
        (99.0, 0.0, 0.0),
        (98.0, 0.0, 0.0),
        (97.0, 0.0, 0.0),
        (96.0, 0.0, 0.0),
        (90.0, 20.0, 20.0),
    )
    result = evaluate_expression(
        tree,
        {"BTCUSDT": [(bar.open_time_ms, bar.close) for bar in series]},
        {"BTCUSDT": series},
    )
    assert result.triggered is True


def test_drawdown_pct_above_fires_when_drop_from_peak_exceeds_threshold() -> None:
    # Peak 100, current 85 => 15% drawdown, over a 10-min window.
    series = [
        (0, 90.0),
        (60_000, 100.0),
        (120_000, 95.0),
        (180_000, 85.0),
    ]
    triggered, value = evaluate("drawdown_pct_above", 10.0, 600, series)
    assert triggered is True
    assert value == pytest.approx(15.0)


def test_drawdown_pct_above_does_not_fire_when_drop_is_small() -> None:
    series = [(0, 100.0), (60_000, 100.0), (120_000, 95.0)]
    triggered, value = evaluate("drawdown_pct_above", 10.0, 600, series)
    assert triggered is False
    assert value == pytest.approx(5.0)


def test_drawdown_pct_below_fires_when_drawdown_is_under_threshold() -> None:
    series = [(0, 100.0), (60_000, 100.0), (120_000, 97.0)]
    triggered, value = evaluate("drawdown_pct_below", 5.0, 600, series)
    assert triggered is True
    assert value == pytest.approx(3.0)


def test_drawdown_uses_peak_within_window_not_old_peak() -> None:
    # Old peak 200 is outside the 2-min window; window peak is 100.
    series = [
        (0, 200.0),
        (60_000, 80.0),
        (120_000, 100.0),
        (180_000, 90.0),
    ]
    triggered, value = evaluate("drawdown_pct_above", 15.0, 120, series)
    assert triggered is False
    assert value == pytest.approx(10.0)


def test_drawdown_stays_untriggered_without_window_baseline() -> None:
    # No point at or before window start -> not ready/warm enough.
    series = [(60_000, 100.0), (120_000, 80.0)]
    tree = {
        "type": "condition",
        "symbol": "BTCUSDT",
        "comparator": "drawdown_pct_above",
        "threshold": 10.0,
        "window_seconds": 300,
    }
    result = evaluate_expression(tree, {"BTCUSDT": series})
    assert result.ready is False
    assert result.triggered is False


def test_volume_spike_above_fires_when_volume_is_multiple_of_average() -> None:
    # Baseline bars average volume = 100; current = 350 => 3.5x.
    series = bars(
        (100.0, 0.0, 100.0),
        (100.0, 0.0, 100.0),
        (100.0, 0.0, 100.0),
        (100.0, 0.0, 350.0),
    )
    closes = [(bar.open_time_ms, bar.close) for bar in series]
    triggered, value = evaluate("volume_spike_above", 3.0, 600, closes, series)
    assert triggered is True
    assert value == pytest.approx(3.5)


def test_volume_spike_above_does_not_fire_when_volume_is_normal() -> None:
    series = bars(
        (100.0, 0.0, 100.0),
        (100.0, 0.0, 100.0),
        (100.0, 0.0, 150.0),
    )
    closes = [(bar.open_time_ms, bar.close) for bar in series]
    triggered, value = evaluate("volume_spike_above", 3.0, 600, closes, series)
    assert triggered is False
    assert value == pytest.approx(1.5)


def test_volume_spike_below_fires_when_volume_is_unusually_quiet() -> None:
    series = bars(
        (100.0, 0.0, 100.0),
        (100.0, 0.0, 100.0),
        (100.0, 0.0, 20.0),
    )
    closes = [(bar.open_time_ms, bar.close) for bar in series]
    triggered, value = evaluate("volume_spike_below", 0.5, 600, closes, series)
    assert triggered is True
    assert value == pytest.approx(0.2)


def test_volume_spike_uses_window_and_ignores_old_baseline() -> None:
    # Old huge-volume bar is outside the 60s window; baseline is just the 100 bar.
    series = [
        Bar(open_time_ms=0, close=100.0, buy_volume=0.0, volume=1000.0),
        Bar(open_time_ms=60_000, close=100.0, buy_volume=0.0, volume=100.0),
        Bar(open_time_ms=120_000, close=100.0, buy_volume=0.0, volume=250.0),
    ]
    closes = [(bar.open_time_ms, bar.close) for bar in series]
    triggered, value = evaluate("volume_spike_above", 2.0, 60, closes, series)
    assert triggered is True
    assert value == pytest.approx(2.5)


def test_volume_spike_stays_untriggered_without_baseline() -> None:
    series = bars((100.0, 0.0, 500.0))
    closes = [(bar.open_time_ms, bar.close) for bar in series]
    triggered, _ = evaluate("volume_spike_above", 2.0, 600, closes, series)
    assert triggered is False
