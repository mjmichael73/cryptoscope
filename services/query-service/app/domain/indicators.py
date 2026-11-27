"""Technical indicators computed from a candle series.

These are pure functions over the closing prices so they are trivial to unit
test and free of any I/O. The query service fetches candles from ClickHouse and
then folds them through one of these.
"""

from __future__ import annotations

import math

from cryptoscope_shared.indicators import rsi_series as shared_rsi_series

from app.domain.errors import ValidationError
from app.domain.models import Candle, IndicatorPoint

SUPPORTED = {
    "sma",
    "ema",
    "volatility",
    "macd",
    "macd_signal",
    "macd_histogram",
    "bb_upper",
    "bb_middle",
    "bb_lower",
    "rsi",
    "atr",
    "stoch_k",
    "stoch_d",
    "williams_r",
    "cci",
    "obv",
    "vwap",
    "roc",
    "cvd",
    "taker_buy_ratio",
}

# MACD standard constants.
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9


def compute(kind: str, candles: list[Candle], period: int) -> list[IndicatorPoint]:
    if kind not in SUPPORTED:
        raise ValidationError(f"unsupported indicator: {kind}")
    if period <= 0:
        raise ValidationError("period must be positive")

    if kind == "sma":
        return simple_moving_average(candles, period)
    if kind == "ema":
        return exponential_moving_average(candles, period)
    if kind == "volatility":
        return rolling_volatility(candles, period)
    if kind == "macd":
        return macd(candles)
    if kind == "macd_signal":
        return macd_signal(candles)
    if kind == "macd_histogram":
        return macd_histogram(candles)
    if kind == "bb_upper":
        return bollinger_upper(candles, period)
    if kind == "bb_middle":
        return bollinger_middle(candles, period)
    if kind == "bb_lower":
        return bollinger_lower(candles, period)
    if kind == "atr":
        return average_true_range(candles, period)
    if kind == "stoch_k":
        return stochastic_k(candles, period)
    if kind == "stoch_d":
        return stochastic_d(candles, period)
    if kind == "williams_r":
        return williams_r(candles, period)
    if kind == "cci":
        return commodity_channel_index(candles, period)
    if kind == "obv":
        return on_balance_volume(candles)
    if kind == "vwap":
        return volume_weighted_average_price(candles)
    if kind == "roc":
        return rate_of_change(candles, period)
    if kind == "cvd":
        return cumulative_volume_delta(candles)
    if kind == "taker_buy_ratio":
        return taker_buy_ratio(candles)
    return rsi(candles, period)


def _ema(values: list[float], period: int) -> list[float]:
    """EMA over raw values, seeded with the mean of the first window."""
    if len(values) < period:
        return []
    out = [sum(values[:period]) / period]
    multiplier = 2 / (period + 1)
    for value in values[period:]:
        out.append((value - out[-1]) * multiplier + out[-1])
    return out


def simple_moving_average(candles: list[Candle], period: int) -> list[IndicatorPoint]:
    if len(candles) < period:
        return []
    points: list[IndicatorPoint] = []
    window_sum = sum(c.close for c in candles[:period])
    points.append(IndicatorPoint(candles[period - 1].open_time_ms, window_sum / period))
    for i in range(period, len(candles)):
        window_sum += candles[i].close - candles[i - period].close
        points.append(IndicatorPoint(candles[i].open_time_ms, window_sum / period))
    return points


def exponential_moving_average(
    candles: list[Candle], period: int
) -> list[IndicatorPoint]:
    values = [c.close for c in candles]
    ema_values = _ema(values, period)
    return [
        IndicatorPoint(candles[period - 1 + i].open_time_ms, v)
        for i, v in enumerate(ema_values)
    ]


def rolling_volatility(candles: list[Candle], period: int) -> list[IndicatorPoint]:
    """Standard deviation of close prices over a rolling window."""
    if len(candles) < period:
        return []
    points: list[IndicatorPoint] = []
    for i in range(period - 1, len(candles)):
        window = [c.close for c in candles[i - period + 1 : i + 1]]
        mean = sum(window) / period
        variance = sum((x - mean) ** 2 for x in window) / period
        points.append(IndicatorPoint(candles[i].open_time_ms, math.sqrt(variance)))
    return points


def macd(candles: list[Candle]) -> list[IndicatorPoint]:
    """MACD line: EMA(12) − EMA(26) of the closes."""
    closes = [c.close for c in candles]
    fast = _ema(closes, MACD_FAST)
    slow = _ema(closes, MACD_SLOW)
    if not slow:
        return []
    offset = MACD_SLOW - MACD_FAST
    # Both EMAs start at their own window's end; align their timestamps.
    return [
        IndicatorPoint(candles[MACD_SLOW - 1 + i].open_time_ms, f - s)
        for i, (f, s) in enumerate(zip(fast[offset:], slow))
    ]


def macd_signal(candles: list[Candle]) -> list[IndicatorPoint]:
    """Signal line: EMA(9) of the MACD line."""
    line = [p.value for p in macd(candles)]
    signal_values = _ema(line, MACD_SIGNAL)
    if not signal_values:
        return []
    line_points = macd(candles)
    start = MACD_SIGNAL - 1
    return [
        IndicatorPoint(line_points[start + i].time_ms, v)
        for i, v in enumerate(signal_values)
    ]


def macd_histogram(candles: list[Candle]) -> list[IndicatorPoint]:
    """Histogram: MACD line − signal line, aligned with the signal."""
    line_points = macd(candles)
    signal_points = macd_signal(candles)
    if not signal_points:
        return []
    line_by_time = {p.time_ms: p.value for p in line_points}
    return [
        IndicatorPoint(sp.time_ms, line_by_time[sp.time_ms] - sp.value)
        for sp in signal_points
    ]


def bollinger_middle(candles: list[Candle], period: int) -> list[IndicatorPoint]:
    """Bollinger middle band: the SMA of the closes."""
    return simple_moving_average(candles, period)


def _bollinger_deviation(candles: list[Candle], period: int) -> list[float]:
    """Population stddev of the closes over each rolling window."""
    deviations: list[float] = []
    for i in range(period - 1, len(candles)):
        window = [c.close for c in candles[i - period + 1 : i + 1]]
        mean = sum(window) / period
        variance = sum((x - mean) ** 2 for x in window) / period
        deviations.append(math.sqrt(variance))
    return deviations


def bollinger_upper(candles: list[Candle], period: int) -> list[IndicatorPoint]:
    middle = simple_moving_average(candles, period)
    deviations = _bollinger_deviation(candles, period)
    return [
        IndicatorPoint(mp.time_ms, mp.value + 2 * sd)
        for mp, sd in zip(middle, deviations)
    ]


def bollinger_lower(candles: list[Candle], period: int) -> list[IndicatorPoint]:
    middle = simple_moving_average(candles, period)
    deviations = _bollinger_deviation(candles, period)
    return [
        IndicatorPoint(mp.time_ms, mp.value - 2 * sd)
        for mp, sd in zip(middle, deviations)
    ]


def rsi(candles: list[Candle], period: int) -> list[IndicatorPoint]:
    """RSI over the closes, one point per close once enough history exists."""
    closes = [c.close for c in candles]
    series = shared_rsi_series(closes, period)
    return [
        IndicatorPoint(candles[i].open_time_ms, value)
        for i, value in enumerate(series)
        if value is not None
    ]


# --- ATR ---------------------------------------------------------------------


def _true_ranges(candles: list[Candle]) -> list[float]:
    """True range for each candle, using the previous close where available."""
    trs = [candles[0].high - candles[0].low]
    for i in range(1, len(candles)):
        prev_close = candles[i - 1].close
        tr = max(
            candles[i].high - candles[i].low,
            abs(candles[i].high - prev_close),
            abs(candles[i].low - prev_close),
        )
        trs.append(tr)
    return trs


def average_true_range(candles: list[Candle], period: int) -> list[IndicatorPoint]:
    """Wilder's ATR: smoothed true range over ``period`` candles."""
    if len(candles) < period:
        return []
    trs = _true_ranges(candles)
    atr_value = sum(trs[:period]) / period
    points = [IndicatorPoint(candles[period - 1].open_time_ms, atr_value)]
    for i in range(period, len(candles)):
        atr_value = (atr_value * (period - 1) + trs[i]) / period
        points.append(IndicatorPoint(candles[i].open_time_ms, atr_value))
    return points


# --- Stochastic --------------------------------------------------------------


def stochastic_k(candles: list[Candle], period: int) -> list[IndicatorPoint]:
    """Stochastic %K: position of the close within the period's high/low range."""
    if len(candles) < period:
        return []
    points: list[IndicatorPoint] = []
    for i in range(period - 1, len(candles)):
        window = candles[i - period + 1 : i + 1]
        highest = max(c.high for c in window)
        lowest = min(c.low for c in window)
        denom = highest - lowest
        if denom == 0:
            value = 50.0
        else:
            value = (candles[i].close - lowest) / denom * 100.0
        points.append(IndicatorPoint(candles[i].open_time_ms, value))
    return points


def stochastic_d(candles: list[Candle], period: int) -> list[IndicatorPoint]:
    """Stochastic %D: 3-period SMA of %K."""
    k_points = stochastic_k(candles, period)
    if len(k_points) < 3:
        return []
    values = [p.value for p in k_points]
    points: list[IndicatorPoint] = []
    window_sum = sum(values[:3])
    points.append(IndicatorPoint(k_points[2].time_ms, window_sum / 3))
    for i in range(3, len(values)):
        window_sum += values[i] - values[i - 3]
        points.append(IndicatorPoint(k_points[i].time_ms, window_sum / 3))
    return points


# --- Williams %R -------------------------------------------------------------


def williams_r(candles: list[Candle], period: int) -> list[IndicatorPoint]:
    """Williams %R over ``period`` candles (range -100..0)."""
    if len(candles) < period:
        return []
    points: list[IndicatorPoint] = []
    for i in range(period - 1, len(candles)):
        window = candles[i - period + 1 : i + 1]
        highest = max(c.high for c in window)
        lowest = min(c.low for c in window)
        denom = highest - lowest
        if denom == 0:
            value = -50.0
        else:
            value = (highest - candles[i].close) / denom * -100.0
        points.append(IndicatorPoint(candles[i].open_time_ms, value))
    return points


# --- CCI ---------------------------------------------------------------------


def commodity_channel_index(candles: list[Candle], period: int) -> list[IndicatorPoint]:
    """Commodity Channel Index over ``period`` candles."""
    if len(candles) < period:
        return []
    typical = [(c.high + c.low + c.close) / 3.0 for c in candles]
    points: list[IndicatorPoint] = []
    for i in range(period - 1, len(candles)):
        window = typical[i - period + 1 : i + 1]
        sma = sum(window) / period
        mean_dev = sum(abs(x - sma) for x in window) / period
        tp = typical[i]
        if mean_dev == 0:
            value = 0.0
        else:
            value = (tp - sma) / (0.015 * mean_dev)
        points.append(IndicatorPoint(candles[i].open_time_ms, value))
    return points


# --- OBV ---------------------------------------------------------------------


def on_balance_volume(candles: list[Candle]) -> list[IndicatorPoint]:
    """On-Balance Volume, cumulative across the whole series."""
    if not candles:
        return []
    points: list[IndicatorPoint] = []
    obv = candles[0].volume
    points.append(IndicatorPoint(candles[0].open_time_ms, obv))
    for i in range(1, len(candles)):
        if candles[i].close > candles[i - 1].close:
            obv += candles[i].volume
        elif candles[i].close < candles[i - 1].close:
            obv -= candles[i].volume
        points.append(IndicatorPoint(candles[i].open_time_ms, obv))
    return points


# --- VWAP --------------------------------------------------------------------


def volume_weighted_average_price(candles: list[Candle]) -> list[IndicatorPoint]:
    """Cumulative volume-weighted average price using the typical price."""
    if not candles:
        return []
    points: list[IndicatorPoint] = []
    cum_pv = 0.0
    cum_volume = 0.0
    for c in candles:
        tp = (c.high + c.low + c.close) / 3.0
        cum_pv += tp * c.volume
        cum_volume += c.volume
        if cum_volume == 0:
            value = c.close
        else:
            value = cum_pv / cum_volume
        points.append(IndicatorPoint(c.open_time_ms, value))
    return points


# --- ROC ---------------------------------------------------------------------


# --- Order flow ---------------------------------------------------------------


def cumulative_volume_delta(candles: list[Candle]) -> list[IndicatorPoint]:
    """Cumulative taker-buy minus taker-sell base volume.

    The running total starts at the first candle of the requested range, so it
    is window-relative. Candles without a taker split (older rows or the gRPC
    path) count as taker sell.
    """
    points: list[IndicatorPoint] = []
    delta = 0.0
    for candle in candles:
        sell = max(candle.volume - candle.buy_volume, 0.0)
        delta += max(candle.buy_volume, 0.0) - sell
        points.append(IndicatorPoint(candle.open_time_ms, delta))
    return points


def taker_buy_ratio(candles: list[Candle]) -> list[IndicatorPoint]:
    """Taker-buy share of each candle's volume, in percent (0 when no volume)."""
    points: list[IndicatorPoint] = []
    for candle in candles:
        if candle.volume <= 0:
            value = 0.0
        else:
            share = candle.buy_volume / candle.volume
            value = min(max(share, 0.0), 1.0) * 100.0
        points.append(IndicatorPoint(candle.open_time_ms, value))
    return points


def rate_of_change(candles: list[Candle], period: int) -> list[IndicatorPoint]:
    """Rate of change (percent) of the close over ``period`` candles."""
    if len(candles) <= period:
        return []
    points: list[IndicatorPoint] = []
    for i in range(period, len(candles)):
        prev = candles[i - period].close
        if prev == 0:
            value = 0.0
        else:
            value = (candles[i].close - prev) / prev * 100.0
        points.append(IndicatorPoint(candles[i].open_time_ms, value))
    return points
