"""Read-side value types."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Candle:
    open_time_ms: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    # Taker-buy part of volume. Older rows and the gRPC candle path default to
    # 0, so volume-derived indicators treat them as all taker sell.
    buy_volume: float = 0.0


@dataclass(frozen=True)
class LargePrint:
    """One trade above the ingest notional threshold."""

    ts_ms: int
    price: float
    size: float
    # buy is True when the taker was the buyer.
    buy: bool
    notional: float


@dataclass(frozen=True)
class IndicatorPoint:
    time_ms: int
    value: float


@dataclass(frozen=True)
class DepthLevel:
    """One price level of an order-book snapshot."""

    price: float
    size: float


@dataclass(frozen=True)
class DepthSnapshot:
    """One top-of-book observation. Bids and asks are parallel level lists."""

    ts_ms: int
    source: str
    bids: list[DepthLevel]
    asks: list[DepthLevel]

    @property
    def imbalance(self) -> float:
        """Resting-size imbalance in [-1, 1]; positive means bids dominate."""
        bid = sum(level.size for level in self.bids)
        ask = sum(level.size for level in self.asks)
        if bid + ask == 0:
            return 0.0
        return (bid - ask) / (bid + ask)


@dataclass(frozen=True)
class Liquidation:
    """One forced order from a derivatives venue.

    ``side`` names the liquidated position: "long" was sold out by the
    exchange, "short" was bought back.
    """

    symbol: str
    ts_ms: int
    source: str
    side: str
    price: float
    size: float


@dataclass(frozen=True)
class SymbolSummary:
    """Historical coverage of one symbol in the candle store."""

    symbol: str
    first_open_time_ms: int
    last_open_time_ms: int
    candle_count: int
    intervals: list[str]
