"""Tests for liquidation comparator evaluation and the bounded history."""

from __future__ import annotations

from app.domain.liquidations import evaluate_liquidation, window_totals
from app.infra.liquidation_history import LiquidationHistory

T0 = 1_710_000_000_000


def test_window_totals_sum_each_side():
    points = [
        (T0, "long", 100.0, 2.0),
        (T0 + 1_000, "short", 100.0, 3.0),
        (T0 + 2_000, "long", 50.0, 1.0),
    ]
    totals = window_totals(points, 60, T0 + 2_000)
    assert totals.long_notional == 250.0
    assert totals.short_notional == 300.0
    assert totals.net == 50.0
    assert totals.points == 3


def test_window_totals_ignore_old_and_future_rows():
    points = [
        (T0 - 61_000, "long", 100.0, 1.0),  # older than the window
        (T0, "long", 100.0, 1.0),
        (T0 + 1, "short", 100.0, 1.0),  # after the evaluated event
    ]
    totals = window_totals(points, 60, T0)
    assert totals.long_notional == 100.0
    assert totals.short_notional == 0.0


def test_liquidation_above_fires_on_short_squeeze():
    points = [(T0, "short", 100.0, 10.0)]
    triggered, value = evaluate_liquidation("liquidation_above", 500.0, 60, points, T0)
    assert triggered is True
    assert value == 1000.0


def test_liquidation_below_fires_on_long_flush():
    points = [(T0, "long", 100.0, 10.0)]
    triggered, value = evaluate_liquidation("liquidation_below", -500.0, 60, points, T0)
    assert triggered is True
    assert value == -1000.0


def test_liquidation_comparator_ignores_other_comparators():
    points = [(T0, "long", 100.0, 10.0)]
    triggered, value = evaluate_liquidation("above", 0.0, 60, points, T0)
    assert triggered is False
    assert value == -1000.0


def test_sides_cancel_to_a_quiet_net():
    points = [
        (T0, "long", 100.0, 5.0),
        (T0 + 1, "short", 100.0, 5.0),
    ]
    triggered, value = evaluate_liquidation(
        "liquidation_above", 0.0, 60, points, T0 + 1
    )
    assert triggered is False
    assert value == 0.0


def test_history_ignores_a_redelivered_order():
    history = LiquidationHistory(maxlen=10)
    assert history.append("t", "BTCUSDT", T0, "long", 100.0, 2.0) is True
    assert history.append("t", "BTCUSDT", T0, "long", 100.0, 2.0) is False
    assert len(history.points("t", "BTCUSDT")) == 1


def test_history_keeps_series_apart():
    history = LiquidationHistory(maxlen=10)
    history.append("t1", "BTCUSDT", T0, "long", 100.0, 1.0)
    history.append("t2", "BTCUSDT", T0, "long", 100.0, 1.0)
    assert len(history.points("t1", "BTCUSDT")) == 1
    assert len(history.points("t2", "BTCUSDT")) == 1


def test_history_bounds_each_series():
    history = LiquidationHistory(maxlen=2)
    for index in range(3):
        history.append("t", "BTCUSDT", T0 + index, "long", 100.0, 1.0)
    assert [point[0] for point in history.points("t", "BTCUSDT")] == [T0 + 1, T0 + 2]


def test_history_restores_oldest_first():
    history = LiquidationHistory(maxlen=10)
    history.restore(
        [
            ("t", "BTCUSDT", T0, "long", 100.0, 1.0),
            ("t", "BTCUSDT", T0 + 1, "short", 100.0, 1.0),
        ]
    )
    assert [point[0] for point in history.points("t", "BTCUSDT")] == [T0, T0 + 1]


def test_history_since_filter():
    history = LiquidationHistory(maxlen=10)
    history.append("t", "BTCUSDT", T0, "long", 100.0, 1.0)
    history.append("t", "BTCUSDT", T0 + 5_000, "long", 100.0, 1.0)
    assert [point[0] for point in history.points("t", "BTCUSDT", since_ms=T0 + 1)] == [
        T0 + 5_000
    ]
