"""Markov regime transitions: how sticky are up, flat, and down?

Each bar is classified by its return against a threshold scaled from the
window's own volatility, and the sequence of states is treated as a Markov
chain: ``P[i][j]`` is the share of transitions out of state ``i`` that landed in
``j``. The diagonal is persistence - how likely a regime is to survive one more
bar - so ``1 / (1 - p)`` is its expected duration. The stationary distribution
says how much time the chain spends in each regime in the long run, independent
of where it starts.

A state that never occurs has an undefined row. It is reported with zero
observations and zero stationary weight rather than a fabricated distribution.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle

STATES = ("down", "flat", "up")

# Returns needed before the chain means anything.
MIN_RETURNS = 30

# A bar is up/down when it clears half the window's return standard deviation;
# inside that band it is flat. Half a sigma keeps roughly a third of normal
# bars flat on each side instead of calling every wiggle a regime.
THRESHOLD_SIGMAS = 0.5


@dataclass(frozen=True)
class RegimeState:
    state: str
    # Bars classified into this state.
    observations: int
    # Transitions that left this state (including stays).
    transitions: int
    persistence: float
    # Bars until the regime is expected to end; null when it never did.
    expected_duration: float | None
    stationary: float
    next_down: float
    next_flat: float
    next_up: float


@dataclass(frozen=True)
class MarkovReport:
    bars: int
    returns: int
    threshold_bps: float
    switching_rate: float
    current_state: str
    next_state: str
    next_state_probability: float
    counts: tuple[tuple[int, int, int], ...]
    states: tuple[RegimeState, ...]


def _classify(value: float, threshold: float) -> str:
    if value > threshold:
        return "up"
    if value < -threshold:
        return "down"
    return "flat"


def _stationary(matrix: list[list[float]], observed: list[bool]) -> list[float]:
    """Long-run shares by power iteration, restricted to observed states."""
    pi = [1.0 / len(STATES)] * len(STATES)
    for _ in range(1000):
        nxt = [
            sum(pi[i] * matrix[i][j] for i in range(len(STATES)))
            for j in range(len(STATES))
        ]
        total = sum(nxt)
        if total <= 0:
            break
        nxt = [value / total for value in nxt]
        if max(abs(a - b) for a, b in zip(nxt, pi)) < 1e-12:
            pi = nxt
            break
        pi = nxt
    pi = [value if observed[index] else 0.0 for index, value in enumerate(pi)]
    total = sum(pi)
    return [value / total for value in pi] if total > 0 else pi


def build(candles: list[Candle]) -> MarkovReport:
    """Classify bars into regimes and estimate the transition chain."""
    returns: list[float] = []
    previous: Candle | None = None
    for candle in candles:
        if previous is not None and previous.close > 0 and candle.close > 0:
            returns.append(10_000 * math.log(candle.close / previous.close))
        previous = candle

    if len(returns) < MIN_RETURNS:
        raise ValidationError(
            f"at least {MIN_RETURNS} returns are required, got {len(returns)}"
        )

    mean = sum(returns) / len(returns)
    sigma = (sum((value - mean) ** 2 for value in returns) / len(returns)) ** 0.5
    threshold = THRESHOLD_SIGMAS * sigma
    states = [_classify(value, threshold) for value in returns]

    counts = [[0] * len(STATES) for _ in STATES]
    for source, target in itertools.pairwise(states):
        counts[STATES.index(source)][STATES.index(target)] += 1
    observed = [any(state == name for state in states) for name in STATES]

    matrix: list[list[float]] = []
    for index, row in enumerate(counts):
        total = sum(row)
        if total == 0:
            matrix.append(
                [1.0 if index == other else 0.0 for other in range(len(STATES))]
            )
        else:
            matrix.append([value / total for value in row])

    stationary = _stationary(matrix, observed)
    transitions = sum(sum(row) for row in counts)
    diagonal = sum(counts[index][index] for index in range(len(STATES)))
    switching_rate = 1.0 - diagonal / transitions if transitions > 0 else 0.0

    rows: list[RegimeState] = []
    for index, name in enumerate(STATES):
        stay = matrix[index][index]
        total = sum(counts[index])
        rows.append(
            RegimeState(
                state=name,
                observations=sum(1 for state in states if state == name),
                transitions=total,
                persistence=stay,
                expected_duration=1.0 / (1.0 - stay)
                if total > 0 and stay < 1.0
                else None,
                stationary=stationary[index],
                next_down=matrix[index][0],
                next_flat=matrix[index][1],
                next_up=matrix[index][2],
            )
        )

    current = states[-1]
    current_row = rows[STATES.index(current)]
    next_probability = {
        "down": current_row.next_down,
        "flat": current_row.next_flat,
        "up": current_row.next_up,
    }
    next_state = max(STATES, key=lambda name: (next_probability[name], name))

    return MarkovReport(
        bars=len(candles),
        returns=len(returns),
        threshold_bps=threshold,
        switching_rate=switching_rate,
        current_state=current,
        next_state=next_state,
        next_state_probability=next_probability[next_state],
        counts=tuple((row[0], row[1], row[2]) for row in counts),
        states=tuple(rows),
    )
