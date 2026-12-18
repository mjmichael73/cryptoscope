"""Tests for classical chart-pattern detection and its lifecycle states."""

from __future__ import annotations

import pytest

from app.domain.price_action import chart_patterns, swings
from app.domain.price_action.models import ChartPattern
from tests.price_action_fixtures import candle_path, candles, swing_sequence

TOL = 0.5


def _fixture(
    close_series: list[float], swing_rows: list[tuple[str, float, int]]
) -> tuple[list, list]:
    return candles(close_series), swing_sequence(swing_rows)


GEOMETRIC: dict[str, tuple[list, list]] = {
    "double_top": _fixture(
        [100, 97, 95, 98, 100.2, 98, 97, 96, 96, 96, 96, 96, 94, 93],
        [("high", 100, 0), ("low", 95, 2), ("high", 100.2, 4)],
    ),
    "double_bottom": _fixture(
        [100, 102, 105, 103, 100.2, 102, 103, 104, 104, 104, 104, 104, 106, 107],
        [("low", 100, 0), ("high", 105, 2), ("low", 100.2, 4)],
    ),
    "triple_top": _fixture(
        [100, 97, 95, 98, 100.1, 97, 95.1, 98, 100.2, 98, 97, 96, 94, 93],
        [
            ("high", 100, 0),
            ("low", 95, 2),
            ("high", 100.1, 4),
            ("low", 95.1, 6),
            ("high", 100.2, 8),
        ],
    ),
    "triple_bottom": _fixture(
        [100, 103, 105, 102, 99.9, 103, 104.9, 102, 99.8, 102, 103, 104, 106, 107],
        [
            ("low", 100, 0),
            ("high", 105, 2),
            ("low", 99.9, 4),
            ("high", 104.9, 6),
            ("low", 99.8, 8),
        ],
    ),
    "head_and_shoulders": _fixture(
        [100, 98, 95, 99, 105, 100, 95.2, 99, 100.1, 99, 98, 97, 94, 93],
        [
            ("high", 100, 0),
            ("low", 95, 2),
            ("high", 105, 4),
            ("low", 95.2, 6),
            ("high", 100.1, 8),
        ],
    ),
    "inverse_head_and_shoulders": _fixture(
        [100, 102, 105, 101, 95, 100, 104.8, 102, 100.2, 102, 103, 104, 106, 107],
        [
            ("low", 100, 0),
            ("high", 105, 2),
            ("low", 95, 4),
            ("high", 104.8, 6),
            ("low", 100.2, 8),
        ],
    ),
    "ascending_triangle": _fixture(
        [100, 95, 90, 94, 100.1, 97, 93, 96, 99.9, 98, 96, 98, 101, 102],
        [
            ("high", 100, 0),
            ("low", 90, 2),
            ("high", 100.1, 4),
            ("low", 93, 6),
            ("high", 99.9, 8),
            ("low", 96, 10),
        ],
    ),
    "descending_triangle": _fixture(
        [100, 105, 110, 106, 99.9, 103, 107, 104, 100.1, 102, 104, 102, 99, 98],
        [
            ("low", 100, 0),
            ("high", 110, 2),
            ("low", 99.9, 4),
            ("high", 107, 6),
            ("low", 100.1, 8),
            ("high", 104, 10),
        ],
    ),
    "symmetrical_triangle": _fixture(
        [100, 94, 88, 92, 98, 94, 90, 93, 96, 93, 92.5, 93, 95, 96],
        [
            ("high", 100, 0),
            ("low", 88, 2),
            ("high", 98, 4),
            ("low", 90, 6),
            ("high", 96, 8),
            ("low", 92, 10),
        ],
    ),
    "rectangle": _fixture(
        [100, 95, 90, 95, 100.1, 95, 89.9, 95, 99.9, 95, 90.1, 95, 101, 102],
        [
            ("high", 100, 0),
            ("low", 90, 2),
            ("high", 100.1, 4),
            ("low", 89.9, 6),
            ("high", 99.9, 8),
            ("low", 90.1, 10),
        ],
    ),
    "rising_wedge": _fixture(
        [94, 91, 88, 90, 97, 95, 92, 94, 99, 97, 96, 97.5, 97, 96],
        [
            ("high", 94, 0),
            ("low", 88, 2),
            ("high", 97, 4),
            ("low", 92, 6),
            ("high", 99, 8),
            ("low", 96, 10),
        ],
    ),
    "falling_wedge": _fixture(
        [106, 109, 112, 110, 103, 105, 108, 106, 101, 103, 104, 102.5, 103, 104],
        [
            ("low", 106, 0),
            ("high", 112, 2),
            ("low", 103, 4),
            ("high", 108, 6),
            ("low", 101, 8),
            ("high", 104, 10),
        ],
    ),
    "broadening": _fixture(
        [96, 94, 92, 94, 100, 96, 90, 95, 104, 102, 100, 103, 109, 110],
        [
            ("high", 96, 0),
            ("low", 92, 2),
            ("high", 100, 4),
            ("low", 90, 6),
            ("high", 104, 8),
            ("low", 88, 10),
        ],
    ),
}


def _pole_fixture(direction: int, converging: bool) -> tuple[list, tuple]:
    """A trend leg (after a base pivot), then a consolidation, then a breakout."""
    if direction > 0:
        pole = [100, 99] + [99.5 + index * 1.25 for index in range(9)]
        tail = [109, 107.5, 108.8, 107.6, 108.3, 107.8] if converging else [
            109, 107.5, 108.8, 107.2, 108.5, 107,
        ]
        breakout = [111, 112]
    else:
        pole = [100, 101] + [100.5 - index * 1.25 for index in range(9)]
        tail = [91, 92.5, 91.2, 92.4, 91.7, 92.2] if converging else [
            91, 92.5, 91.2, 92.8, 91.5, 93,
        ]
        breakout = [89, 88]
    path = candle_path(pole + tail + breakout)
    return path, swings.detect(path, 1)


FLAG_LIKE = {
    "bull_flag": _pole_fixture(1, False),
    "bull_pennant": _pole_fixture(1, True),
    "bear_flag": _pole_fixture(-1, False),
    "bear_pennant": _pole_fixture(-1, True),
}

FIXTURES = {**GEOMETRIC, **FLAG_LIKE}

ALL_NAMES = sorted(FIXTURES)


@pytest.mark.parametrize("name", ALL_NAMES)
def test_each_pattern_detects_its_canonical_fixture(name: str) -> None:
    candles_, swings_ = FIXTURES[name]

    result = chart_patterns.detect(candles_, swings_, TOL)

    assert name in {pattern.name for pattern in result}


GEOMETRIC_NAMES = sorted(GEOMETRIC)

BOUNDARY_NAMES = {
    "ascending_triangle",
    "descending_triangle",
    "symmetrical_triangle",
    "rectangle",
    "rising_wedge",
    "falling_wedge",
    "broadening",
}


@pytest.mark.parametrize("name", GEOMETRIC_NAMES)
def test_each_geometric_pattern_rejects_a_perturbed_fixture(name: str) -> None:
    candles_, swings_ = GEOMETRIC[name]
    # Move one anchor 2% - four times the tolerance - off its line. Boundary
    # shapes scan sub-windows, so the anchor must be one every candidate
    # window contains: the middle swing.
    target = 2 if name in BOUNDARY_NAMES else len(swings_) - 1
    anchor = swings_[target]
    perturbed = list(swings_)
    perturbed[target] = type(anchor)(
        kind=anchor.kind,
        price=anchor.price * (1.02 if anchor.kind == "low" else 0.98),
        open_time_ms=anchor.open_time_ms,
        confirmed_at_ms=anchor.confirmed_at_ms,
        label=None,
    )

    result = chart_patterns.detect(candles_, perturbed, TOL)

    first_ms = swings_[0].open_time_ms
    assert not any(
        pattern.name == name and pattern.points[0].open_time_ms == first_ms
        for pattern in result
    )


def _one(result: tuple[ChartPattern, ...], name: str) -> ChartPattern:
    return next(pattern for pattern in result if pattern.name == name)


def test_tolerance_boundary_is_inclusive() -> None:
    candles_ = candles([100, 95, 98, 100.5, 97, 96, 94, 93])
    inside = swing_sequence([("high", 100, 0), ("low", 95, 1), ("high", 100.5, 3)])
    outside = swing_sequence([("high", 100, 0), ("low", 95, 1), ("high", 101.0, 3)])

    assert "double_top" in {p.name for p in chart_patterns.detect(candles_, inside, 0.5)}
    assert "double_top" not in {p.name for p in chart_patterns.detect(candles_, outside, 0.5)}


def test_invalidation_before_trigger_is_never_confirmed() -> None:
    # Price closes above both tops before ever breaking the neckline.
    candles_ = candles([100, 97, 95, 98, 100.2, 101, 102, 103, 103])
    swings_ = swing_sequence([("high", 100, 0), ("low", 95, 2), ("high", 100.2, 4)])

    pattern = _one(chart_patterns.detect(candles_, swings_, TOL), "double_top")

    assert pattern.status == "invalidated"
    assert pattern.breakout_ms is None


def test_truncating_after_breakout_keeps_the_confirmed_status() -> None:
    candles_, swings_ = FIXTURES["double_top"]
    full = _one(chart_patterns.detect(candles_, swings_, TOL), "double_top")
    breakout_index = next(
        index
        for index, candle in enumerate(candles_)
        if candle.open_time_ms == full.breakout_ms
    )
    last_boundary = max(point.open_time_ms for point in full.points)
    boundary_swings = [s for s in swings_ if s.open_time_ms <= last_boundary]

    cut = _one(
        chart_patterns.detect(candles_[: breakout_index + 1], boundary_swings, TOL),
        "double_top",
    )

    assert full.status == cut.status == "confirmed"
    assert full.breakout_ms == cut.breakout_ms


def test_pattern_points_and_targets_are_on_the_expected_side() -> None:
    candles_, swings_ = FIXTURES["double_top"]

    pattern = _one(chart_patterns.detect(candles_, swings_, TOL), "double_top")

    assert [point.price for point in pattern.points] == [100, 95, 100.2]
    assert pattern.trigger == 95
    assert pattern.invalidation == 100.2
    assert pattern.target == pytest.approx(95 - (100.1 - 95))


def test_empty_window_has_no_patterns() -> None:
    assert chart_patterns.detect([], [], TOL) == ()


def test_tolerance_is_validated() -> None:
    from app.domain.errors import ValidationError

    with pytest.raises(ValidationError):
        chart_patterns.checked_tolerance(0)
    with pytest.raises(ValidationError):
        chart_patterns.checked_tolerance(6)
    assert chart_patterns.checked_tolerance(5) == 5


def test_lifecycle_waits_until_the_last_anchor_is_confirmed() -> None:
    from app.domain.price_action.models import Swing
    from tests.price_action_fixtures import BAR_MS

    # The second top is only confirmed at bar 7; the neckline close at bar 5
    # cannot be the breakout of a pattern that included it.
    candles_ = candles([100, 97, 95, 98, 100.2, 94, 95, 96, 96])
    late = [
        Swing(kind="high", price=100, open_time_ms=0, confirmed_at_ms=0, label=None),
        Swing(kind="low", price=95, open_time_ms=2 * BAR_MS, confirmed_at_ms=2 * BAR_MS, label=None),
        Swing(kind="high", price=100.2, open_time_ms=4 * BAR_MS, confirmed_at_ms=7 * BAR_MS, label=None),
    ]

    pattern = _one(chart_patterns.detect(candles_, late, TOL), "double_top")

    assert pattern.status == "forming"
    assert pattern.breakout_ms is None
