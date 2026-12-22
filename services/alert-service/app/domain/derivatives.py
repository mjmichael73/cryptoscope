"""Derivatives metrics: funding math and the Binance payload parsers.

Funding is quoted as a per-period rate (8 hours on Binance USD-M). Samples keep
the raw rate so a rule threshold is exchange-native; the annualized percentage
is derived only for display and the gauge.
"""

from __future__ import annotations

from dataclasses import dataclass

# Binance USD-M settles funding every 8 hours, so three periods a day.
FUNDING_PERIODS_PER_DAY = 3
DAYS_PER_YEAR = 365


@dataclass(frozen=True)
class DerivativeSample:
    """One observation of a perpetual market's derivatives state."""

    symbol: str
    ts_ms: int
    funding_rate: float
    mark_price: float | None = None
    open_interest: float | None = None
    long_short_ratio: float | None = None
    source: str = "binance"


def annualized_funding_pct(rate: float) -> float:
    """A per-8h funding rate as a yearly percentage."""
    return rate * FUNDING_PERIODS_PER_DAY * DAYS_PER_YEAR * 100.0


def rank_funding(samples: list[DerivativeSample]) -> list[DerivativeSample]:
    """Keep the newest sample per symbol, ranked by absolute funding.

    A symbol can appear more than once when the page spans several polls; the
    newest row wins. Ordering by the absolute rate puts the most crowded (or
    most discounted) perpetual first, and ties sort by symbol so the ranking is
    deterministic.
    """
    newest: dict[str, DerivativeSample] = {}
    for sample in samples:
        current = newest.get(sample.symbol)
        if current is None or sample.ts_ms > current.ts_ms:
            newest[sample.symbol] = sample
    return sorted(
        newest.values(),
        key=lambda sample: (-abs(sample.funding_rate), sample.symbol),
    )


def gauge_pct(rate: float, cap_pct: float = 100.0) -> float:
    """Annualized funding clamped for the gauge bar."""
    return max(-cap_pct, min(cap_pct, annualized_funding_pct(rate)))


def parse_premium_index(payload: dict) -> tuple[float, float | None]:
    """``(funding rate, mark price)`` from ``/fapi/v1/premiumIndex``.

    The funding rate is required; the mark price is optional because older
    payloads and some symbols omit it.
    """
    rate = float(payload["lastFundingRate"])
    mark_value = payload.get("markPrice")
    mark = None if mark_value is None else float(mark_value)
    return rate, mark


def parse_open_interest(payload: dict) -> float:
    return float(payload["openInterest"])


def parse_long_short_ratio(payload: list[dict]) -> float | None:
    """The newest ratio row, or ``None`` for an empty answer."""
    if not payload:
        return None
    return float(payload[-1]["longShortRatio"])


def evaluate_funding(
    comparator: str, threshold: float, funding_rate: float
) -> tuple[bool, float]:
    """Evaluate one funding rule against the newest rate.

    Returns ``(triggered, current_value)`` where the value is the rate that was
    compared, mirroring the candle comparators' contract.
    """
    if comparator == "funding_above":
        return funding_rate > threshold, funding_rate
    if comparator == "funding_below":
        return funding_rate < threshold, funding_rate
    # A non-funding comparator never fires on the funding path.
    return False, funding_rate
