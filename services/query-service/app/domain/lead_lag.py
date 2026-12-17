"""Lead-lag detection: which of two series moves first?

Cross-correlation answers it directly. For every lag ``k``, pair leg A's return
at time ``t`` with leg B's return at ``t + k`` and correlate the pairs. A peak
at positive ``k`` means B's move comes ``k`` bars after A's, so A leads;
a peak at negative ``k`` means B leads. The zero-lag correlation is the
baseline: if a lagged pairing does not beat it, the two series are just
contemporaneous.

Only returns on timestamps both legs share are paired, and each lag needs a
minimum overlap before its correlation is reported, so a short window cannot
manufacture a lead from a handful of points. Returns are log returns, and the
math is pure and deterministic.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle

DEFAULT_MAX_LAG = 10
MIN_MAX_LAG = 1
MAX_MAX_LAG = 50

# Aligned returns needed before any correlation is meaningful.
MIN_RETURNS = 20

# Pairs needed for one lag's correlation to be reported.
MIN_OVERLAP = 10

_EPSILON = 1e-12


@dataclass(frozen=True)
class LagCorrelation:
    """Correlation at one lag; positive lag means leg A leads."""

    lag: int
    correlation: float
    pairs: int


@dataclass(frozen=True)
class LeadLagReport:
    """The full lag profile and its strongest entry."""

    # Aligned return observations both legs share.
    returns: int
    # Candle timestamps dropped because the other leg lacked them.
    skipped: int
    max_lag: int
    best_lag: int
    best_corr: float
    zero_lag_corr: float
    direction: str
    profile: tuple[LagCorrelation, ...]


def checked_max_lag(max_lag: int) -> int:
    """Reject a lag search outside its supported range."""
    if not MIN_MAX_LAG <= max_lag <= MAX_MAX_LAG:
        raise ValidationError(f"max_lag must be between {MIN_MAX_LAG} and {MAX_MAX_LAG}")
    return max_lag


def _log_returns(closes: list[float]) -> list[float]:
    returns: list[float] = []
    for index in range(1, len(closes)):
        previous = closes[index - 1]
        current = closes[index]
        if previous > 0 and current > 0:
            returns.append(math.log(current / previous))
        else:
            returns.append(0.0)
    return returns


def _paired(
    returns_a: list[float], returns_b: list[float], lag: int
) -> tuple[list[float], list[float]]:
    """Pair A at t with B at t+lag, keeping only complete pairs."""
    count = len(returns_a)
    if lag >= 0:
        return returns_a[: count - lag], returns_b[lag:]
    return returns_a[-lag:], returns_b[: count + lag]


def _pearson(x: list[float], y: list[float]) -> float:
    count = len(x)
    mean_x = sum(x) / count
    mean_y = sum(y) / count
    sxx = sum((value - mean_x) ** 2 for value in x)
    syy = sum((value - mean_y) ** 2 for value in y)
    if sxx <= _EPSILON or syy <= _EPSILON:
        return 0.0
    sxy = sum((a - mean_x) * (b - mean_y) for a, b in zip(x, y))
    return sxy / math.sqrt(sxx * syy)


def build(
    leg_a: list[Candle],
    leg_b: list[Candle],
    max_lag: int = DEFAULT_MAX_LAG,
) -> LeadLagReport:
    """Correlate aligned returns at every lag in ``-max_lag..max_lag``."""
    checked_max_lag(max_lag)
    closes_a = {candle.open_time_ms: candle.close for candle in leg_a}
    closes_b = {candle.open_time_ms: candle.close for candle in leg_b}
    common = sorted(set(closes_a) & set(closes_b))
    skipped = len(leg_a) + len(leg_b) - 2 * len(common)

    returns_a = _log_returns([closes_a[time] for time in common])
    returns_b = _log_returns([closes_b[time] for time in common])
    if len(returns_a) < MIN_RETURNS:
        raise ValidationError(
            f"at least {MIN_RETURNS} aligned returns are required, "
            f"got {len(returns_a)}"
        )

    profile: list[LagCorrelation] = []
    for lag in range(-max_lag, max_lag + 1):
        x, y = _paired(returns_a, returns_b, lag)
        if len(x) < MIN_OVERLAP:
            continue
        profile.append(
            LagCorrelation(
                lag=lag, correlation=_pearson(x, y), pairs=len(x)
            )
        )

    zero = next((row.correlation for row in profile if row.lag == 0), 0.0)
    # Ties on strength go to the smaller lag: no lead is claimed without one.
    best = max(profile, key=lambda row: (abs(row.correlation), -abs(row.lag)))
    if best.lag > 0:
        direction = "symbol leads"
    elif best.lag < 0:
        direction = "symbol_b leads"
    else:
        direction = "synchronous"
    return LeadLagReport(
        returns=len(returns_a),
        skipped=skipped,
        max_lag=max_lag,
        best_lag=best.lag,
        best_corr=best.correlation,
        zero_lag_corr=zero,
        direction=direction,
        profile=tuple(profile),
    )
