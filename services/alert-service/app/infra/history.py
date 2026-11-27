"""Rolling close history for the alert engine.

The engine keeps the last N closes per (tenant, symbol, interval) built from
candle_updated events. Crossing, percent-change and RSI comparators read from
this series. Closes are also written to PostgreSQL by the alert service and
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
    def __init__(self, maxlen: int = DEFAULT_MAXLEN) -> None:
        self._maxlen = maxlen
        self._series: dict[SeriesKey, deque[Close]] = {}

    @property
    def maxlen(self) -> int:
        return self._maxlen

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

    def closes(self, tenant_id: str, symbol: str, interval: str) -> list[Close]:
        """Snapshot of the series, oldest first."""
        return list(self._series.get((tenant_id, symbol, interval), ()))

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
