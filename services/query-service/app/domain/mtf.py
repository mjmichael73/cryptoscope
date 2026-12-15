"""Multi-timeframe trend and momentum alignment.

Each interval is scored from its own candles: the fast/slow EMA spread measured
in ATR units says how stretched the trend is, the slow EMA slope says whether
it is still moving, and RSI says where momentum sits. Intervals are weighted by
their duration, so a daily agreement outweighs a one-minute wiggle, and the
weighted mean is the consensus.

A series with too little history is omitted instead of scored as neutral: "no
opinion" is not the same as "flat", and counting it as flat would dilute a real
consensus.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain import indicators
from app.domain.models import Candle

INTERVAL_ORDER = ("1m", "5m", "1h", "1d")
# Longer timeframes carry more information about the prevailing trend, so they
# weigh more in the consensus without silencing the shorter ones.
INTERVAL_WEIGHTS = {"1m": 1, "5m": 2, "1h": 3, "1d": 4}

MIN_BARS = 30
MAX_BARS = 500
FAST_PERIOD = 9
SLOW_PERIOD = 21
RSI_PERIOD = 14
ATR_PERIOD = 14
SLOPE_BARS = 5

# A score inside this band has no direction; it is noise around neutral.
LABEL_THRESHOLD = 0.2
TREND_THRESHOLD = 0.15
RSI_BULLISH = 55.0
RSI_BEARISH = 45.0


@dataclass(frozen=True)
class IntervalScore:
    """One timeframe's reading at the newest bar."""

    interval: str
    bars: int
    close: float
    ema_fast: float
    ema_slow: float
    rsi: float
    atr_pct: float
    trend: str
    momentum: str
    score: float


@dataclass(frozen=True)
class Alignment:
    """Per-interval scores and their weighted consensus."""

    intervals: tuple[IntervalScore, ...]
    score: float
    label: str
    aligned: int
    total: int


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _score_interval(interval: str, candles: list[Candle]) -> IntervalScore | None:
    if len(candles) < MIN_BARS:
        return None
    ema_fast = indicators.compute("ema", candles, FAST_PERIOD)
    ema_slow = indicators.compute("ema", candles, SLOW_PERIOD)
    rsi = indicators.compute("rsi", candles, RSI_PERIOD)
    atr = indicators.compute("atr", candles, ATR_PERIOD)
    if not ema_fast or not ema_slow or not rsi or not atr:
        return None

    close = candles[-1].close
    fast = ema_fast[-1].value
    slow = ema_slow[-1].value
    rsi_value = rsi[-1].value
    atr_value = atr[-1].value
    atr_pct = atr_value / close * 100.0 if close > 0 else 0.0

    if atr_value > 0:
        spread_score = _clamp((fast - slow) / atr_value, -1.0, 1.0)
        slope_score = (
            _clamp((slow - ema_slow[-1 - SLOPE_BARS].value) / atr_value, -1.0, 1.0)
            if len(ema_slow) > SLOPE_BARS
            else 0.0
        )
    else:
        # A flat, range-less series has no scale to normalize against; the
        # honest reading is no trend rather than a division by zero.
        spread_score = 0.0
        slope_score = 0.0

    trend_score = spread_score * 0.6 + slope_score * 0.4
    trend = (
        "up"
        if trend_score > TREND_THRESHOLD
        else "down"
        if trend_score < -TREND_THRESHOLD
        else "flat"
    )

    momentum_score = _clamp((rsi_value - 50.0) / 25.0, -1.0, 1.0)
    momentum = (
        "bullish"
        if rsi_value >= RSI_BULLISH
        else "bearish"
        if rsi_value <= RSI_BEARISH
        else "neutral"
    )

    return IntervalScore(
        interval=interval,
        bars=len(candles),
        close=close,
        ema_fast=round(fast, 6),
        ema_slow=round(slow, 6),
        rsi=round(rsi_value, 2),
        atr_pct=round(atr_pct, 4),
        trend=trend,
        momentum=momentum,
        score=round(_clamp(trend_score * 0.6 + momentum_score * 0.4, -1.0, 1.0), 4),
    )


def build(series: dict[str, list[Candle]]) -> Alignment:
    """Score every supplied interval and weight them into one consensus."""
    rows = tuple(
        row
        for interval in INTERVAL_ORDER
        if (row := _score_interval(interval, series.get(interval, []))) is not None
    )
    total_weight = sum(INTERVAL_WEIGHTS[row.interval] for row in rows)
    score = (
        sum(row.score * INTERVAL_WEIGHTS[row.interval] for row in rows) / total_weight
        if total_weight
        else 0.0
    )
    score = round(score, 4)
    label = (
        "bullish"
        if score >= LABEL_THRESHOLD
        else "bearish"
        if score <= -LABEL_THRESHOLD
        else "mixed"
    )
    direction = 1 if label == "bullish" else -1 if label == "bearish" else 0
    aligned = (
        sum(1 for row in rows if row.score * direction > 0.05) if direction else 0
    )
    return Alignment(rows, score, label, aligned, len(rows))
