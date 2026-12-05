"""Asynchronous backtest worker.

The HTTP request only validates and queues a run. This worker fetches the
candle range from query-service, replays the snapshotted rule parameters over
it, and records the metrics so the UI can poll the run.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
from cryptoscope_shared.expressions import expression_symbols
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.backtest import run_backtest
from app.infra.backfill import fetch_closes
from app.infra.backtest_store import (
    claim_next_run,
    fail_stale_runs,
    mark_failed,
    mark_succeeded,
)
from app.infra.db import BacktestRunModel
from app.settings import Settings

# A run older than this lost its worker. It comfortably exceeds a bounded fetch
# plus the HTTP timeout, so a rolling restart does not fail an in-flight run.
STALE_RUN_SECONDS = 15 * 60

SessionFactory = async_sessionmaker[AsyncSession]


class BacktestWorker:
    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        settings: Settings,
        logger: Any,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._logger = logger
        self._client = client
        self._interval = settings.backtest_poll_interval_seconds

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
            count = await fail_stale_runs(
                self._session_factory, stale_after_seconds=STALE_RUN_SECONDS
            )
            if count:
                self._logger.warning("marked stale backtest runs as failed", count=count)
        except Exception:
            self._logger.exception("could not reconcile stale backtest runs")

    async def process_once(self, client: httpx.AsyncClient) -> bool:
        run = await claim_next_run(self._session_factory)
        if run is None:
            return False
        await self._execute(run, client)
        return True

    async def _execute(self, run: BacktestRunModel, client: httpx.AsyncClient) -> None:
        try:
            series = None
            closes_b = None
            if run.expression is not None:
                # A composite run needs every series its tree reads. Each fetch
                # stays tenant-scoped through query-service.
                series = {}
                for symbol in expression_symbols(run.expression):
                    series[symbol] = await fetch_closes(
                        client,
                        self._settings,
                        tenant_id=run.tenant_id,
                        symbol=symbol,
                        interval=run.interval,
                        from_ms=run.from_ms,
                        to_ms=run.to_ms,
                    )
                closes = series.get(run.symbol) or []
            else:
                closes = await fetch_closes(
                    client,
                    self._settings,
                    tenant_id=run.tenant_id,
                    symbol=run.symbol,
                    interval=run.interval,
                    from_ms=run.from_ms,
                    to_ms=run.to_ms,
                )
                if run.symbol_b:
                    # A flat spread rule replays against both legs over the
                    # same range; alignment happens in the replay itself.
                    closes_b = await fetch_closes(
                        client,
                        self._settings,
                        tenant_id=run.tenant_id,
                        symbol=run.symbol_b,
                        interval=run.interval,
                        from_ms=run.from_ms,
                        to_ms=run.to_ms,
                    )
            result = run_backtest(
                comparator=run.comparator,
                threshold=run.threshold,
                window_seconds=run.window_seconds,
                cooldown_seconds=run.cooldown_seconds,
                closes=closes,
                interval=run.interval,
                history_maxlen=self._settings.price_history_maxlen,
                expression=run.expression,
                series=series,
                closes_b=closes_b,
                baseline_maxlen=self._settings.price_history_retention_maxlen,
                symbol_b=run.symbol_b,
            )
            await mark_succeeded(
                self._session_factory,
                run_id=run.id,
                bars=result["bars"],
                trigger_count=result["trigger_count"],
                result=result,
            )
            self._logger.info(
                "backtest run succeeded",
                run_id=run.id,
                rule_id=run.rule_id,
                bars=result["bars"],
                triggers=result["trigger_count"],
            )
        except Exception as exc:
            self._logger.exception("backtest run failed", run_id=run.id)
            try:
                await mark_failed(self._session_factory, run_id=run.id, error=str(exc))
            except Exception:
                self._logger.exception(
                    "could not mark backtest run failed", run_id=run.id
                )
