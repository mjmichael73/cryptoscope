"""Tests for the rolling price history."""

from __future__ import annotations

from app.infra.history import PriceHistory

TENANT = "11111111-1111-1111-1111-111111111111"
OTHER_TENANT = "22222222-2222-2222-2222-222222222222"


def test_closes_returns_series_oldest_first() -> None:
    history = PriceHistory()
    history.append(TENANT, "BTCUSDT", "1m", 1_000, 100.0)
    history.append(TENANT, "BTCUSDT", "1m", 2_000, 101.0)

    assert history.closes(TENANT, "BTCUSDT", "1m") == [(1_000, 100.0), (2_000, 101.0)]


def test_series_are_isolated_per_symbol_and_interval() -> None:
    history = PriceHistory()
    history.append(TENANT, "BTCUSDT", "1m", 1_000, 100.0)
    history.append(TENANT, "ETHUSDT", "1m", 1_000, 3_000.0)
    history.append(TENANT, "BTCUSDT", "1h", 1_000, 99.0)

    assert history.closes(TENANT, "BTCUSDT", "1m") == [(1_000, 100.0)]
    assert history.closes(TENANT, "ETHUSDT", "1m") == [(1_000, 3_000.0)]
    assert history.closes(TENANT, "BTCUSDT", "1h") == [(1_000, 99.0)]


def test_series_are_isolated_per_tenant() -> None:
    history = PriceHistory()
    history.append(TENANT, "BTCUSDT", "1m", 1_000, 100.0)
    history.append(OTHER_TENANT, "BTCUSDT", "1m", 1_000, 200.0)

    assert history.closes(TENANT, "BTCUSDT", "1m") == [(1_000, 100.0)]
    assert history.closes(OTHER_TENANT, "BTCUSDT", "1m") == [(1_000, 200.0)]


def test_maxlen_evicts_oldest_closes() -> None:
    history = PriceHistory(maxlen=3)
    for i in range(1, 5):
        history.append(TENANT, "BTCUSDT", "1m", i * 1_000, float(i))

    assert history.closes(TENANT, "BTCUSDT", "1m") == [
        (2_000, 2.0),
        (3_000, 3.0),
        (4_000, 4.0),
    ]


def test_closes_returns_the_evaluation_slice_by_default_and_full_on_request() -> None:
    # Retention holds five closes; the evaluation slice is the newest three.
    history = PriceHistory(maxlen=5, eval_maxlen=3)
    for i in range(1, 6):
        history.append(TENANT, "BTCUSDT", "1m", i * 1_000, float(i))

    assert history.closes(TENANT, "BTCUSDT", "1m") == [
        (3_000, 3.0),
        (4_000, 4.0),
        (5_000, 5.0),
    ]
    assert history.closes(TENANT, "BTCUSDT", "1m", full=True) == [
        (1_000, 1.0),
        (2_000, 2.0),
        (3_000, 3.0),
        (4_000, 4.0),
        (5_000, 5.0),
    ]
    assert history.maxlen == 5
    assert history.retention_maxlen == 5
    assert history.eval_maxlen == 3


def test_eval_maxlen_defaults_to_maxlen() -> None:
    history = PriceHistory(maxlen=3)
    assert history.eval_maxlen == 3


def test_repeated_candle_replaces_instead_of_duplicating() -> None:
    history = PriceHistory()
    history.append(TENANT, "BTCUSDT", "1m", 1_000, 100.0)
    history.append(TENANT, "BTCUSDT", "1m", 1_000, 105.0)

    assert history.closes(TENANT, "BTCUSDT", "1m") == [(1_000, 105.0)]


def test_restore_loads_series_in_order() -> None:
    history = PriceHistory(maxlen=2)
    history.restore(
        [
            (TENANT, "BTCUSDT", "1m", 1_000, 100.0),
            (TENANT, "BTCUSDT", "1m", 2_000, 101.0),
            (TENANT, "BTCUSDT", "1m", 3_000, 102.0),
        ]
    )

    assert history.closes(TENANT, "BTCUSDT", "1m") == [(2_000, 101.0), (3_000, 102.0)]


def test_restore_series_replaces_existing_and_respects_maxlen() -> None:
    history = PriceHistory(maxlen=2)
    history.append(TENANT, "BTCUSDT", "1m", 1_000, 100.0)

    history.restore_series(
        TENANT, "BTCUSDT", "1m", [(2_000, 101.0), (3_000, 102.0), (4_000, 103.0)]
    )

    assert history.closes(TENANT, "BTCUSDT", "1m") == [(3_000, 102.0), (4_000, 103.0)]


def test_unknown_series_is_empty() -> None:
    history = PriceHistory()
    assert history.closes(TENANT, "BTCUSDT", "5m") == []
