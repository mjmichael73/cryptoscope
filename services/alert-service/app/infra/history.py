"""Rolling close history for the alert engine.

The engine keeps the last N closes per (tenant, symbol, interval) built from
candle_updated events. Crossing, percent-change and RSI comparators read from
the newest evaluation slice of this series. Cross-venue spread rules instead
read the full retained series: their baseline is the pair's own aligned
distribution, which is only meaningful over a window longer than the
evaluation slice (see ``PRICE_HISTORY_RETENTION_MAXLEN``). Closes are also
written to PostgreSQL by the alert service (pruned to the same retention) and
hydrated on startup, so the windows survive a restart instead of warming up
from empty. The admin backfill endpoint can repopulate them from historical
candles.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable

from app.domain.evaluation import Close

DEFAULT_MAXLEN = 480

SeriesKey = tuple[str, str, str]


class PriceHistory:
    def __init__(
        self, maxlen: int = DEFAULT_MAXLEN, eval_maxlen: int | None = None
    ) -> None:
        """Keep up to ``maxlen`` retained closes per series.

        ``eval_maxlen`` bounds the slice the single-series comparators read;
        it defaults to ``maxlen`` so existing callers keep the old behaviour
        where retention and evaluation were the same window. Spread rules
        read the full retained series via ``closes(..., full=True)``.
        """
        self._maxlen = maxlen
        self._eval_maxlen = maxlen if eval_maxlen is None else min(eval_maxlen, maxlen)
        self._series: dict[SeriesKey, deque[Close]] = {}

    @property
    def maxlen(self) -> int:
        """Retained closes per series (also the PostgreSQL pruning bound)."""
        return self._maxlen

    @property
    def retention_maxlen(self) -> int:
        return self._maxlen

    @property
    def eval_maxlen(self) -> int:
        return self._eval_maxlen

    def append(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        open_time_ms: int,
        close: float,
    ) -> None:
        key = (tenant_id, symbol, interval)
        if key not in self._series:
            self._series[key] = deque(maxlen=self._maxlen)
        series = self._series[key]
        # Candle events are at-least-once; replace a repeated candle instead of
        # counting the same close twice.
        if series and series[-1][0] == open_time_ms:
            series[-1] = (open_time_ms, close)
            return
        series.append((open_time_ms, close))

    def closes(
        self, tenant_id: str, symbol: str, interval: str, *, full: bool = False
    ) -> list[Close]:
        """Snapshot of the series, oldest first.

        By default this is the evaluation slice (the newest ``eval_maxlen``
        closes) the single-series comparators have always read. ``full=True``
        returns the whole retained series for spread baselines.
        """
        series = list(self._series.get((tenant_id, symbol, interval), ()))
        if full or len(series) <= self._eval_maxlen:
            return series
        return series[-self._eval_maxlen :]

    def restore(
        self, rows: Iterable[tuple[str, str, str, int, float]]
    ) -> None:
        """Replace series with persisted rows, oldest first per series."""
        for tenant_id, symbol, interval, open_time_ms, close in rows:
            self.append(tenant_id, symbol, interval, open_time_ms, close)

    def restore_series(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        closes: Iterable[Close],
    ) -> None:
        """Replace one series, for example after an admin backfill."""
        series: deque[Close] = deque(maxlen=self._maxlen)
        series.extend(closes)
        self._series[(tenant_id, symbol, interval)] = series
