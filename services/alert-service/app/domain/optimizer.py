"""Plan and score a walk-forward parameter sweep for one alert rule.

The optimizer is split in two halves: this module decides *what* to replay and
*how to rank* the outcomes, while the worker performs the reads and the
replays. Keeping the planning here means the cap, the split, and the ranking
are unit-tested without a database or an HTTP client.

Honesty rules: a combination is scored only from its out-of-sample replay, a
row with no triggers scores nothing instead of dividing by zero, and every row
keeps its in-sample metrics so the overfit delta is visible rather than hidden
behind the winner.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# Every combination replays twice, so one run is bounded at 200 replays.
MAX_COMBINATIONS = 100
MIN_TRAIN_FRACTION = 0.5
MAX_TRAIN_FRACTION = 0.9
DEFAULT_TRAIN_FRACTION = 0.7
# The forward-return horizons averaged into one comparable score.
HORIZONS = ("1h", "4h", "1d")


@dataclass(frozen=True)
class Combination:
    """One point of the grid: a threshold and, for windowed rules, a window."""

    threshold: float
    window_seconds: int | None


@dataclass(frozen=True)
class CombinationResult:
    """One combination's outcome on both sides of the split."""

    threshold: float
    window_seconds: int | None
    in_sample_triggers: int
    out_sample_triggers: int
    in_sample_score: float | None
    out_sample_score: float | None
    # In-sample minus out-of-sample; large positive values are the smell of a
    # threshold fitted to noise.
    overfit_delta: float | None


def checked_train_fraction(fraction: float) -> float:
    if fraction < MIN_TRAIN_FRACTION or fraction > MAX_TRAIN_FRACTION:
        raise ValueError(
            f"train_fraction must be between {MIN_TRAIN_FRACTION} and {MAX_TRAIN_FRACTION}"
        )
    return fraction


def expand_grid(
    *,
    base_threshold: float,
    base_window: int | None,
    thresholds: list[float],
    windows: list[int | None],
    cap: int = MAX_COMBINATIONS,
) -> tuple[Combination, ...]:
    """The cartesian product of the swept values, base values always included.

    Duplicates collapse, so passing the rule's current value in the sweep does
    not replay it twice. The cap is checked here, before any fetch or replay:
    an oversized grid is a rejected request, not a half-finished run.
    """
    threshold_values = sorted({base_threshold, *thresholds})
    known_windows = sorted({window for window in windows if window is not None})
    if base_window is not None:
        known_windows = sorted({base_window, *known_windows})
    # An empty grid still replays the rule's own window_seconds once.
    window_values: list[int | None] = list(known_windows)
    if not window_values:
        window_values = [None]

    combinations = tuple(
        Combination(threshold=threshold, window_seconds=window)
        for threshold in threshold_values
        for window in window_values
    )
    if len(combinations) > cap:
        raise ValueError(
            f"grid expands to {len(combinations)} combinations, more than the {cap} cap"
        )
    return combinations


def split_boundary(*, from_ms: int, to_ms: int, train_fraction: float) -> int:
    """The open time where the in-sample window ends and the test window starts."""
    fraction = checked_train_fraction(train_fraction)
    return from_ms + int((to_ms - from_ms) * fraction)


def _open_time(row: Any) -> int:
    if isinstance(row, tuple):
        return int(row[0])
    return int(row.open_time_ms)


def split_series(rows: list[Any], boundary_ms: int) -> tuple[list[Any], list[Any]]:
    """Partition closes or bars by open time; a bar never crosses the boundary."""
    train = [row for row in rows if _open_time(row) < boundary_ms]
    test = [row for row in rows if _open_time(row) >= boundary_ms]
    return train, test


def score(result: dict[str, Any]) -> float | None:
    """One comparable number: the mean forward return across usable horizons.

    A combination that never triggered has nothing to average and scores
    ``None``; a horizon without samples is skipped rather than counted as zero.
    """
    if not result.get("trigger_count"):
        return None
    means: list[float] = []
    for horizon in HORIZONS:
        row = (result.get("forward_returns") or {}).get(horizon) or {}
        value = row.get("mean_pct")
        if value is not None:
            means.append(float(value))
    if not means:
        return None
    return sum(means) / len(means)


def summarize(
    combination: Combination,
    *,
    train_result: dict[str, Any],
    test_result: dict[str, Any],
) -> CombinationResult:
    in_score = score(train_result)
    out_score = score(test_result)
    return CombinationResult(
        threshold=combination.threshold,
        window_seconds=combination.window_seconds,
        in_sample_triggers=int(train_result.get("trigger_count") or 0),
        out_sample_triggers=int(test_result.get("trigger_count") or 0),
        in_sample_score=in_score,
        out_sample_score=out_score,
        overfit_delta=(
            in_score - out_score
            if in_score is not None and out_score is not None
            else None
        ),
    )


def rank(rows: list[CombinationResult]) -> list[CombinationResult]:
    """Best out-of-sample first; unscored rows last; ties fully deterministic."""
    return sorted(
        rows,
        key=lambda row: (
            0 if row.out_sample_score is not None else 1,
            -(row.out_sample_score or 0.0),
            -(row.in_sample_score or 0.0),
            row.threshold,
            row.window_seconds if row.window_seconds is not None else -1,
        ),
    )
