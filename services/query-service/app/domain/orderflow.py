"""Order-flow analysis over a candle series.

The candle store already carries the taker split, so the per-bar delta (buy
volume minus sell volume), the cumulative delta, and momentum divergences can
be derived without any new storage. This module is pure so the same numbers can
back the REST view today and rule evaluation later.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from app.domain.models import Candle

# A divergence compares a bar against the bar this many positions earlier. Five
# bars is long enough to span a short pullback and short enough that a fresh
# move still registers.
DEFAULT_LOOKBACK = 5


@dataclass(frozen=True)
class OrderFlowRow:
    open_time_ms: int
    close: float
    volume: float
    buy_volume: float
    sell_volume: float
    # Taker-buy minus taker-sell volume for this bar.
    delta: float
    # Running delta from the first bar of the requested range (window-relative).
    cumulative_delta: float
    # Buy share of the bar's volume in [0, 1]; None when the bar has no volume.
    buy_ratio: float | None
    # "bullish" when price made a lower low but cumulative delta did not,
    # "bearish" when price made a higher high but cumulative delta did not.
    divergence: str | None


@dataclass(frozen=True)
class OrderFlowSummary:
    rows: list[OrderFlowRow]
    total_delta: float
    buy_volume: float
    sell_volume: float
    bullish_divergences: int
    bearish_divergences: int


def compute(candles: list[Candle], lookback: int = DEFAULT_LOOKBACK) -> OrderFlowSummary:
    """Build the order-flow rows and the window summary.

    ``cumulative_delta`` is window-relative, like the ``cvd`` indicator, so a
    caller always compares a bar against the same requested range.

    A divergence needs both legs to exist: the bar ``lookback`` positions back
    must be present. Consecutive same-type signals collapse to their newest
    bar, so a sustained move shows one marker instead of a block of badges.
    """
    if lookback < 1:
        lookback = DEFAULT_LOOKBACK
    rows: list[OrderFlowRow] = []
    cumulative = 0.0
    for i, candle in enumerate(candles):
        buy = max(candle.buy_volume, 0.0)
        sell = max(candle.volume - buy, 0.0)
        cumulative += buy - sell

        divergence: str | None = None
        if i >= lookback:
            earlier = candles[i - lookback]
            earlier_cumulative = rows[i - lookback].cumulative_delta
            if candle.close > earlier.close and cumulative < earlier_cumulative:
                divergence = "bearish"
            elif candle.close < earlier.close and cumulative > earlier_cumulative:
                divergence = "bullish"

        rows.append(
            OrderFlowRow(
                open_time_ms=candle.open_time_ms,
                close=candle.close,
                volume=candle.volume,
                buy_volume=buy,
                sell_volume=sell,
                delta=buy - sell,
                cumulative_delta=cumulative,
                buy_ratio=(buy / candle.volume) if candle.volume > 0 else None,
                divergence=divergence,
            )
        )

    for i in range(len(rows) - 1):
        if rows[i].divergence is not None and rows[i].divergence == rows[i + 1].divergence:
            rows[i] = replace(rows[i], divergence=None)

    return OrderFlowSummary(
        rows=rows,
        total_delta=cumulative,
        buy_volume=sum(row.buy_volume for row in rows),
        sell_volume=sum(row.sell_volume for row in rows),
        bullish_divergences=sum(1 for row in rows if row.divergence == "bullish"),
        bearish_divergences=sum(1 for row in rows if row.divergence == "bearish"),
    )
