"""Tests for the canonical swing/pivot model."""

from __future__ import annotations

import pytest

from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.price_action import swings


def _candles(highs: list[float], lows: list[float] | None = None) -> list[Candle]:
    lows = lows if lows is not None else [high - 2 for high in highs]
    return [
        Candle(
            open_time_ms=index * 60_000,
            open=(high + low) / 2,
            high=high,
            low=low,
            close=(high + low) / 2,
            volume=1.0,
        )
        for index, (high, low) in enumerate(zip(highs, lows))
    ]


def test_pivot_needs_a_full_window_and_is_confirmed_later() -> None:
    found = swings.detect(
        _candles(
            [100, 105, 102, 106, 101, 104, 100],
            [98, 99, 96, 97, 93, 95, 92],
        ),
        1,
    )

    assert (found[0].kind, found[0].price) == ("high", 105)
    assert found[0].confirmed_at_ms == 2 * 60_000


def test_edge_bars_are_never_pivots() -> None:
    # The peak sits one bar from the start, so a lookback of 2 cannot see it.
    found = swings.detect(_candles([5, 10, 5, 5, 5, 5]), 2)

    assert found == ()


def test_ties_never_form_a_pivot() -> None:
    assert swings.detect(_candles([5, 10, 10, 5, 5, 5]), 1) == ()


def test_consecutive_same_kind_collapses_to_the_extreme() -> None:
    found = swings.detect(
        _candles(
            [100, 110, 105, 120, 108, 115, 100],
            [90, 95, 100, 110, 98, 95, 90],
        ),
        1,
    )

    assert [(swing.kind, swing.price) for swing in found] == [("high", 120)]


def test_alternating_swings_are_labeled_against_the_previous_same_kind() -> None:
    found = swings.detect(
        _candles(
            [100, 110, 105, 115, 108, 112, 104, 111, 100],
            [90, 100, 95, 105, 98, 102, 94, 101, 90],
        ),
        1,
    )

    assert [swing.kind for swing in found] == [
        "high",
        "low",
        "high",
        "low",
        "high",
        "low",
        "high",
    ]
    assert [swing.label for swing in found] == [
        None,
        None,
        "HH",
        "HL",
        "LH",
        "LL",
        "LH",
    ]


def test_lookback_is_validated() -> None:
    with pytest.raises(ValidationError):
        swings.checked_lookback(0)
    with pytest.raises(ValidationError):
        swings.checked_lookback(51)
    assert swings.checked_lookback(50) == 50
