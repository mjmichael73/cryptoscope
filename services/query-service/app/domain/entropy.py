"""Permutation entropy: how predictable is the window's ordering?

Each overlapping run of ``order`` closes is reduced to its rank pattern - the
ordinal shape of the move (rising, peak, trough, ...), not its size. A window
that keeps repeating one shape is highly predictable; one that spreads evenly
over every possible shape is close to indistinguishable from noise. Because
only the ordering matters, the gauge is invariant to scale and monotone
transforms, which is what makes it a non-linear companion to autocorrelation.

Shannon entropy over the patterns is normalized by its maximum (a uniform
distribution over ``order!`` patterns), so ``normalized`` is in [0, 1] and
``predictability`` is its complement. Ties are broken by index order (the
earlier bar ranks lower) and counted, because a flat window then reads as one
repeated pattern: maximally "predictable" only because nothing moves.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.domain.errors import ValidationError
from app.domain.models import Candle

# Ordinal embedding dimension. Three points give six patterns, enough to see a
# shape without needing long runs of history.
ORDER = 3

# Overlapping windows needed before the distribution means anything.
MIN_WINDOWS = 30


@dataclass(frozen=True)
class PatternShare:
    """One ordinal pattern and how often it occurred."""

    pattern: str
    count: int
    share: float


@dataclass(frozen=True)
class EntropyReport:
    bars: int
    order: int
    windows: int
    skipped: int
    # Windows containing at least one repeated value.
    ties: int
    entropy: float
    max_entropy: float
    normalized: float
    predictability: float
    # exp(entropy): the number of equally likely patterns the window behaves like.
    effective_patterns: float
    dominant_pattern: str
    dominant_share: float
    distribution: tuple[PatternShare, ...]


def _pattern(values: tuple[float, ...]) -> tuple[str, bool]:
    """Rank a window, breaking ties by index, and flag whether it had one."""
    order = sorted(range(len(values)), key=lambda index: (values[index], index))
    ranks = [0] * len(values)
    for rank, index in enumerate(order):
        ranks[index] = rank
    tied = len(set(values)) < len(values)
    return "".join(str(rank) for rank in ranks), tied


def build(candles: list[Candle], order: int = ORDER) -> EntropyReport:
    """Measure the ordinal-pattern entropy of the window's closes."""
    if order < 2:
        raise ValidationError("order must be at least 2")

    closes: list[float] = []
    skipped = 0
    for candle in candles:
        if math.isfinite(candle.close):
            closes.append(candle.close)
        else:
            skipped += 1

    windows = len(closes) - order + 1
    if windows < MIN_WINDOWS:
        raise ValidationError(
            f"at least {MIN_WINDOWS} windows are required, got {max(windows, 0)}"
        )

    counts: dict[str, int] = {}
    ties = 0
    for start in range(windows):
        pattern, tied = _pattern(tuple(closes[start : start + order]))
        counts[pattern] = counts.get(pattern, 0) + 1
        if tied:
            ties += 1

    max_entropy = math.log(math.factorial(order))
    entropy = -sum(
        (count / windows) * math.log(count / windows) for count in counts.values()
    )
    distribution = tuple(
        PatternShare(pattern=pattern, count=count, share=count / windows)
        for pattern, count in sorted(
            counts.items(), key=lambda item: (-item[1], item[0])
        )
    )
    dominant = distribution[0]
    normalized = entropy / max_entropy if max_entropy > 0 else 0.0
    return EntropyReport(
        bars=len(candles),
        order=order,
        windows=windows,
        skipped=skipped,
        ties=ties,
        entropy=entropy,
        max_entropy=max_entropy,
        normalized=normalized,
        predictability=1.0 - normalized,
        effective_patterns=math.exp(entropy),
        dominant_pattern=dominant.pattern,
        dominant_share=dominant.share,
        distribution=distribution,
    )
