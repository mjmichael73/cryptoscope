"""Bounded in-memory liquidation series per tenant and symbol.

The alert engine evaluates liquidation rules against this history when a
forced order arrives. It is a mirror of what PostgreSQL retains, so a restart
restores the same window it had before, and a redelivered Kafka record is
ignored instead of counting twice.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable

from app.domain.liquidations import LiquidationPoint

SeriesKey = tuple[str, str]
Identity = tuple[int, str, float, float]


class LiquidationHistory:
    def __init__(self, maxlen: int = 10_000) -> None:
        self._maxlen = maxlen
        self._series: dict[SeriesKey, deque[LiquidationPoint]] = {}
        self._seen: dict[SeriesKey, set[Identity]] = {}

    @property
    def maxlen(self) -> int:
        """Retained forced orders per series (also the PostgreSQL pruning bound)."""
        return self._maxlen

    def append(
        self,
        tenant_id: str,
        symbol: str,
        ts_ms: int,
        side: str,
        price: float,
        size: float,
    ) -> bool:
        """Record one forced order; False when this exact order is already held."""
        key = (tenant_id, symbol)
        identity: Identity = (int(ts_ms), str(side), float(price), float(size))
        seen = self._seen.setdefault(key, set())
        if identity in seen:
            return False

        series = self._series.setdefault(key, deque(maxlen=self._maxlen))
        if len(series) >= self._maxlen:
            # deque drops the oldest on append; forget it so a very old order
            # redelivered later is accepted again instead of silently ignored.
            seen.discard(series[0])
        series.append(identity)
        seen.add(identity)
        return True

    def points(
        self, tenant_id: str, symbol: str, *, since_ms: int | None = None
    ) -> list[LiquidationPoint]:
        """Snapshot of one series, oldest first, optionally from ``since_ms``."""
        series = self._series.get((tenant_id, symbol), ())
        if since_ms is None:
            return list(series)
        return [point for point in series if point[0] >= since_ms]

    def restore(
        self, rows: Iterable[tuple[str, str, int, str, float, float]]
    ) -> None:
        """Replace series with persisted rows, oldest first per series."""
        for tenant_id, symbol, ts_ms, side, price, size in rows:
            self.append(tenant_id, symbol, ts_ms, side, price, size)
