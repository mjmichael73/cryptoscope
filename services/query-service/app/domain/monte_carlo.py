"""Forward price cone by bootstrap resampling.

The historical close-to-close log returns are the empirical distribution, and
each simulated path draws from it with replacement, so the projection keeps the
observed fat tails and drift instead of assuming a normal distribution. Bands
are percentiles across paths at each step, and terminal probabilities count
paths that end above the start or beyond a threshold. A seeded generator makes
a request reproducible: the same seed always produces the same cone.

A history too short to resample from returns an empty projection rather than a
confident guess; the caller renders that as "not enough history".
"""

from __future__ import annotations

import itertools
import math
import random
import statistics
from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle

DEFAULT_PATHS = 500
MIN_PATHS = 50
MAX_PATHS = 2000

DEFAULT_HORIZON = 50
MIN_HORIZON = 1
MAX_HORIZON = 200

DEFAULT_SEED = 7

# Fewer returns than this cannot support a meaningful resample.
MIN_RETURNS = 10

# Terminal thresholds, as a percentage of the starting price.
GAIN_THRESHOLD_PCT = 5.0
LOSS_THRESHOLD_PCT = 5.0


@dataclass(frozen=True)
class StepBand:
    """Percentiles across paths at one forward step."""

    step: int
    p5: float
    p25: float
    p50: float
    p75: float
    p95: float


@dataclass(frozen=True)
class TerminalStats:
    """The distribution of the final step plus the probabilities asked of it."""

    p5: float
    p25: float
    p50: float
    p75: float
    p95: float
    prob_gain_pct: float
    prob_gain_5_pct: float
    prob_loss_5_pct: float
    median_max_drawdown_pct: float


@dataclass(frozen=True)
class Projection:
    """The cone and the evidence behind it."""

    start_price: float
    returns_sampled: int
    horizon: int
    paths: int
    seed: int
    steps: tuple[StepBand, ...]
    terminal: TerminalStats | None


def checked_paths(paths: int) -> int:
    if paths < MIN_PATHS or paths > MAX_PATHS:
        raise ValidationError(f"paths must be between {MIN_PATHS} and {MAX_PATHS}")
    return paths


def checked_horizon(horizon: int) -> int:
    if horizon < MIN_HORIZON or horizon > MAX_HORIZON:
        raise ValidationError(
            f"horizon must be between {MIN_HORIZON} and {MAX_HORIZON}"
        )
    return horizon


def _log_returns(candles: list[Candle]) -> list[float]:
    returns: list[float] = []
    for previous, candle in itertools.pairwise(candles):
        if previous.close > 0 and candle.close > 0:
            returns.append(math.log(candle.close / previous.close))
    return returns


def build(
    candles: list[Candle],
    horizon: int = DEFAULT_HORIZON,
    paths: int = DEFAULT_PATHS,
    seed: int = DEFAULT_SEED,
) -> Projection:
    """Bootstrap ``paths`` forward paths of ``horizon`` steps from history."""
    start = candles[-1].close if candles else 0.0
    returns = _log_returns(candles)
    if start <= 0 or len(returns) < MIN_RETURNS:
        return Projection(
            start_price=start,
            returns_sampled=len(returns),
            horizon=horizon,
            paths=paths,
            seed=seed,
            steps=(),
            terminal=None,
        )

    rng = random.Random(seed)
    by_step: list[list[float]] = [[] for _ in range(horizon)]
    drawdowns: list[float] = []
    for _ in range(paths):
        price = start
        peak = start
        worst = 0.0
        for step in range(horizon):
            price *= math.exp(returns[rng.randrange(len(returns))])
            by_step[step].append(price)
            peak = max(peak, price)
            if peak > 0:
                worst = max(worst, (peak - price) / peak * 100.0)
        drawdowns.append(worst)

    steps = tuple(
        StepBand(
            step=index + 1,
            p5=_percentile(values, 5),
            p25=_percentile(values, 25),
            p50=_percentile(values, 50),
            p75=_percentile(values, 75),
            p95=_percentile(values, 95),
        )
        for index, values in enumerate(by_step)
    )
    terminal_prices = by_step[-1]
    gain = start * (1 + GAIN_THRESHOLD_PCT / 100.0)
    loss = start * (1 - LOSS_THRESHOLD_PCT / 100.0)
    terminal = TerminalStats(
        p5=_percentile(terminal_prices, 5),
        p25=_percentile(terminal_prices, 25),
        p50=_percentile(terminal_prices, 50),
        p75=_percentile(terminal_prices, 75),
        p95=_percentile(terminal_prices, 95),
        prob_gain_pct=sum(1 for price in terminal_prices if price > start)
        / len(terminal_prices)
        * 100.0,
        prob_gain_5_pct=sum(1 for price in terminal_prices if price >= gain)
        / len(terminal_prices)
        * 100.0,
        prob_loss_5_pct=sum(1 for price in terminal_prices if price <= loss)
        / len(terminal_prices)
        * 100.0,
        median_max_drawdown_pct=statistics.median(drawdowns),
    )
    return Projection(
        start_price=start,
        returns_sampled=len(returns),
        horizon=horizon,
        paths=paths,
        seed=seed,
        steps=steps,
        terminal=terminal,
    )


def _percentile(values: list[float], q: float) -> float:
    """Linear-interpolated percentile of an unsorted sample."""
    ordered = sorted(values)
    if not ordered:
        return 0.0
    position = (len(ordered) - 1) * q / 100.0
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight
