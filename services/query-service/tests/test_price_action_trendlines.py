"""Tests for support/resistance line fitting and channels."""

from __future__ import annotations

import pytest

from app.domain.price_action import trendlines
from app.domain.price_action.models import Trendline
from tests.price_action_fixtures import candles, swing_sequence


def _support(result: tuple[Trendline, ...]) -> Trendline:
    return next(line for line in result if line.kind == "support")


def test_two_touches_over_a_minimum_span_are_the_minimum_evidence() -> None:
    found = trendlines.fit(
        candles([10, 10 + 1 / 3, 10 + 2 / 3, 11, 11 + 1 / 3, 11 + 2 / 3, 12, 12 + 1 / 3]),
        swing_sequence([("low", 10, 0), ("low", 12, 6)]),
        0.5,
    )

    line = _support(found)
    assert line.touches == 2
    assert line.slope_per_bar == pytest.approx(1 / 3)


def test_a_pair_closer_than_the_minimum_span_is_not_a_line() -> None:
    found = trendlines.fit(
        candles([10, 10.5, 11, 11.5]),
        swing_sequence([("low", 10, 0), ("low", 11, 3)]),
        0.5,
    )

    assert found == ()


def test_a_third_touch_raises_the_touch_count() -> None:
    found = trendlines.fit(
        candles([10 + i / 3 for i in range(13)]),
        swing_sequence([("low", 10, 0), ("low", 12, 6), ("low", 14, 12)]),
        0.5,
    )

    assert _support(found).touches == 3


def test_a_close_beyond_the_line_marks_it_broken() -> None:
    found = trendlines.fit(
        candles([10, 10 + 1 / 3, 10 + 2 / 3, 11, 11 + 1 / 3, 11 + 2 / 3, 12, 11.5]),
        swing_sequence([("low", 10, 0), ("low", 12, 6)]),
        0.5,
    )

    line = _support(found)
    assert line.broken is True
    assert line.broken_at_ms == 7 * 60_000


def test_a_candle_through_the_line_by_more_than_tolerance_rejects_it() -> None:
    found = trendlines.fit(
        candles([10, 10.3, 10.4, 11, 11.3, 11.6, 12]),
        swing_sequence([("low", 10, 0), ("low", 12, 6)]),
        0.5,
    )

    assert found == ()


def test_channel_offset_is_the_opposite_extreme_distance() -> None:
    found = trendlines.fit(
        candles([10, 11, 12, 12, 12, 12, 12]),
        swing_sequence([("low", 10, 0), ("low", 12, 6)]),
        0.5,
    )

    line = _support(found)
    assert line.channel_offset == pytest.approx(12 - 10 - (1 / 3) * 2)
    assert [point.price for point in line.channel_points] == pytest.approx(
        [point.price + line.channel_offset for point in line.points]
    )


def test_a_break_before_the_anchor_is_confirmed_is_not_counted() -> None:
    from app.domain.price_action.models import Swing
    from tests.price_action_fixtures import BAR_MS

    candles_ = candles([10, 10 + 1 / 3, 10 + 2 / 3, 11, 11 + 1 / 3, 11 + 2 / 3, 12, 11.5, 12.8])
    first = Swing(kind="low", price=10, open_time_ms=0, confirmed_at_ms=0, label=None)
    second = Swing(
        kind="low",
        price=12,
        open_time_ms=6 * BAR_MS,
        confirmed_at_ms=8 * BAR_MS,
        label=None,
    )

    line = _support(trendlines.fit(candles_, [first, second], 0.5))

    assert line.broken is False
