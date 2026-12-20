"""Tests for the walk-forward optimizer's pure planning and scoring."""

from __future__ import annotations

import pytest

from app.domain import optimizer


def _result(
    *,
    triggers: int,
    means: dict[str, float | None] | None = None,
) -> dict:
    forward = {
        horizon: {"mean_pct": value, "win_rate_pct": None, "samples": triggers}
        for horizon, value in (means or {}).items()
    }
    return {"trigger_count": triggers, "forward_returns": forward}


def test_grid_includes_the_base_values_and_dedupes() -> None:
    combos = optimizer.expand_grid(
        base_threshold=1.0,
        base_window=300,
        thresholds=[1.0, 2.0],
        windows=[300, 600],
    )

    assert optimizer.Combination(threshold=1.0, window_seconds=300) in combos
    assert combos.count(optimizer.Combination(threshold=1.0, window_seconds=300)) == 1
    assert len(combos) == 4


def test_grid_without_windows_keeps_the_base_window() -> None:
    combos = optimizer.expand_grid(
        base_threshold=1.0, base_window=None, thresholds=[2.0], windows=[]
    )

    assert combos == (
        optimizer.Combination(threshold=1.0, window_seconds=None),
        optimizer.Combination(threshold=2.0, window_seconds=None),
    )


def test_grid_over_the_cap_is_rejected_before_any_replay() -> None:
    with pytest.raises(ValueError, match="more than the 4"):
        optimizer.expand_grid(
            base_threshold=1.0,
            base_window=300,
            thresholds=[2.0, 3.0],
            windows=[300, 600],
            cap=4,
        )


@pytest.mark.parametrize("fraction", [0.49, 0.91])
def test_train_fraction_is_bounded(fraction: float) -> None:
    with pytest.raises(ValueError, match="train_fraction must be between"):
        optimizer.split_boundary(from_ms=0, to_ms=1000, train_fraction=fraction)


def test_split_boundary_uses_time_not_bar_count() -> None:
    # 70% of the window, rounded down to the millisecond.
    assert optimizer.split_boundary(from_ms=1_000, to_ms=11_000, train_fraction=0.7) == 8_000


def test_slicing_never_moves_a_bar_across_the_boundary() -> None:
    closes = [(0, 1.0), (100, 2.0), (200, 3.0), (300, 4.0)]

    train, test = optimizer.split_series(closes, boundary_ms=200)

    assert train == [(0, 1.0), (100, 2.0)]
    assert test == [(200, 3.0), (300, 4.0)]
    assert len(train) + len(test) == len(closes)


def test_score_needs_triggers_and_a_usable_horizon() -> None:
    assert optimizer.score(_result(triggers=0, means={"1h": 1.0})) is None
    assert optimizer.score(_result(triggers=3)) is None
    assert optimizer.score(_result(triggers=3, means={"1h": None})) is None


def test_score_averages_the_available_horizons() -> None:
    result = _result(triggers=3, means={"1h": 1.0, "4h": 2.0, "1d": None})

    assert optimizer.score(result) == pytest.approx(1.5)


def test_summary_keeps_both_splits_and_the_overfit_delta() -> None:
    row = optimizer.summarize(
        optimizer.Combination(threshold=2.0, window_seconds=300),
        train_result=_result(triggers=4, means={"1h": 3.0}),
        test_result=_result(triggers=2, means={"1h": 1.0}),
    )

    assert row.in_sample_score == pytest.approx(3.0)
    assert row.out_sample_score == pytest.approx(1.0)
    assert row.overfit_delta == pytest.approx(2.0)
    assert row.in_sample_triggers == 4
    assert row.out_sample_triggers == 2


def test_summary_has_no_delta_when_a_split_is_unscorable() -> None:
    row = optimizer.summarize(
        optimizer.Combination(threshold=2.0, window_seconds=None),
        train_result=_result(triggers=4, means={"1h": 3.0}),
        test_result=_result(triggers=0),
    )

    assert row.out_sample_score is None
    assert row.overfit_delta is None


def test_ranking_prefers_out_of_sample_and_keeps_unscored_rows_last() -> None:
    rows = [
        optimizer.CombinationResult(1.0, None, 10, 0, 5.0, None, None),
        optimizer.CombinationResult(2.0, None, 8, 3, 4.0, 2.0, 2.0),
        optimizer.CombinationResult(3.0, None, 9, 3, 4.0, 2.0, 2.0),
        optimizer.CombinationResult(4.0, None, 9, 3, 4.0, 3.0, 1.0),
    ]

    ranked = optimizer.rank(rows)

    assert [row.threshold for row in ranked] == [4.0, 2.0, 3.0, 1.0]
