"""Asynchronous price-history backfill worker.

The gateway only validates and enqueues a job; this worker fetches the candle
range from query-service, writes the closes to ``price_history``, refreshes the
in-memory comparator window, and records progress so the admin UI can poll.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.evaluation import Bar
from app.infra import backfill_store
from app.infra.backfill_store import (
    STATUS_CANCELLED,
    claim_next_job,
    fail_stale_jobs,
    get_job,
    mark_failed,
    mark_succeeded,
)
from app.infra.db import BackfillJobModel
from app.infra.history import PriceHistory
from app.infra.history_store import load_series, upsert_closes
from app.settings import Settings

INTERVAL_MS = {
    "1m": 60_000,
    "5m": 300_000,
    "1h": 3_600_000,
    "1d": 86_400_000,
}

# A running job older than this lost its worker. The value comfortably exceeds
# a bounded fetch plus the HTTP timeout, so a rolling restart of another
# replica does not fail an in-flight job.
STALE_JOB_SECONDS = 15 * 60

SessionFactory = async_sessionmaker[AsyncSession]


def compute_window(
    *, to_ms: int, days: int, interval: str, maxlen: int
) -> tuple[int, int]:
    """Pick a range no wider than needed to fill the comparator window.

    ``days`` is an upper bound from the admin request, but a backfill only
    needs ``maxlen`` closes. Bounding by interval prevents a long request from
    pulling more rows out of ClickHouse than the rolling history can retain.
    """
    interval_ms = INTERVAL_MS[interval]
    needed = (maxlen + 1) * interval_ms
    return to_ms - min(days * 86_400_000, needed), to_ms


async def _fetch_candle_rows(
    client: httpx.AsyncClient,
    settings: Settings,
    *,
    tenant_id: str,
    symbol: str,
    interval: str,
    from_ms: int,
    to_ms: int,
) -> list[dict[str, Any]]:
    """Read the candle rows for one tenant-scoped window from query-service."""
    endpoint = settings.query_service_url.rstrip("/") + "/v1/candles"
    headers = {"X-Tenant-Id": tenant_id}
    if settings.internal_auth_token:
        headers["X-Internal-Auth"] = settings.internal_auth_token
    response = await client.get(
        endpoint,
        params={
            "symbol": symbol,
            "interval": interval,
            "from_ms": from_ms,
            "to_ms": to_ms,
        },
        headers=headers,
    )
    response.raise_for_status()
    return list(response.json())


async def fetch_closes(
    client: httpx.AsyncClient,
    settings: Settings,
    *,
    tenant_id: str,
    symbol: str,
    interval: str,
    from_ms: int,
    to_ms: int,
) -> list[tuple[int, float]]:
    """Read candles from query-service and return distinct closes oldest first."""
    rows = await _fetch_candle_rows(
        client,
        settings,
        tenant_id=tenant_id,
        symbol=symbol,
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
    )
    closes: dict[int, float] = {}
    for row in rows:
        closes[int(row["open_time_ms"])] = float(row["close"])
    return sorted(closes.items())


async def fetch_bars(
    client: httpx.AsyncClient,
    settings: Settings,
    *,
    tenant_id: str,
    symbol: str,
    interval: str,
    from_ms: int,
    to_ms: int,
) -> list[Bar]:
    """Read candles including volume and the taker split, oldest first.

    Order-flow rules (delta divergence, absorption) need more than a close, so
    they replay over these while every close-based rule keeps the lighter
    :func:`fetch_closes`.
    """
    rows = await _fetch_candle_rows(
        client,
        settings,
        tenant_id=tenant_id,
        symbol=symbol,
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
    )
    bars: dict[int, Bar] = {}
    for row in rows:
        open_time_ms = int(row["open_time_ms"])
        bars[open_time_ms] = Bar(
            open_time_ms=open_time_ms,
            close=float(row["close"]),
            buy_volume=float(row.get("buy_volume") or 0.0),
            volume=float(row.get("volume") or 0.0),
        )
    return [bars[ts] for ts in sorted(bars)]


class BackfillWorker:
    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        history: PriceHistory,
        settings: Settings,
        logger: Any,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._history = history
        self._settings = settings
        self._logger = logger
        self._client = client
        self._interval = settings.backfill_poll_interval_seconds

    async def run(self) -> None:
        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=60.0)
        try:
            while True:
                await self._reconcile_stale()
                processed = await self.process_once(client)
                if not processed:
                    await asyncio.sleep(self._interval)
        finally:
            if owns_client:
                await client.aclose()

    async def _reconcile_stale(self) -> None:
        try:
            count = await fail_stale_jobs(
                self._session_factory, stale_after_seconds=STALE_JOB_SECONDS
            )
            if count:
                self._logger.warning("marked stale backfill jobs as failed", count=count)
        except Exception:
            self._logger.exception("could not reconcile stale backfill jobs")

    async def process_once(self, client: httpx.AsyncClient) -> bool:
        job = await claim_next_job(self._session_factory)
        if job is None:
            return False
        await self._execute(job, client)
        return True

    async def _execute(
        self, job: BackfillJobModel, client: httpx.AsyncClient
    ) -> None:
        maxlen = self._history.maxlen
        try:
            if await self._is_cancelled(job):
                self._logger.info("backfill job cancelled before fetch", job_id=job.id)
                return
            closes = await fetch_closes(
                client,
                self._settings,
                tenant_id=job.tenant_id,
                symbol=job.symbol,
                interval=job.interval,
                from_ms=job.from_ms,
                to_ms=job.to_ms,
            )
            # Check again after the fetch: a cancel that arrives while the
            # query is in flight must not be followed by a history write.
            if await self._is_cancelled(job):
                self._logger.info("backfill job cancelled after fetch", job_id=job.id)
                return
            if len(closes) > maxlen:
                closes = closes[-maxlen:]
            imported = await upsert_closes(
                self._session_factory,
                tenant_id=job.tenant_id,
                symbol=job.symbol,
                interval=job.interval,
                closes=closes,
                maxlen=maxlen,
            )
            stored = await load_series(
                self._session_factory,
                tenant_id=job.tenant_id,
                symbol=job.symbol,
                interval=job.interval,
                maxlen=maxlen,
            )
            self._history.restore_series(
                job.tenant_id, job.symbol, job.interval, stored
            )
            await mark_succeeded(
                self._session_factory,
                job_id=job.id,
                imported=imported,
                stored=len(stored),
            )
            self._logger.info(
                "backfill job succeeded",
                job_id=job.id,
                symbol=job.symbol,
                interval=job.interval,
                imported=imported,
                stored=len(stored),
            )
        except Exception as exc:
            self._logger.exception("backfill job failed", job_id=job.id)
            try:
                await mark_failed(
                    self._session_factory, job_id=job.id, error=str(exc)
                )
            except Exception:
                self._logger.exception(
                    "could not mark backfill job failed", job_id=job.id
                )

    async def _is_cancelled(self, job: BackfillJobModel) -> bool:
        try:
            current = await get_job(
                self._session_factory,
                tenant_id=job.tenant_id,
                job_id=job.id,
            )
        except Exception:
            self._logger.exception(
                "could not check backfill cancellation", job_id=job.id
            )
            return False
        return current is not None and current.status == STATUS_CANCELLED


__all__ = [
    "BackfillWorker",
    "backfill_store",
    "compute_window",
    "fetch_closes",
]
