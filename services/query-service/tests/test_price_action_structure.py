"""Tests for the market-structure state machine."""

from __future__ import annotations

from app.domain.models import Candle
from app.domain.price_action import structure
from app.domain.price_action.models import Swing


def _closes(closes: list[float]) -> list[Candle]:
    return [
        Candle(
            open_time_ms=index * 60_000,
            open=close,
            high=close,
            low=close,
            close=close,
            volume=1.0,
        )
        for index, close in enumerate(closes)
    ]


def _bar(open_time_ms: int, high: float, low: float, close: float) -> Candle:
    return Candle(
        open_time_ms=open_time_ms,
        open=close,
        high=high,
        low=low,
        close=close,
        volume=1.0,
    )


def _swings(rows: list[tuple[str, float, int, int]]) -> list[Swing]:
    return [
        Swing(kind=kind, price=price, open_time_ms=time, confirmed_at_ms=confirmed, label=None)
        for kind, price, time, confirmed in rows
    ]


def test_close_above_swing_high_marks_bos_and_sets_uptrend() -> None:
    report = structure.build(
        _closes([100, 101, 103]),
        _swings([("high", 102, 60_000, 60_000)]),
    )

    assert [(event.kind, event.direction, event.level) for event in report.events] == [
        ("bos", "bullish", 102)
    ]
    assert (report.trend, report.bias) == ("up", "bullish")


def test_close_below_protective_low_is_choch_after_uptrend() -> None:
    report = structure.build(
        _closes([100, 101, 103, 104, 102, 100, 98]),
        _swings([("high", 102, 60_000, 60_000), ("low", 101, 240_000, 240_000)]),
    )

    assert [event.kind for event in report.events] == ["bos", "choch"]
    assert report.events[-1].direction == "bearish"
    assert report.events[-1].level == 101
    assert report.trend == "down"


def test_a_wick_through_the_level_is_not_a_break() -> None:
    report = structure.build(
        [_bar(0, 100, 99, 100), _bar(60_000, 110, 99, 101)],
        _swings([("high", 102, 0, 0)]),
    )

    assert report.events == ()


def test_a_close_exactly_at_the_level_is_not_a_break() -> None:
    report = structure.build(
        _closes([100, 102]),
        _swings([("high", 102, 0, 0)]),
    )

    assert report.events == ()


def test_a_swing_is_only_usable_after_it_is_confirmed() -> None:
    report = structure.build(
        _closes([100, 103, 100]),
        _swings([("high", 102, 60_000, 120_000)]),
    )

    assert report.events == ()


def test_each_swing_produces_at_most_one_event() -> None:
    report = structure.build(
        _closes([100, 103, 105]),
        _swings([("high", 102, 60_000, 60_000)]),
    )

    assert len(report.events) == 1
