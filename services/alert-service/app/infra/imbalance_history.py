"""Bounded in-memory imbalance series per tenant and symbol.

The alert engine evaluates book-imbalance rules against this history when a
depth snapshot arrives. It mirrors what PostgreSQL retains, so a restart
restores the window, and a redelivered Kafka record is ignored instead of
shifting the newest value twice.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable

from app.domain.imbalance import ImbalancePoint

SeriesKey = tuple[str, str]
Identity = tuple[int, float]


class ImbalanceHistory:
    def __init__(self, maxlen: int = 5_000) -> None:
        self._maxlen = maxlen
        self._series: dict[SeriesKey, deque[ImbalancePoint]] = {}
        self._seen: dict[SeriesKey, set[Identity]] = {}

    @property
    def maxlen(self) -> int:
        """Retained observations per series (also the PostgreSQL pruning bound)."""
        return self._maxlen

    def append(self, tenant_id: str, symbol: str, ts_ms: int, imbalance: float) -> bool:
        """Record one observation; False when this exact one is already held."""
        key = (tenant_id, symbol)
        identity: Identity = (int(ts_ms), float(imbalance))
        seen = self._seen.setdefault(key, set())
        if identity in seen:
            return False

        series = self._series.setdefault(key, deque(maxlen=self._maxlen))
        if len(series) >= self._maxlen:
            seen.discard(series[0])
        series.append(identity)
        seen.add(identity)
        return True

    def points(
        self, tenant_id: str, symbol: str, *, since_ms: int | None = None
    ) -> list[ImbalancePoint]:
        """Snapshot of one series, oldest first, optionally from ``since_ms``."""
        series = self._series.get((tenant_id, symbol), ())
        if since_ms is None:
            return list(series)
        return [point for point in series if point[0] >= since_ms]

    def restore(self, rows: Iterable[tuple[str, str, int, float]]) -> None:
        """Replace series with persisted rows, oldest first per series."""
        for tenant_id, symbol, ts_ms, imbalance in rows:
            self.append(tenant_id, symbol, ts_ms, imbalance)
