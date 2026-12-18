"""Tests for multi-timeframe structure aggregation."""

from __future__ import annotations

import pytest

from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.price_action import mtf


def _zigzag(direction: int = 1, cycles: int = 12, step: float = 2.0) -> list[Candle]:
    """Alternating bars whose peaks and troughs march in one direction."""
    closes: list[float] = []
    for cycle in range(cycles):
        base = 100 + direction * cycle * step * 2
        closes.extend([base, base + 5, base + 10, base + 5])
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


def _flat(count: int = 48) -> list[Candle]:
    return [
        Candle(
            open_time_ms=index * 60_000,
            open=100,
            high=100,
            low=100,
            close=100,
            volume=1.0,
        )
        for index in range(count)
    ]


def test_agreeing_intervals_produce_a_bullish_consensus() -> None:
    report = mtf.build({"5m": _zigzag(1), "1h": _zigzag(1), "1d": _zigzag(1)})

    assert report.consensus.label == "bullish"
    assert report.consensus.score == pytest.approx(1.0)
    assert report.consensus.aligned == 3
    assert report.consensus.total == 3
    assert report.conflicts == ()


def test_a_weighted_disagreement_can_read_as_mixed() -> None:
    report = mtf.build({"5m": _zigzag(1), "1h": _zigzag(1), "1d": _zigzag(-1)})

    assert report.consensus.label == "mixed"
    assert report.consensus.score == pytest.approx(0.0)


def test_a_series_with_too_little_history_is_omitted_not_scored_flat() -> None:
    report = mtf.build({"5m": _zigzag(1), "1h": _zigzag(1)[:10]})

    assert [row.interval for row in report.intervals] == ["5m"]
    assert report.consensus.total == 1


def test_conflicts_name_both_intervals_and_are_capped() -> None:
    report = mtf.build(
        {
            "1m": _zigzag(1),
            "5m": _zigzag(-1),
            "1h": _zigzag(1),
            "1d": _zigzag(-1),
        }
    )

    assert len(report.conflicts) == 3
    assert report.conflicts[0] == "1d down while 1m up"


def test_each_interval_reports_its_own_trend_and_last_event() -> None:
    report = mtf.build({"1h": _zigzag(-1)})

    row = report.intervals[0]
    assert row.interval == "1h"
    assert row.trend == "down"
    assert row.bias == "bearish"
    assert row.last_event in ("bos", "choch")


def test_intervals_are_deduplicated_and_validated() -> None:
    assert mtf.checked_intervals(["5m", "5m", "1h"]) == ["5m", "1h"]
    with pytest.raises(ValidationError):
        mtf.checked_intervals(["7m"])
    with pytest.raises(ValidationError):
        mtf.checked_intervals(["1m", "5m", "1h", "1d", "15m"])


def test_bar_count_is_validated() -> None:
    with pytest.raises(ValidationError):
        mtf.checked_bars(10)
    with pytest.raises(ValidationError):
        mtf.checked_bars(501)
    assert mtf.checked_bars(500) == 500


def test_empty_series_has_no_consensus():
    report = mtf.build({})

    assert report.intervals == ()
    assert report.consensus.total == 0
    assert report.consensus.label == "mixed"
