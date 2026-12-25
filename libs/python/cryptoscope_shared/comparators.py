"""Shared alert-rule comparator vocabulary.

The command service validates and stores alert rules with these values and the
alert service evaluates them, so both sides must agree on the exact strings.
This module is the single source of truth; neither service defines its own
comparator list.

Semantics (evaluated by the alert service over a rolling series of closes):

- ``above`` / ``below``          — current close vs threshold
- ``crosses_above``              — previous close <= threshold and current close > threshold
- ``crosses_below``              — previous close >= threshold and current close < threshold
- ``pct_change_above`` / ``_below`` — percent change over ``window_seconds`` crosses
  +/-threshold (threshold is a positive percentage)
- ``rsi_above`` / ``rsi_below``  — RSI(14) of the rolling close window vs threshold
- ``spread_above`` / ``spread_below`` — basis-point spread of two venues' closes vs
  +/-threshold, evaluated only on timestamps both series have
- ``spread_zscore_above``        — the current spread's z-score against the pair's
  own aligned spread history vs threshold
- ``spread_percentile_above`` / ``spread_percentile_below`` — the current
  spread's percentile rank (0–100) within the pair's own aligned spread
  history vs threshold, which must be between 0 and 100
- ``delta_divergence``            — price and cumulative taker delta move apart
  over a five-bar lookback: a higher price high with a lower delta high
  (bearish, negative value) or a lower price low with a higher delta low
  (bullish, positive value). Triggers when the absolute delta gap reaches the
  threshold (0 fires on any divergence).
- ``absorption``                 — the newest bar's volume is at least the
  threshold multiple of the previous bars' mean while its close-to-close move
  stays within their mean absolute move: heavy volume that price absorbed.
  The value is the volume multiple.
- ``funding_above`` / ``funding_below`` — the newest perpetual funding rate
  (a fraction, e.g. ``0.0001`` is 1 bp per 8h period) vs threshold. Evaluated
  on the derivatives sample cadence, not the candle stream.
- ``liquidation_above`` / ``liquidation_below`` — net forced-order notional in
  the last ``window_seconds`` (short liquidations minus long liquidations:
  positive is forced buying from a short squeeze, negative is forced selling
  from a long flush) vs threshold. Evaluated on liquidation events, not the
  candle stream.
- ``book_imbalance_above`` / ``book_imbalance_below`` — the newest depth
  snapshot's resting-size imbalance in ``[-1, 1]`` (positive is bids
  dominating the book) vs threshold. Evaluated on depth snapshots, not the
  candle stream.
- ``large_print_above`` / ``large_print_below`` — net large-print notional in
  the last ``window_seconds`` (taker buys minus sells: positive is aggressive
  buying) vs threshold. Evaluated on large-print events, not the candle
  stream.
- ``drawdown_pct_above`` / ``drawdown_pct_below`` — percentage drawdown of the
  current close from the rolling peak close over ``window_seconds``
  (``(peak - current) / peak * 100``) vs threshold. Evaluated on candle
  events like other price-history comparators.
- ``volume_spike_above`` / ``volume_spike_below`` — the current bar's volume
  divided by the average volume of the prior bars in the rolling
  ``window_seconds`` (a multiple, e.g. ``3`` means 3x the recent average) vs
  threshold. Evaluated on candle events like other price-history comparators.

Spread comparators need a second symbol (``symbol_b``) and never take a
``window_seconds`` baseline; the baseline is the aligned history both series
retain. Order-flow comparators read the per-bar volume and taker split, so
they are evaluated only where those are available.
"""

from __future__ import annotations

from enum import Enum

# Intervals the stream-processor actually emits candle_updated events for.
# A rule outside this set would never be evaluated.
ALLOWED_INTERVALS = {"1m", "5m", "1h"}

# pct_change windows: at least one minute, at most one day.
MIN_WINDOW_SECONDS = 60
MAX_WINDOW_SECONDS = 86400


class Comparator(str, Enum):
    ABOVE = "above"
    BELOW = "below"
    CROSSES_ABOVE = "crosses_above"
    CROSSES_BELOW = "crosses_below"
    PCT_CHANGE_ABOVE = "pct_change_above"
    PCT_CHANGE_BELOW = "pct_change_below"
    RSI_ABOVE = "rsi_above"
    RSI_BELOW = "rsi_below"
    SPREAD_ABOVE = "spread_above"
    SPREAD_BELOW = "spread_below"
    SPREAD_ZSCORE_ABOVE = "spread_zscore_above"
    SPREAD_PERCENTILE_ABOVE = "spread_percentile_above"
    SPREAD_PERCENTILE_BELOW = "spread_percentile_below"
    DELTA_DIVERGENCE = "delta_divergence"
    ABSORPTION = "absorption"
    FUNDING_ABOVE = "funding_above"
    FUNDING_BELOW = "funding_below"
    LIQUIDATION_ABOVE = "liquidation_above"
    LIQUIDATION_BELOW = "liquidation_below"
    BOOK_IMBALANCE_ABOVE = "book_imbalance_above"
    BOOK_IMBALANCE_BELOW = "book_imbalance_below"
    LARGE_PRINT_ABOVE = "large_print_above"
    LARGE_PRINT_BELOW = "large_print_below"

    DRAWDOWN_PCT_ABOVE = "drawdown_pct_above"
    DRAWDOWN_PCT_BELOW = "drawdown_pct_below"

    VOLUME_SPIKE_ABOVE = "volume_spike_above"
    VOLUME_SPIKE_BELOW = "volume_spike_below"


SPREAD_COMPARATORS = {
    Comparator.SPREAD_ABOVE.value,
    Comparator.SPREAD_BELOW.value,
    Comparator.SPREAD_ZSCORE_ABOVE.value,
    Comparator.SPREAD_PERCENTILE_ABOVE.value,
    Comparator.SPREAD_PERCENTILE_BELOW.value,
}

# Percentile comparators compare a 0–100 rank, so their threshold is range-checked.
PERCENTILE_COMPARATORS = {
    Comparator.SPREAD_PERCENTILE_ABOVE.value,
    Comparator.SPREAD_PERCENTILE_BELOW.value,
}

# Order-flow comparators read per-bar volume and the taker split in addition to
# closes, so only the live engine and replays that carry those series can
# evaluate them.
ORDERFLOW_COMPARATORS = {
    Comparator.DELTA_DIVERGENCE.value,
    Comparator.ABSORPTION.value,
}

# Funding comparators read the perpetual funding rate the derivatives poller
# stores, so they are evaluated on that cadence instead of on candle events.
FUNDING_COMPARATORS = {
    Comparator.FUNDING_ABOVE.value,
    Comparator.FUNDING_BELOW.value,
}

# Liquidation comparators read the forced-order feed over a rolling window, so
# they are evaluated when a liquidation event arrives, not on candle events.
LIQUIDATION_COMPARATORS = {
    Comparator.LIQUIDATION_ABOVE.value,
    Comparator.LIQUIDATION_BELOW.value,
}

# Book-imbalance comparators read the depth feed, so they are evaluated when a
# depth snapshot arrives, not on candle events.
BOOK_IMBALANCE_COMPARATORS = {
    Comparator.BOOK_IMBALANCE_ABOVE.value,
    Comparator.BOOK_IMBALANCE_BELOW.value,
}

# Large-print comparators read the trade feed over a rolling window, so they
# are evaluated when a print event arrives, not on candle events.
LARGE_PRINT_COMPARATORS = {
    Comparator.LARGE_PRINT_ABOVE.value,
    Comparator.LARGE_PRINT_BELOW.value,
}

# Drawdown comparators read rolling closes and compare the current percentage
# drop from the peak over a window, so they are price-history comparators.
DRAWDOWN_COMPARATORS = {
    Comparator.DRAWDOWN_PCT_ABOVE.value,
    Comparator.DRAWDOWN_PCT_BELOW.value,
}

# Volume-spike comparators compare the current bar volume to the average volume
# over a rolling window, so they are price-history comparators (volume series).
VOLUME_SPIKE_COMPARATORS = {
    Comparator.VOLUME_SPIKE_ABOVE.value,
    Comparator.VOLUME_SPIKE_BELOW.value,
}


def orderflow_required(comparator: str) -> bool:
    """Whether the comparator needs volume and taker-split history."""
    return comparator in ORDERFLOW_COMPARATORS


def spread_pair_required(comparator: str) -> bool:
    """Whether the comparator compares two symbols instead of one series."""
    return comparator in SPREAD_COMPARATORS


def window_required(comparator: str) -> bool:
    """Whether the comparator needs a ``window_seconds`` parameter."""
    return comparator in (
        Comparator.PCT_CHANGE_ABOVE.value,
        Comparator.PCT_CHANGE_BELOW.value,
        Comparator.LIQUIDATION_ABOVE.value,
        Comparator.LIQUIDATION_BELOW.value,
        Comparator.LARGE_PRINT_ABOVE.value,
        Comparator.LARGE_PRINT_BELOW.value,
        Comparator.DRAWDOWN_PCT_ABOVE.value,
        Comparator.DRAWDOWN_PCT_BELOW.value,
        Comparator.VOLUME_SPIKE_ABOVE.value,
        Comparator.VOLUME_SPIKE_BELOW.value,
    )


def validate_rule_params(
    comparator: str, window_seconds: int | None, threshold: float | None = None
) -> None:
    """Validate the comparator/window pairing. Raises ValueError when invalid.

    ``threshold`` is optional because window-only validation predates it; when
    given, percentile comparators must carry a threshold in the rank range
    0–100 so a rule cannot silently compare against an impossible percentile.
    """
    try:
        Comparator(comparator)
    except ValueError as exc:
        raise ValueError(f"unknown comparator: {comparator}") from exc

    if (
        comparator in PERCENTILE_COMPARATORS
        and threshold is not None
        and not 0.0 <= threshold <= 100.0
    ):
        raise ValueError(f"{comparator} threshold must be between 0 and 100")

    if (
        comparator == Comparator.DELTA_DIVERGENCE.value
        and threshold is not None
        and threshold < 0
    ):
        raise ValueError("delta_divergence threshold must not be negative")
    if (
        comparator == Comparator.ABSORPTION.value
        and threshold is not None
        and threshold <= 0
    ):
        raise ValueError("absorption threshold must be positive")

    if (
        comparator in BOOK_IMBALANCE_COMPARATORS
        and threshold is not None
        and not -1.0 <= threshold <= 1.0
    ):
        raise ValueError(f"{comparator} threshold must be between -1 and 1")

    if (
        comparator in DRAWDOWN_COMPARATORS
        and threshold is not None
        and threshold < 0
    ):
        raise ValueError(f"{comparator} threshold must not be negative")

    if (
        comparator in VOLUME_SPIKE_COMPARATORS
        and threshold is not None
        and threshold <= 0
    ):
        raise ValueError(f"{comparator} threshold must be positive")

    if window_required(comparator):
        if window_seconds is None:
            raise ValueError(f"{comparator} requires window_seconds")
        if not MIN_WINDOW_SECONDS <= window_seconds <= MAX_WINDOW_SECONDS:
            raise ValueError(
                f"window_seconds must be between {MIN_WINDOW_SECONDS} and {MAX_WINDOW_SECONDS}"
            )
    elif window_seconds is not None:
        raise ValueError(f"{comparator} does not take window_seconds")
