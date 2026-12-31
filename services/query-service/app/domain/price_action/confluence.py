"""Confluence between price-action anchors and the platform's other analytics.

The sources are computed once per request (one candle read serves all of
them), then each anchor - a pattern trigger or a structure level - asks which
objects sit within one percent of its price. A factor keeps its own source's
directional meaning; the panel decides whether that agrees with the pattern.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import median

from app.domain import fibonacci, levels, patterns, smc
from app.domain.models import Candle
from app.domain.price_action.models import ConfluenceFactor

CONFLUENCE_PCT = 1.0
MAX_FACTORS = 5


@dataclass(frozen=True)
class ConfluenceContext:
    """Every existing analysis object an anchor can be compared against."""

    levels: tuple[levels.Level, ...] = ()
    gaps: tuple[smc.FairValueGap, ...] = ()
    blocks: tuple[smc.OrderBlock, ...] = ()
    fib_levels: tuple[fibonacci.Level, ...] = ()
    candle_hits: tuple[patterns.PatternHit, ...] = ()
    mtf_label: str = "mixed"
    bar_ms: int = 60_000


def context(candles: Sequence[Candle], mtf_label: str = "mixed") -> ConfluenceContext:
    """Compute every source once for one candle window."""
    candles = list(candles)
    level_set = levels.build(candles)
    structure = smc.build(candles)
    fib_map = fibonacci.build(candles)
    times = [candle.open_time_ms for candle in candles]
    bar_ms = int(median([b - a for a, b in itertools.pairwise(times)])) if len(times) > 1 else 60_000
    return ConfluenceContext(
        levels=level_set.levels,
        gaps=structure.fvgs,
        blocks=structure.order_blocks,
        fib_levels=fib_map.levels,
        candle_hits=patterns.detect(candles),
        mtf_label=mtf_label,
        bar_ms=bar_ms,
    )


def factors(
    ctx: ConfluenceContext, anchor_ms: int, anchor_price: float
) -> tuple[ConfluenceFactor, ...]:
    """Nearby objects for one anchor, nearest first and capped."""
    found: list[ConfluenceFactor] = []

    for level in ctx.levels:
        distance = _distance(level.price, anchor_price)
        if distance <= CONFLUENCE_PCT:
            found.append(
                ConfluenceFactor(
                    source="levels",
                    detail=f"{level.kind.capitalize()} {level.price:.2f}",
                    distance_pct=distance,
                    direction="bullish" if level.kind == "support" else "bearish",
                )
            )

    for gap in ctx.gaps:
        middle = (gap.top + gap.bottom) / 2
        distance = _distance(middle, anchor_price)
        if distance <= CONFLUENCE_PCT:
            found.append(
                ConfluenceFactor(
                    source="smc",
                    detail=f"{gap.kind.capitalize()} FVG {gap.bottom:.2f}-{gap.top:.2f}",
                    distance_pct=distance,
                    direction=gap.kind,
                )
            )

    for block in ctx.blocks:
        middle = (block.top + block.bottom) / 2
        distance = _distance(middle, anchor_price)
        if distance <= CONFLUENCE_PCT:
            found.append(
                ConfluenceFactor(
                    source="smc",
                    detail=f"{block.kind.capitalize()} OB {block.bottom:.2f}-{block.top:.2f}",
                    distance_pct=distance,
                    direction=block.kind,
                )
            )

    for fib in ctx.fib_levels:
        distance = _distance(fib.price, anchor_price)
        if distance <= CONFLUENCE_PCT:
            found.append(
                ConfluenceFactor(
                    source="fibonacci",
                    detail=f"Fib {fib.label} {fib.price:.2f}",
                    distance_pct=distance,
                    direction="neutral",
                )
            )

    for hit in ctx.candle_hits:
        lag = anchor_ms - hit.open_time_ms
        if 0 <= lag <= ctx.bar_ms:
            found.append(
                ConfluenceFactor(
                    source="candle",
                    detail=f"{hit.pattern.replace('_', ' ')} candle",
                    distance_pct=0.0,
                    direction=hit.direction,
                )
            )

    found.sort(key=lambda factor: (factor.distance_pct, factor.source))

    mtf_factor = _mtf_factor(ctx)
    if mtf_factor is not None:
        found.insert(0, mtf_factor)

    return tuple(found[:MAX_FACTORS])


def _mtf_factor(ctx: ConfluenceContext) -> ConfluenceFactor | None:
    if ctx.mtf_label not in ("bullish", "bearish"):
        return None
    return ConfluenceFactor(
        source="mtf",
        detail=f"MTF consensus {ctx.mtf_label}",
        distance_pct=0.0,
        direction=ctx.mtf_label,
    )


def _distance(price: float, anchor: float) -> float:
    if anchor == 0:
        return 0.0 if price == 0 else float("inf")
    return round(abs(price - anchor) / abs(anchor) * 100.0, 6)
