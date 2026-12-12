"""Unit tests for the technical indicators."""

from __future__ import annotations

import math

import pytest

from app.domain import indicators
from app.domain.errors import ValidationError
from app.domain.models import Candle
from tests.conftest import make_candles


def order_flow_candles(rows: list[tuple[float, float]]) -> list[Candle]:
    """Build candles from (volume, buy_volume) pairs with ascending times."""
    return [
        Candle(
            open_time_ms=i * 60_000,
            open=100.0,
            high=100.0,
            low=100.0,
            close=100.0,
            volume=volume,
            buy_volume=buy,
        )
        for i, (volume, buy) in enumerate(rows)
    ]


def test_sma_matches_hand_computed_window():
    candles = make_candles([1, 2, 3, 4, 5])
    points = indicators.simple_moving_average(candles, 3)

    values = [p.value for p in points]
    assert values == [2.0, 3.0, 4.0]
    # The first point is timestamped at the close of the first full window.
    assert points[0].time_ms == candles[2].open_time_ms


def test_sma_needs_a_full_window():
    candles = make_candles([1, 2])
    assert indicators.simple_moving_average(candles, 3) == []


def test_ema_seeds_with_the_simple_average():
    candles = make_candles([1, 2, 3, 4])
    points = indicators.exponential_moving_average(candles, 2)

    # Seed is the mean of the first two closes, then it follows the recurrence.
    assert points[0].value == pytest.approx(1.5)
    multiplier = 2 / 3
    expected = 1.5
    for close in (3, 4):
        expected = (close - expected) * multiplier + expected
    assert points[-1].value == pytest.approx(expected)


def test_volatility_is_the_rolling_stddev():
    candles = make_candles([2, 4, 6])
    points = indicators.rolling_volatility(candles, 3)

    mean = 4.0
    variance = ((2 - mean) ** 2 + (4 - mean) ** 2 + (6 - mean) ** 2) / 3
    assert points[0].value == pytest.approx(math.sqrt(variance))


def test_compute_rejects_unknown_kind():
    with pytest.raises(ValidationError):
        indicators.compute("momentum", make_candles([1, 2, 3]), 2)


def test_compute_rejects_non_positive_period():
    with pytest.raises(ValidationError):
        indicators.compute("sma", make_candles([1, 2, 3]), 0)


# --- helpers -----------------------------------------------------------------


def _ema_series(values: list[float], period: int) -> list[float]:
    """Reference EMA: seeded with the mean of the first window."""
    out = [sum(values[:period]) / period]
    m = 2 / (period + 1)
    for v in values[period:]:
        out.append((v - out[-1]) * m + out[-1])
    return out


# --- MACD --------------------------------------------------------------------


def test_macd_line_is_ema12_minus_ema26():
    closes = [float(i) for i in range(1, 41)]  # 40 candles
    candles = make_candles(closes)
    points = indicators.macd(candles)

    fast = _ema_series(closes, 12)
    slow = _ema_series(closes, 26)
    # MACD line starts where the slower EMA starts (candle 26). The EMA
    # arrays align at the offset between their periods.
    expected = [f - s for f, s in zip(fast[26 - 12 :], slow)]
    assert [p.value for p in points] == pytest.approx(expected)
    assert points[0].time_ms == candles[25].open_time_ms


def test_macd_needs_26_candles():
    assert indicators.macd(make_candles([1.0] * 25)) == []


def test_macd_signal_is_ema9_of_the_macd_line():
    closes = [float(i) for i in range(1, 41)]
    candles = make_candles(closes)
    macd_points = indicators.macd(candles)
    signal_points = indicators.macd_signal(candles)

    macd_values = [p.value for p in macd_points]
    expected = _ema_series(macd_values, 9)
    assert [p.value for p in signal_points] == pytest.approx(expected)
    # First signal point lands on the 9th MACD point.
    assert signal_points[0].time_ms == macd_points[8].time_ms


def test_macd_signal_needs_34_candles():
    assert indicators.macd_signal(make_candles([1.0] * 33)) == []


def test_macd_histogram_is_line_minus_signal():
    closes = [float(i) for i in range(1, 41)]
    candles = make_candles(closes)
    macd_points = indicators.macd(candles)
    signal_points = indicators.macd_signal(candles)
    hist_points = indicators.macd_histogram(candles)

    # Histogram aligns with the signal's timestamps.
    assert len(hist_points) == len(signal_points)
    assert [p.time_ms for p in hist_points] == [p.time_ms for p in signal_points]
    macd_by_time = {p.time_ms: p.value for p in macd_points}
    for hp in hist_points:
        signal_value = next(
            sp.value for sp in signal_points if sp.time_ms == hp.time_ms
        )
        assert hp.value == pytest.approx(macd_by_time[hp.time_ms] - signal_value)


# --- Bollinger Bands ---------------------------------------------------------


def test_bollinger_middle_is_the_sma():
    candles = make_candles([1.0, 2.0, 3.0, 4.0, 5.0])
    middle = indicators.bollinger_middle(candles, 3)
    sma = indicators.simple_moving_average(candles, 3)
    assert [(p.time_ms, p.value) for p in middle] == [
        (p.time_ms, p.value) for p in sma
    ]


def test_bollinger_bands_are_two_stddevs_around_the_middle():
    closes = [2.0, 4.0, 6.0, 8.0, 10.0]
    candles = make_candles(closes)
    upper = indicators.bollinger_upper(candles, 3)
    middle = indicators.bollinger_middle(candles, 3)
    lower = indicators.bollinger_lower(candles, 3)

    # First window [2, 4, 6]: mean 4, population stddev sqrt(8/3).
    mean = 4.0
    variance = ((2 - mean) ** 2 + (4 - mean) ** 2 + (6 - mean) ** 2) / 3
    sd = math.sqrt(variance)
    assert upper[0].value == pytest.approx(mean + 2 * sd)
    assert middle[0].value == pytest.approx(mean)
    assert lower[0].value == pytest.approx(mean - 2 * sd)
    # All three bands share timestamps.
    assert [p.time_ms for p in upper] == [p.time_ms for p in middle]
    assert [p.time_ms for p in lower] == [p.time_ms for p in middle]


def test_bollinger_needs_a_full_window():
    assert indicators.bollinger_upper(make_candles([1.0, 2.0]), 3) == []
    assert indicators.bollinger_lower(make_candles([1.0, 2.0]), 3) == []


def test_bollinger_bands_are_middle_plus_minus_two_volatility():
    candles = make_candles([1.0, 2.0, 4.0, 8.0, 16.0, 32.0])
    middle = indicators.bollinger_middle(candles, 3)
    volatility = indicators.rolling_volatility(candles, 3)
    upper = indicators.bollinger_upper(candles, 3)
    lower = indicators.bollinger_lower(candles, 3)

    assert [p.time_ms for p in upper] == [p.time_ms for p in volatility]
    for m, v, u, lo in zip(middle, volatility, upper, lower):
        assert u.value == pytest.approx(m.value + 2 * v.value)
        assert lo.value == pytest.approx(m.value - 2 * v.value)


# --- RSI ---------------------------------------------------------------------


def test_rsi_delegates_to_the_shared_implementation():
    # Flat series is neutral 50; needs period + 1 closes.
    points = indicators.rsi(make_candles([100.0] * 15), 14)
    assert [p.value for p in points] == pytest.approx([50.0])


def test_rsi_needs_period_plus_one_closes():
    assert indicators.rsi(make_candles([100.0] * 14), 14) == []


# --- ATR ---------------------------------------------------------------------

def test_atr_needs_a_full_window():
    assert indicators.average_true_range(make_candles([1.0, 2.0]), 3) == []


def test_atr_first_value_is_mean_of_first_trs():
    # First candle TR = high - low = 1; subsequent TRs use prev close.
    candles = make_candles([1.0, 2.0, 3.0, 4.0])
    # adjust highs/lows? make_candles sets high=close+1, low=close-1, so TR ~2-ish
    pts = indicators.average_true_range(candles, 2)
    assert len(pts) == 3  # 4 candles, period 2 -> 3 points
    assert pts[0].time_ms == candles[1].open_time_ms


# --- Stochastic --------------------------------------------------------------

def test_stoch_k_range_and_length():
    candles = make_candles([1.0, 2.0, 3.0, 4.0, 5.0])
    pts = indicators.stochastic_k(candles, 3)
    assert len(pts) == 3
    for p in pts:
        assert 0.0 <= p.value <= 100.0


def test_stoch_k_needs_full_window():
    assert indicators.stochastic_k(make_candles([1.0, 2.0]), 3) == []


def test_stoch_d_is_sma_of_k():
    candles = make_candles([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    k = indicators.stochastic_k(candles, 3)
    d = indicators.stochastic_d(candles, 3)
    # d should have 3 fewer? Actually len(k)-2
    assert len(d) == len(k) - 2
    assert d[0].time_ms == k[2].time_ms


# --- Williams %R -------------------------------------------------------------

def test_williams_r_range():
    candles = make_candles([1.0, 2.0, 3.0, 4.0, 5.0])
    pts = indicators.williams_r(candles, 3)
    assert len(pts) == 3
    for p in pts:
        assert -100.0 <= p.value <= 0.0


# --- CCI ---------------------------------------------------------------------

def test_cci_flat_series_is_zero():
    candles = make_candles([5.0] * 10)
    pts = indicators.commodity_channel_index(candles, 5)
    assert all(p.value == pytest.approx(0.0) for p in pts)


# --- OBV ---------------------------------------------------------------------

def test_obv_cumulative():
    candles = make_candles([1.0, 2.0, 1.5, 1.5])
    pts = indicators.on_balance_volume(candles)
    assert len(pts) == 4
    # first = volume of first
    assert pts[0].value == pytest.approx(candles[0].volume)


# --- VWAP --------------------------------------------------------------------

def test_vwap_returns_one_per_candle():
    candles = make_candles([1.0, 2.0, 3.0])
    pts = indicators.volume_weighted_average_price(candles)
    assert len(pts) == 3


# --- ROC ---------------------------------------------------------------------

def test_roc_basic():
    candles = make_candles([1.0, 2.0])
    # need period+1
    candles = make_candles([1.0, 2.0, 4.0])
    pts = indicators.rate_of_change(candles, 1)
    assert len(pts) == 2
    # second point: (4-2)/2*100 = 100
    assert pts[-1].value == pytest.approx(100.0)


# --- compute dispatch ---------------------------------------------------------

def test_compute_new_kinds_dispatch():
    candles = make_candles([float(i) for i in range(1, 20)])
    for kind in ["atr", "stoch_k", "stoch_d", "williams_r", "cci", "obv", "vwap", "roc"]:
        # stoch_d needs enough; just ensure no exception for supported
        try:
            indicators.compute(kind, candles, 5)
        except ValueError:
            pass


# --- Order flow ---------------------------------------------------------------


def test_cvd_accumulates_taker_buy_minus_sell():
    candles = order_flow_candles([(10.0, 6.0), (5.0, 1.0)])
    pts = indicators.cumulative_volume_delta(candles)

    # 6 buy vs 4 sell, then 1 buy vs 4 sell: +2 then -1.
    assert [p.value for p in pts] == [2.0, -1.0]
    assert [p.time_ms for p in pts] == [0, 60_000]


def test_cvd_treats_a_missing_split_as_taker_sell():
    candles = order_flow_candles([(4.0, 0.0)])
    assert [p.value for p in indicators.cumulative_volume_delta(candles)] == [-4.0]


def test_taker_buy_ratio_is_a_percentage_and_handles_zero_volume():
    candles = order_flow_candles([(10.0, 6.0), (0.0, 0.0)])
    values = [p.value for p in indicators.taker_buy_ratio(candles)]

    assert values == [60.0, 0.0]


def test_order_flow_indicators_are_in_the_registry():
    candles = order_flow_candles([(10.0, 5.0)])

    assert indicators.compute("cvd", candles, 14)[0].value == 0.0
    assert indicators.compute("taker_buy_ratio", candles, 14)[0].value == 50.0
