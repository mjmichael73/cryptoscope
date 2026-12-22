"""Bounded in-memory large-print series per tenant and symbol.

The alert engine evaluates large-print rules against this history when a
print arrives. It is a mirror of what PostgreSQL retains, so a restart
restores the same window it had before, and a redelivered Kafka record is
ignored instead of counting twice.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable

from app.domain.large_prints import LargePrintPoint

SeriesKey = tuple[str, str]
Identity = tuple[int, bool, float, float]


class LargePrintHistory:
    def __init__(self, maxlen: int = 10_000) -> None:
        self._maxlen = maxlen
        self._series: dict[SeriesKey, deque[LargePrintPoint]] = {}
        self._seen: dict[SeriesKey, set[Identity]] = {}

    @property
    def maxlen(self) -> int:
        """Retained prints per series (also the PostgreSQL pruning bound)."""
        return self._maxlen

    def append(
        self,
        tenant_id: str,
        symbol: str,
        ts_ms: int,
        buy: bool,
        price: float,
        size: float,
    ) -> bool:
        """Record one print; False when this exact print is already held."""
        key = (tenant_id, symbol)
        identity: Identity = (int(ts_ms), bool(buy), float(price), float(size))
        seen = self._seen.setdefault(key, set())
        if identity in seen:
            return False

        series = self._series.setdefault(key, deque(maxlen=self._maxlen))
        if len(series) >= self._maxlen:
            # deque drops the oldest on append; forget it so a very old print
            # redelivered later is accepted again instead of silently ignored.
            seen.discard(series[0])
        series.append(identity)
        seen.add(identity)
        return True

    def points(
        self, tenant_id: str, symbol: str, *, since_ms: int | None = None
    ) -> list[LargePrintPoint]:
        """Snapshot of one series, oldest first, optionally from ``since_ms``."""
        series = self._series.get((tenant_id, symbol), ())
        if since_ms is None:
            return list(series)
        return [point for point in series if point[0] >= since_ms]

    def restore(
        self, rows: Iterable[tuple[str, str, int, bool, float, float]]
    ) -> None:
        """Replace series with persisted rows, oldest first per series."""
        for tenant_id, symbol, ts_ms, buy, price, size in rows:
            self.append(tenant_id, symbol, ts_ms, buy, price, size)
