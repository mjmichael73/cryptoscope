"""Tests for large-print comparator evaluation and the bounded history."""

from __future__ import annotations

from app.domain.large_prints import evaluate_large_print, window_totals
from app.infra.large_print_history import LargePrintHistory

T0 = 1_710_000_000_000


def test_window_totals_sum_each_side():
    points = [
        (T0, True, 100.0, 2.0),
        (T0 + 1_000, False, 100.0, 3.0),
        (T0 + 2_000, True, 50.0, 1.0),
    ]
    totals = window_totals(points, 60, T0 + 2_000)
    assert totals.buy_notional == 250.0
    assert totals.sell_notional == 300.0
    assert totals.net == -50.0
    assert totals.points == 3


def test_window_totals_ignore_old_and_future_rows():
    points = [
        (T0 - 61_000, True, 100.0, 1.0),  # older than the window
        (T0, True, 100.0, 1.0),
        (T0 + 1, False, 100.0, 1.0),  # after the evaluated event
    ]
    totals = window_totals(points, 60, T0)
    assert totals.buy_notional == 100.0
    assert totals.sell_notional == 0.0


def test_large_print_above_fires_on_aggressive_buying():
    points = [(T0, True, 100.0, 10.0)]
    triggered, value = evaluate_large_print(
        "large_print_above", 500.0, 60, points, T0
    )
    assert triggered is True
    assert value == 1000.0


def test_large_print_below_fires_on_aggressive_selling():
    points = [(T0, False, 100.0, 10.0)]
    triggered, value = evaluate_large_print(
        "large_print_below", -500.0, 60, points, T0
    )
    assert triggered is True
    assert value == -1000.0


def test_large_print_comparator_ignores_other_comparators():
    points = [(T0, True, 100.0, 10.0)]
    triggered, value = evaluate_large_print("above", 0.0, 60, points, T0)
    assert triggered is False
    assert value == 1000.0


def test_sides_cancel_to_a_quiet_net():
    points = [
        (T0, True, 100.0, 5.0),
        (T0 + 1, False, 100.0, 5.0),
    ]
    triggered, value = evaluate_large_print(
        "large_print_above", 0.0, 60, points, T0 + 1
    )
    assert triggered is False
    assert value == 0.0


def test_history_ignores_a_redelivered_print():
    history = LargePrintHistory(maxlen=10)
    assert history.append("t", "BTCUSDT", T0, True, 100.0, 2.0) is True
    assert history.append("t", "BTCUSDT", T0, True, 100.0, 2.0) is False
    assert len(history.points("t", "BTCUSDT")) == 1


def test_history_keeps_series_apart():
    history = LargePrintHistory(maxlen=10)
    history.append("t1", "BTCUSDT", T0, True, 100.0, 1.0)
    history.append("t2", "BTCUSDT", T0, True, 100.0, 1.0)
    assert len(history.points("t1", "BTCUSDT")) == 1
    assert len(history.points("t2", "BTCUSDT")) == 1


def test_history_bounds_each_series():
    history = LargePrintHistory(maxlen=2)
    for index in range(3):
        history.append("t", "BTCUSDT", T0 + index, True, 100.0, 1.0)
    assert [point[0] for point in history.points("t", "BTCUSDT")] == [T0 + 1, T0 + 2]


def test_history_restores_oldest_first():
    history = LargePrintHistory(maxlen=10)
    history.restore(
        [
            ("t", "BTCUSDT", T0, True, 100.0, 1.0),
            ("t", "BTCUSDT", T0 + 1, False, 100.0, 1.0),
        ]
    )
    assert [point[0] for point in history.points("t", "BTCUSDT")] == [T0, T0 + 1]


def test_history_since_filter():
    history = LargePrintHistory(maxlen=10)
    history.append("t", "BTCUSDT", T0, True, 100.0, 1.0)
    history.append("t", "BTCUSDT", T0 + 5_000, True, 100.0, 1.0)
    assert [point[0] for point in history.points("t", "BTCUSDT", since_ms=T0 + 1)] == [
        T0 + 5_000
    ]
