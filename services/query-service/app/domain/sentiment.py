"""Composite market sentiment (a Fear & Greed style index) from stored candles.

The score fuses five normalized signals that are all derivable from the candles
the platform already stores, so it needs no external data source:

* ``momentum``     — median window return across symbols;
* ``trend``        — share of symbols closing above their window mean;
* ``breadth``      — advancers versus decliners over the window;
* ``volatility``   — median annualized bar-return volatility (high vol = fear);
* ``buy_pressure`` — volume-weighted taker-buy share.

Every component is mapped to ``0..100`` where 0 is extreme fear and 100 is
extreme greed, then combined with fixed weights. Components without enough data
are omitted and the remaining weights are renormalized. The math is pure so a
fixed window of candles always yields the same report.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import pairwise

from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.screening import INTERVAL_MS

DEFAULT_LOOKBACK_DAYS = 7
MIN_LOOKBACK_DAYS = 1
MAX_LOOKBACK_DAYS = 30

DEFAULT_HISTORY_BARS = 24
MIN_HISTORY_BARS = 0
MAX_HISTORY_BARS = 120

MAX_SYMBOLS = 50
MIN_BARS = 2

# Fixed component weights; they sum to 1.
W_MOMENTUM = 0.30
W_TREND = 0.20
W_BREADTH = 0.20
W_VOLATILITY = 0.15
W_BUY_PRESSURE = 0.15

# A +/-10% window return saturates the momentum score at 0/100.
MOMENTUM_FULL_SCALE_PCT = 10.0
# Annualized volatility band: <=30% is complacent/greedy, >=120% fearful.
VOL_LOW_ANNUAL_PCT = 30.0
VOL_HIGH_ANNUAL_PCT = 120.0
# Taker-buy share: 0.35 maps to 0 and 0.65 maps to 100 (0.50 is neutral).
BUY_NEUTRAL = 0.50
BUY_FULL_SPREAD = 0.15

LABEL_EXTREME_FEAR = "Extreme fear"
LABEL_FEAR = "Fear"
LABEL_NEUTRAL = "Neutral"
LABEL_GREED = "Greed"
LABEL_EXTREME_GREED = "Extreme greed"
LABEL_INSUFFICIENT = "Insufficient data"


@dataclass(frozen=True)
class ComponentScore:
    key: str
    label: str
    score: float | None
    weight: float
    value: float | None


@dataclass(frozen=True)
class SymbolSentiment:
    symbol: str
    close: float
    return_pct: float | None
    volatility_pct: float | None
    buy_ratio: float | None


@dataclass(frozen=True)
class SentimentPoint:
    ts_ms: int
    score: float
    label: str


@dataclass(frozen=True)
class SentimentReport:
    interval: str
    lookback_days: int
    from_ms: int
    to_ms: int
    available: bool
    score: float | None
    label: str
    components: tuple[ComponentScore, ...]
    history: tuple[SentimentPoint, ...]
    symbols_evaluated: int
    rows: tuple[SymbolSentiment, ...]


def label_for(score: float | None) -> str:
    """Map a 0..100 score to the standard five-band label."""
    if score is None:
        return LABEL_INSUFFICIENT
    if score < 25:
        return LABEL_EXTREME_FEAR
    if score < 45:
        return LABEL_FEAR
    if score <= 55:
        return LABEL_NEUTRAL
    if score <= 75:
        return LABEL_GREED
    return LABEL_EXTREME_GREED


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def _pstdev(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    mean = _mean(values)
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    return math.sqrt(variance)


def _window_return_pct(candles: list[Candle]) -> float | None:
    if len(candles) < 2:
        return None
    first = candles[0].close
    last = candles[-1].close
    if first <= 0:
        return None
    return (last / first - 1.0) * 100.0


def _bar_returns_pct(candles: list[Candle]) -> list[float]:
    returns: list[float] = []
    for previous, current in pairwise(candles):
        if previous.close > 0:
            returns.append((current.close / previous.close - 1.0) * 100.0)
    return returns


def _annualized_volatility_pct(candles: list[Candle], interval_ms: int) -> float | None:
    """Annualized volatility from per-bar close-to-close returns."""
    bar_returns = _bar_returns_pct(candles)
    bar_std = _pstdev(bar_returns)
    if bar_std is None or interval_ms <= 0:
        return None
    bars_per_year = (365 * 24 * 60 * 60 * 1000) / interval_ms
    return bar_std * math.sqrt(bars_per_year)


def _buy_ratio(candles: list[Candle]) -> float | None:
    volume = sum(c.volume for c in candles)
    if volume <= 0:
        return None
    buy_volume = sum(c.buy_volume for c in candles)
    return buy_volume / volume


def _momentum_score(return_pct: float) -> float:
    return _clamp(50.0 + return_pct * (50.0 / MOMENTUM_FULL_SCALE_PCT))


def _volatility_score(annualized_vol_pct: float) -> float:
    span = VOL_HIGH_ANNUAL_PCT - VOL_LOW_ANNUAL_PCT
    return _clamp((VOL_HIGH_ANNUAL_PCT - annualized_vol_pct) / span * 100.0)


def _buy_pressure_score(buy_ratio: float) -> float:
    return _clamp(50.0 + (buy_ratio - BUY_NEUTRAL) * (50.0 / BUY_FULL_SPREAD))


def _trend_score(trend_votes: list[bool]) -> float | None:
    if not trend_votes:
        return None
    return 100.0 * sum(1 for vote in trend_votes if vote) / len(trend_votes)


def _breadth_score(advancers: int, decliners: int) -> float | None:
    decided = advancers + decliners
    if decided == 0:
        return None
    return 100.0 * advancers / decided


def _evaluate(
    series: dict[str, list[Candle]], interval_ms: int
) -> tuple[tuple[ComponentScore, ...], tuple[SymbolSentiment, ...], float | None]:
    """Compute components, per-symbol rows, and the composite for one window."""
    returns: list[float] = []
    volatilities: list[float] = []
    vol_scores: list[float] = []
    trend_votes: list[bool] = []
    advancers = 0
    decliners = 0
    buy_volume_total = 0.0
    volume_total = 0.0
    rows: list[SymbolSentiment] = []

    for symbol in sorted(series):
        candles = series[symbol]
        if not candles:
            continue
        ret = _window_return_pct(candles)
        vol = _annualized_volatility_pct(candles, interval_ms)
        buy = _buy_ratio(candles)

        if ret is not None:
            returns.append(ret)
            if ret > 0:
                advancers += 1
            elif ret < 0:
                decliners += 1
        if vol is not None:
            volatilities.append(vol)
            vol_scores.append(_volatility_score(vol))

        closes = [c.close for c in candles]
        if len(closes) >= 2:
            trend_votes.append(candles[-1].close >= _mean(closes))

        symbol_volume = sum(c.volume for c in candles)
        if symbol_volume > 0:
            volume_total += symbol_volume
            buy_volume_total += sum(c.buy_volume for c in candles)

        rows.append(
            SymbolSentiment(
                symbol=symbol,
                close=candles[-1].close,
                return_pct=round(ret, 4) if ret is not None else None,
                volatility_pct=round(vol, 2) if vol is not None else None,
                buy_ratio=round(buy, 4) if buy is not None else None,
            )
        )

    median_return = _median(returns)
    median_vol = _median(volatilities)
    global_buy_ratio = (
        buy_volume_total / volume_total if volume_total > 0 else None
    )

    momentum = (
        ComponentScore(
            "momentum",
            "Momentum",
            round(_momentum_score(median_return), 1) if median_return is not None else None,
            W_MOMENTUM,
            round(median_return, 4) if median_return is not None else None,
        )
    )
    trend_score = _trend_score(trend_votes)
    trend = ComponentScore(
        "trend",
        "Trend",
        round(trend_score, 1) if trend_score is not None else None,
        W_TREND,
        round(sum(1 for v in trend_votes if v) / len(trend_votes), 4) if trend_votes else None,
    )
    breadth_score = _breadth_score(advancers, decliners)
    breadth = ComponentScore(
        "breadth",
        "Breadth",
        round(breadth_score, 1) if breadth_score is not None else None,
        W_BREADTH,
        round(advancers / (advancers + decliners), 4) if (advancers + decliners) else None,
    )
    volatility = ComponentScore(
        "volatility",
        "Volatility",
        round(_mean(vol_scores), 1) if vol_scores else None,
        W_VOLATILITY,
        round(median_vol, 2) if median_vol is not None else None,
    )
    buy_pressure = ComponentScore(
        "buy_pressure",
        "Taker buy pressure",
        round(_buy_pressure_score(global_buy_ratio), 1)
        if global_buy_ratio is not None
        else None,
        W_BUY_PRESSURE,
        round(global_buy_ratio, 4) if global_buy_ratio is not None else None,
    )
    components = (momentum, trend, breadth, volatility, buy_pressure)

    weighted = [
        (component.score, component.weight)
        for component in components
        if component.score is not None
    ]
    total_weight = sum(weight for _, weight in weighted)
    composite = (
        sum(score * weight for score, weight in weighted) / total_weight
        if total_weight > 0
        else None
    )

    # Strongest first; symbols without a return sort last.
    rows.sort(key=lambda row: (row.return_pct is None, -(row.return_pct or 0.0), row.symbol))
    return components, tuple(rows), (round(composite, 1) if composite is not None else None)


def _history(
    series: dict[str, list[Candle]], interval_ms: int, history_bars: int
) -> tuple[SentimentPoint, ...]:
    if history_bars <= 0:
        return ()
    timestamps = sorted({c.open_time_ms for candles in series.values() for c in candles})
    if not timestamps:
        return ()
    targets = timestamps[-history_bars:]
    points: list[SentimentPoint] = []
    for ts_ms in targets:
        truncated: dict[str, list[Candle]] = {}
        for symbol, candles in series.items():
            window = [c for c in candles if c.open_time_ms <= ts_ms]
            if len(window) >= MIN_BARS:
                truncated[symbol] = window
        if not truncated:
            continue
        _, _, score = _evaluate(truncated, interval_ms)
        if score is None:
            continue
        points.append(SentimentPoint(ts_ms=ts_ms, score=score, label=label_for(score)))
    return tuple(points)


def build_report(
    series: dict[str, list[Candle]],
    *,
    interval: str,
    lookback_days: int,
    from_ms: int,
    to_ms: int,
    history_bars: int = DEFAULT_HISTORY_BARS,
) -> SentimentReport:
    """Build the full sentiment report for a tenant's bounded candle window."""
    if interval not in INTERVAL_MS:
        raise ValidationError(f"unsupported interval: {interval}")
    if not isinstance(lookback_days, int) or isinstance(lookback_days, bool):
        raise ValidationError("lookback_days must be an integer")
    if lookback_days < MIN_LOOKBACK_DAYS or lookback_days > MAX_LOOKBACK_DAYS:
        raise ValidationError(
            f"lookback_days must be between {MIN_LOOKBACK_DAYS} and {MAX_LOOKBACK_DAYS}"
        )
    if not isinstance(history_bars, int) or isinstance(history_bars, bool):
        raise ValidationError("history_bars must be an integer")
    if history_bars < MIN_HISTORY_BARS or history_bars > MAX_HISTORY_BARS:
        raise ValidationError(
            f"history_bars must be between {MIN_HISTORY_BARS} and {MAX_HISTORY_BARS}"
        )

    usable = {symbol: candles for symbol, candles in series.items() if candles}
    if len(usable) > MAX_SYMBOLS:
        raise ValidationError(f"at most {MAX_SYMBOLS} symbols are supported")

    if not usable:
        return SentimentReport(
            interval=interval,
            lookback_days=lookback_days,
            from_ms=from_ms,
            to_ms=to_ms,
            available=False,
            score=None,
            label=LABEL_INSUFFICIENT,
            components=(),
            history=(),
            symbols_evaluated=0,
            rows=(),
        )

    interval_ms = INTERVAL_MS[interval]
    components, rows, score = _evaluate(usable, interval_ms)
    history = _history(usable, interval_ms, history_bars)
    return SentimentReport(
        interval=interval,
        lookback_days=lookback_days,
        from_ms=from_ms,
        to_ms=to_ms,
        available=score is not None,
        score=score,
        label=label_for(score),
        components=components,
        history=history,
        symbols_evaluated=len(usable),
        rows=rows,
    )
