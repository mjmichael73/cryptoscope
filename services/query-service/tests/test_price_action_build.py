"""Tests for report assembly, caps, and section wiring."""

from __future__ import annotations

from app.domain.models import Candle
from app.domain.price_action import build, chart_patterns, confluence, swings
from app.domain.price_action.models import (
    ChartPattern,
    ConfluenceFactor,
    PatternPoint,
)


def _zigzag(direction: int = 1, cycles: int = 12, step: float = 2.0) -> list[Candle]:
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


def _oscillating(bars: int) -> list[Candle]:
    """A wave whose peaks and troughs are four bars apart, so lookback 3 sees them."""
    wave = [100.0, 105.0, 110.0, 105.0, 100.0, 95.0, 90.0, 95.0]
    return [
        Candle(
            open_time_ms=index * 60_000,
            open=wave[index % len(wave)],
            high=wave[index % len(wave)],
            low=wave[index % len(wave)],
            close=wave[index % len(wave)],
            volume=1.0,
        )
        for index in range(bars)
    ]


def test_empty_window_is_a_zeroed_report() -> None:
    report = build.assemble([], {})

    assert report.bars == 0
    assert report.close == 0.0
    assert report.structure.trend == "range"
    assert report.patterns == ()
    assert report.trendlines == ()


def test_mtf_section_comes_from_the_supplied_series() -> None:
    report = build.assemble(_zigzag(1), {"5m": _zigzag(1)})

    assert [row.interval for row in report.mtf.intervals] == ["5m"]


def test_swings_are_capped_to_the_newest() -> None:
    candles = _oscillating(1200)
    every_swing = swings.detect(candles, swings.DEFAULT_LOOKBACK)

    report = build.assemble(candles, {})

    assert len(every_swing) > build.MAX_SWINGS
    assert len(report.structure.swings) == build.MAX_SWINGS
    assert report.structure.swings[-1].open_time_ms == every_swing[-1].open_time_ms


def test_patterns_and_events_carry_confluence(monkeypatch) -> None:
    factor = ConfluenceFactor(
        source="levels", detail="Resistance 100.00", distance_pct=0.1, direction="bearish"
    )
    fake_pattern = ChartPattern(
        name="double_top",
        family="reversal",
        direction="bearish",
        status="forming",
        points=(
            PatternPoint(60_000, 100.0),
            PatternPoint(120_000, 95.0),
            PatternPoint(180_000, 100.2),
        ),
        trigger=95.0,
        invalidation=100.2,
        target=89.8,
        breakout_ms=None,
        touches=2,
    )
    monkeypatch.setattr(confluence, "factors", lambda ctx, ms, price: (factor,))
    monkeypatch.setattr(chart_patterns, "detect", lambda *args, **kwargs: (fake_pattern,))

    report = build.assemble(_zigzag(1), {})

    assert report.structure.events
    assert all(event.confluence == (factor,) for event in report.structure.events)
    assert report.patterns and report.patterns[0].confluence == (factor,)


def test_patterns_are_capped_and_ordered_by_their_last_point(monkeypatch) -> None:
    def pattern(index: int) -> ChartPattern:
        return ChartPattern(
            name=f"pattern_{index}",
            family="bilateral",
            direction="neutral",
            status="forming",
            points=(PatternPoint(index * 60_000, 100.0),),
            trigger=None,
            invalidation=None,
            target=None,
            breakout_ms=None,
            touches=2,
        )

    monkeypatch.setattr(
        chart_patterns,
        "detect",
        lambda *args, **kwargs: tuple(pattern(index) for index in range(25)),
    )

    report = build.assemble(_zigzag(1), {})

    assert len(report.patterns) == build.MAX_PATTERNS
    assert report.patterns[-1].name == "pattern_24"
    assert report.patterns[0].name == "pattern_5"
