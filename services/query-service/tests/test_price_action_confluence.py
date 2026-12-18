"""Tests for confluence between price-action anchors and existing analytics."""

from __future__ import annotations

from app.domain import levels, smc
from app.domain.models import Candle
from app.domain.price_action import confluence



def _context(**overrides) -> confluence.ConfluenceContext:
    return confluence.ConfluenceContext(**overrides)


def test_a_nearby_support_level_is_reported_with_its_distance() -> None:
    ctx = _context(levels=(levels.Level(price=99.7, kind="support", touches=2, last_touch_ms=0),))

    found = confluence.factors(ctx, anchor_ms=0, anchor_price=100)

    assert [(factor.source, factor.direction) for factor in found] == [
        ("levels", "bullish")
    ]
    assert found[0].distance_pct == 0.3
    assert found[0].detail == "Support 99.70"


def test_a_level_further_than_the_confluence_band_is_not_reported() -> None:
    ctx = _context(levels=(levels.Level(price=98, kind="support", touches=2, last_touch_ms=0),))

    assert confluence.factors(ctx, anchor_ms=0, anchor_price=100) == ()


def test_a_fair_value_gap_is_reported_by_its_range() -> None:
    gap = smc.FairValueGap(
        kind="bullish",
        top=100.4,
        bottom=99.6,
        open_time_ms=0,
        filled_pct=0.0,
        mitigated=False,
        filled=False,
        mitigated_at_ms=None,
    )

    found = confluence.factors(
        _context(gaps=(gap,)), anchor_ms=0, anchor_price=100
    )

    assert found[0].source == "smc"
    assert found[0].detail == "Bullish FVG 99.60-100.40"
    assert found[0].direction == "bullish"


def test_fibonacci_rungs_are_neutral() -> None:
    from app.domain.fibonacci import Level

    ctx = _context(fib_levels=(Level(ratio=0.618, label="61.8%", price=100.2, kind="retracement"),))

    found = confluence.factors(ctx, anchor_ms=0, anchor_price=100)

    assert [(factor.source, factor.direction) for factor in found] == [
        ("fibonacci", "neutral")
    ]


def test_a_candlestick_hit_on_the_anchor_candle_is_included() -> None:
    hammer = Candle(
        open_time_ms=0, open=100, high=101, low=97, close=100.5, volume=1.0
    )

    found = confluence.factors(
        _context(candle_hits=confluence.context([hammer]).candle_hits),
        anchor_ms=0,
        anchor_price=100,
    )

    assert ("candle", "bullish") in [(factor.source, factor.direction) for factor in found]


def test_mtf_consensus_is_a_factor_when_it_has_a_direction() -> None:
    found = confluence.factors(
        _context(mtf_label="bearish"), anchor_ms=0, anchor_price=100
    )

    assert [(factor.source, factor.direction) for factor in found] == [
        ("mtf", "bearish")
    ]


def test_factors_are_capped_and_ordered_by_distance() -> None:
    close_levels = tuple(
        levels.Level(price=100 + offset, kind="resistance", touches=1, last_touch_ms=0)
        for offset in (0.9, 0.2, 0.5, 0.1, 0.7, 0.3)
    )

    found = confluence.factors(
        _context(levels=close_levels), anchor_ms=0, anchor_price=100
    )

    assert len(found) == 5
    assert [round(factor.distance_pct, 1) for factor in found] == [0.1, 0.2, 0.3, 0.5, 0.7]


def test_context_builds_sources_from_a_real_window() -> None:
    candles = [
        Candle(
            open_time_ms=index * 60_000,
            open=100.0,
            high=100.5,
            low=99.5,
            close=100.0,
            volume=1.0,
        )
        for index in range(10)
    ]

    ctx = confluence.context(candles, "bullish")

    assert ctx.mtf_label == "bullish"
    assert ctx.bar_ms == 60_000
    assert isinstance(ctx.levels, tuple)
