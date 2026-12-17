"""GARCH(1,1): volatility that clusters and mean-reverts.

A trailing standard deviation treats every bar as equally informative. Real
volatility clusters: a violent bar makes the next bar more likely to be
violent. GARCH(1,1) models that directly::

    sigma2[t] = omega + alpha * r[t-1]^2 + beta * sigma2[t-1]

``alpha`` is how much one shock raises the next variance, ``beta`` how long
the memory lasts, and ``alpha + beta`` the persistence: how many bars a shock
takes to decay. Below one, the forecast converges geometrically to the
long-run level ``omega / (1 - alpha - beta)``.

The fit is variance targeting: for each (alpha, beta) on a fixed grid the
unconditional variance is pinned to the sample variance (``omega =
var * (1 - alpha - beta)``), then the pair is refined by coordinate descent
around the best likelihood. It is deterministic and needs no optimizer
dependency; the trade-off is that the long-run level is the sample variance
rather than an independent estimate.

Returns are log returns in percent, and volatilities are annualized with the
interval's bar count (24/7 markets), like the risk report.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.risk import bars_per_year

DEFAULT_HORIZON = 10
MIN_HORIZON = 1
MAX_HORIZON = 60

# A fit needs enough returns for the likelihood to mean anything.
MIN_RETURNS = 30

# The floor keeps a zero-variance window (a perfectly flat price) finite
# instead of producing log(0).
_FLOOR = 1e-12

_ALPHA_GRID = (0.01, 0.03, 0.05, 0.08, 0.1, 0.15, 0.2, 0.3, 0.4)
_BETA_GRID = (0.2, 0.4, 0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.94)

# Persistence is kept below this so the unconditional variance exists.
_MAX_PERSISTENCE = 0.999
_MIN_PERSISTENCE_GAP = 1e-3


@dataclass(frozen=True)
class GarchReport:
    """The fitted model and its forecast path, all vols annualized in percent."""

    bars: int
    returns: int
    horizon: int
    omega: float
    alpha: float
    beta: float
    persistence: float
    log_likelihood: float
    # Annualized volatility implied by the long-run variance.
    long_run_vol: float
    # Annualized in-sample conditional volatility at the last return.
    latest_vol: float
    # Annualized sample volatility over the window.
    realized_vol: float
    # Annualized volatility one bar ahead, then two, ... up to ``horizon``.
    forecast: tuple[float, ...]
    terminal_vol: float


def checked_horizon(horizon: int) -> int:
    """Reject a forecast length outside its supported range."""
    if not MIN_HORIZON <= horizon <= MAX_HORIZON:
        raise ValidationError(
            f"horizon must be between {MIN_HORIZON} and {MAX_HORIZON}"
        )
    return horizon


def _log_returns(candles: list[Candle]) -> list[float]:
    returns: list[float] = []
    for index in range(1, len(candles)):
        previous = candles[index - 1].close
        current = candles[index].close
        if previous > 0 and current > 0:
            returns.append(math.log(current / previous) * 100.0)
    return returns


def _variance_path(
    returns: list[float], omega: float, alpha: float, beta: float
) -> list[float]:
    """One-step-ahead variance for each return, seeded at the sample variance."""
    sample = max(sum(value * value for value in returns) / len(returns), _FLOOR)
    variance = sample
    path: list[float] = []
    for value in returns:
        path.append(variance)
        variance = omega + alpha * value * value + beta * variance
    return path


def _negative_log_likelihood(
    returns: list[float], omega: float, alpha: float, beta: float
) -> float:
    path = _variance_path(returns, omega, alpha, beta)
    total = len(returns) * math.log(2 * math.pi)
    for value, variance in zip(returns, path):
        variance = max(variance, _FLOOR)
        total += math.log(variance) + value * value / variance
    return 0.5 * total


def _fit(returns: list[float]) -> tuple[float, float, float, float]:
    """Return (omega, alpha, beta, log_likelihood) by profiling (alpha, beta)."""
    sample = max(sum(value * value for value in returns) / len(returns), _FLOOR)

    def score(alpha: float, beta: float) -> float:
        omega = sample * (1.0 - alpha - beta)
        return _negative_log_likelihood(returns, omega, alpha, beta)

    best_alpha, best_beta = _ALPHA_GRID[0], _BETA_GRID[0]
    best = math.inf
    for alpha in _ALPHA_GRID:
        for beta in _BETA_GRID:
            if alpha + beta > _MAX_PERSISTENCE or 1.0 - alpha - beta < _MIN_PERSISTENCE_GAP:
                continue
            value = score(alpha, beta)
            if value < best:
                best, best_alpha, best_beta = value, alpha, beta

    step = 0.02
    for _ in range(12):
        improved = False
        for delta_alpha, delta_beta in (
            (step, 0.0),
            (-step, 0.0),
            (0.0, step),
            (0.0, -step),
        ):
            alpha = min(max(best_alpha + delta_alpha, 0.001), 0.6)
            beta = min(max(best_beta + delta_beta, 0.0), 0.98)
            if alpha + beta > _MAX_PERSISTENCE or 1.0 - alpha - beta < _MIN_PERSISTENCE_GAP:
                continue
            value = score(alpha, beta)
            if value < best:
                best, best_alpha, best_beta = value, alpha, beta
                improved = True
        if not improved:
            step /= 2.0
    omega = sample * (1.0 - best_alpha - best_beta)
    return omega, best_alpha, best_beta, -best


def build(
    candles: list[Candle],
    interval: str,
    horizon: int = DEFAULT_HORIZON,
) -> GarchReport:
    """Fit GARCH(1,1) to the window and forecast ``horizon`` bars ahead."""
    checked_horizon(horizon)
    periods = bars_per_year(interval)
    returns = _log_returns(candles)
    if len(returns) < MIN_RETURNS:
        raise ValidationError(
            f"at least {MIN_RETURNS} returns are required, got {len(returns)}"
        )

    omega, alpha, beta, likelihood = _fit(returns)
    persistence = alpha + beta
    path = _variance_path(returns, omega, alpha, beta)

    # Forecast from the last fitted variance: sigma2[T+h] = omega +
    # persistence * sigma2[T+h-1], so the path decays toward the long run.
    variance = path[-1]
    forecast: list[float] = []
    for _ in range(horizon):
        variance = omega + persistence * variance
        forecast.append(math.sqrt(max(variance, 0.0)) * math.sqrt(periods))

    sample_vol = math.sqrt(
        sum(value * value for value in returns) / len(returns)
    ) * math.sqrt(periods)
    long_run = omega / (1.0 - persistence) if persistence < 1.0 else path[-1]
    return GarchReport(
        bars=len(candles),
        returns=len(returns),
        horizon=horizon,
        omega=omega,
        alpha=alpha,
        beta=beta,
        persistence=persistence,
        log_likelihood=likelihood,
        long_run_vol=math.sqrt(max(long_run, 0.0)) * math.sqrt(periods),
        latest_vol=math.sqrt(max(path[-1], 0.0)) * math.sqrt(periods),
        realized_vol=sample_vol,
        forecast=tuple(forecast),
        terminal_vol=forecast[-1],
    )
