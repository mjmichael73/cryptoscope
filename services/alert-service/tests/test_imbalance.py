"""Tests for book-imbalance comparator evaluation and the bounded history."""

from __future__ import annotations

from app.domain.imbalance import evaluate_imbalance
from app.infra.imbalance_history import ImbalanceHistory

T0 = 1_710_000_000_000


def test_above_fires_when_bids_dominate():
    triggered, value = evaluate_imbalance("book_imbalance_above", 0.5, [(T0, 0.6)])
    assert triggered is True
    assert value == 0.6


def test_below_fires_when_asks_dominate():
    triggered, value = evaluate_imbalance("book_imbalance_below", -0.5, [(T0, -0.7)])
    assert triggered is True
    assert value == -0.7


def test_no_data_stays_quiet():
    assert evaluate_imbalance("book_imbalance_above", 0.0, []) == (False, 0.0)


def test_newest_observation_is_the_one_compared():
    points = [(T0, -0.9), (T0 + 1, 0.8)]
    triggered, value = evaluate_imbalance("book_imbalance_above", 0.5, points)
    assert triggered is True
    assert value == 0.8


def test_other_comparator_never_fires():
    triggered, value = evaluate_imbalance("above", 0.0, [(T0, 0.6)])
    assert triggered is False
    assert value == 0.6


def test_history_ignores_a_redelivered_observation():
    history = ImbalanceHistory(maxlen=10)
    assert history.append("t", "BTCUSDT", T0, 0.4) is True
    assert history.append("t", "BTCUSDT", T0, 0.4) is False
    assert len(history.points("t", "BTCUSDT")) == 1


def test_history_keeps_series_apart():
    history = ImbalanceHistory(maxlen=10)
    history.append("t1", "BTCUSDT", T0, 0.4)
    history.append("t2", "BTCUSDT", T0, -0.4)
    assert history.points("t1", "BTCUSDT") == [(T0, 0.4)]
    assert history.points("t2", "BTCUSDT") == [(T0, -0.4)]


def test_history_bounds_each_series():
    history = ImbalanceHistory(maxlen=2)
    for index in range(3):
        history.append("t", "BTCUSDT", T0 + index, 0.1 * index)
    assert [point[0] for point in history.points("t", "BTCUSDT")] == [T0 + 1, T0 + 2]


def test_history_restores_oldest_first():
    history = ImbalanceHistory(maxlen=10)
    history.restore(
        [
            ("t", "BTCUSDT", T0, 0.1),
            ("t", "BTCUSDT", T0 + 1, 0.2),
        ]
    )
    assert history.points("t", "BTCUSDT") == [(T0, 0.1), (T0 + 1, 0.2)]
