"""Risk and drawdown statistics for one candle window.

Every figure derives from close-to-close simple returns, so a fixed window
always produces the same report. Volatility and the Sharpe/Sortino ratios are
annualized with the bar count of the requested interval (24/7 markets), and
drawdowns are measured on the raw close series as the fall from a running peak
to the following trough. Historical VaR and expected shortfall are the loss
represented by the worst 5% of bars; a negative value means that tail still
gained.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle

# Bars per year per supported interval, assuming continuous 24/7 trading.
BARS_PER_YEAR = {"1m": 525_600, "5m": 105_120, "1h": 8_760, "1d": 365}

# How many drawdown episodes the report keeps, largest first.
MAX_DRAWDOWNS = 3

VAR_PERCENTILE = 5.0


@dataclass(frozen=True)
class DrawdownEpisode:
    """One fall from a peak to a trough and, if it recovered, back."""

    peak_ms: int
    trough_ms: int
    drawdown_pct: float
    # Open time of the bar that regained the peak; None while still below it.
    recovery_ms: int | None


@dataclass(frozen=True)
class RiskReport:
    """One window's return, dispersion, tail, and drawdown summary."""

    bars: int
    first_close: float | None
    last_close: float | None
    total_return_pct: float | None
    annualized_volatility_pct: float | None
    sharpe: float | None
    sortino: float | None
    max_drawdown_pct: float
    current_drawdown_pct: float
    var_95_pct: float | None
    expected_shortfall_95_pct: float | None
    win_rate_pct: float | None
    best_bar_pct: float | None
    worst_bar_pct: float | None
    drawdowns: tuple[DrawdownEpisode, ...]


def bars_per_year(interval: str) -> int:
    if interval not in BARS_PER_YEAR:
        raise ValidationError(f"unsupported interval: {interval}")
    return BARS_PER_YEAR[interval]


def build(candles: list[Candle], interval: str) -> RiskReport:
    """Summarize one window of candles.

    A window with fewer than two usable closes has no returns, so every
    return-derived metric is None while the drawdown figures stay zero.
    """
    periods = bars_per_year(interval)
    if not candles:
        return _empty(bars=0)

    closes = [candle.close for candle in candles]
    first = closes[0]
    last = closes[-1]
    returns = [
        (closes[index] - closes[index - 1]) / closes[index - 1]
        for index in range(1, len(closes))
        if closes[index - 1] > 0
    ]

    episodes, max_drawdown, current_drawdown = _drawdowns(candles)
    total_return = (last - first) / first * 100.0 if first > 0 else None

    if not returns:
        return RiskReport(
            bars=len(candles),
            first_close=first,
            last_close=last,
            total_return_pct=total_return,
            annualized_volatility_pct=None,
            sharpe=None,
            sortino=None,
            max_drawdown_pct=max_drawdown,
            current_drawdown_pct=current_drawdown,
            var_95_pct=None,
            expected_shortfall_95_pct=None,
            win_rate_pct=None,
            best_bar_pct=None,
            worst_bar_pct=None,
            drawdowns=episodes,
        )

    mean = _mean(returns)
    deviation = _std(returns)
    ordered = sorted(returns)
    quantile = _percentile(ordered, VAR_PERCENTILE)
    tail = [value for value in ordered if value <= quantile]

    return RiskReport(
        bars=len(candles),
        first_close=first,
        last_close=last,
        total_return_pct=total_return,
        annualized_volatility_pct=(
            deviation * math.sqrt(periods) * 100.0 if deviation is not None else None
        ),
        sharpe=(
            mean / deviation * math.sqrt(periods)
            if deviation is not None and deviation > 0
            else None
        ),
        sortino=_sortino(returns, mean, periods),
        max_drawdown_pct=max_drawdown,
        current_drawdown_pct=current_drawdown,
        var_95_pct=-quantile * 100.0,
        expected_shortfall_95_pct=-_mean(tail) * 100.0,
        win_rate_pct=sum(1 for value in returns if value > 0) / len(returns) * 100.0,
        best_bar_pct=max(returns) * 100.0,
        worst_bar_pct=min(returns) * 100.0,
        drawdowns=episodes,
    )


def _empty(bars: int) -> RiskReport:
    return RiskReport(
        bars=bars,
        first_close=None,
        last_close=None,
        total_return_pct=None,
        annualized_volatility_pct=None,
        sharpe=None,
        sortino=None,
        max_drawdown_pct=0.0,
        current_drawdown_pct=0.0,
        var_95_pct=None,
        expected_shortfall_95_pct=None,
        win_rate_pct=None,
        best_bar_pct=None,
        worst_bar_pct=None,
        drawdowns=(),
    )


def _sortino(returns: list[float], mean: float, periods: int) -> float | None:
    """Mean return over the deviation of the losing bars below zero."""
    if len(returns) < 2:
        return None
    downside = [min(value, 0.0) for value in returns]
    deviation = math.sqrt(sum(value * value for value in downside) / len(downside))
    if deviation == 0:
        return None
    return mean / deviation * math.sqrt(periods)


def _drawdowns(
    candles: list[Candle],
) -> tuple[tuple[DrawdownEpisode, ...], float, float]:
    """Largest drawdown episodes, the maximum, and the current depth.

    A new high closes the open episode (the recovery bar is the bar that
    regained the peak); the last episode stays open when the window ends below
    its peak. Only the largest ``MAX_DRAWDOWNS`` are returned, largest first.
    """
    peak = candles[0].close
    peak_ms = candles[0].open_time_ms
    trough = peak
    trough_ms = peak_ms
    episodes: list[DrawdownEpisode] = []

    for candle in candles[1:]:
        price = candle.close
        if price >= peak:
            if trough < peak:
                episodes.append(
                    DrawdownEpisode(
                        peak_ms=peak_ms,
                        trough_ms=trough_ms,
                        drawdown_pct=_depth(peak, trough),
                        recovery_ms=candle.open_time_ms,
                    )
                )
            peak = price
            peak_ms = candle.open_time_ms
            trough = price
            trough_ms = peak_ms
        elif price < trough:
            trough = price
            trough_ms = candle.open_time_ms

    if trough < peak:
        episodes.append(
            DrawdownEpisode(
                peak_ms=peak_ms,
                trough_ms=trough_ms,
                drawdown_pct=_depth(peak, trough),
                recovery_ms=None,
            )
        )

    current = (peak - candles[-1].close) / peak * 100.0 if peak > 0 else 0.0
    ranked = tuple(
        sorted(episodes, key=lambda episode: -episode.drawdown_pct)[:MAX_DRAWDOWNS]
    )
    maximum = ranked[0].drawdown_pct if ranked else 0.0
    return ranked, maximum, current


def _depth(peak: float, trough: float) -> float:
    """Drawdown percentage; a non-positive peak has no meaningful depth."""
    return (peak - trough) / peak * 100.0 if peak > 0 else 0.0


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def _std(values: list[float]) -> float | None:
    """Sample standard deviation; None below two observations."""
    if len(values) < 2:
        return None
    mean = _mean(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return math.sqrt(variance)


def _percentile(ordered: list[float], p: float) -> float:
    """Linear-interpolated percentile of an ascending series."""
    if len(ordered) == 1:
        return ordered[0]
    index = p / 100.0 * (len(ordered) - 1)
    lower = math.floor(index)
    upper = math.ceil(index)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower)
