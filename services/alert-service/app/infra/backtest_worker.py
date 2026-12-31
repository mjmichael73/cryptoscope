"""Asynchronous backtest worker.

The HTTP request only validates and queues a run. This worker fetches the
candle range from query-service, replays the snapshotted rule parameters over
it, and records the metrics so the UI can poll the run.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
from cryptoscope_shared.comparators import (
    BOOK_IMBALANCE_COMPARATORS,
    LARGE_PRINT_COMPARATORS,
    LIQUIDATION_COMPARATORS,
    orderflow_required,
)
from cryptoscope_shared.expressions import expression_symbols
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.backtest import run_backtest
from app.domain.evaluation import expression_uses_orderflow
from app.domain.imbalance import ImbalancePoint
from app.domain.large_prints import LargePrintPoint
from app.domain.liquidations import LiquidationPoint
from app.infra.backfill import fetch_bars, fetch_closes
from app.infra.backtest_store import (
    claim_next_run,
    fail_stale_runs,
    mark_failed,
    mark_succeeded,
)
from app.infra.db import BacktestRunModel
from app.infra.imbalance_store import load_range as load_imbalance_range
from app.infra.large_print_store import load_range as load_large_print_range
from app.infra.liquidation_store import load_range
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
            liquidations = await load_liquidation_series(
                self._session_factory,
                settings=self._settings,
                tenant_id=run.tenant_id,
                symbol=run.symbol,
                from_ms=run.from_ms,
                to_ms=run.to_ms,
                comparator=run.comparator,
            )
            imbalances = await load_imbalance_series(
                self._session_factory,
                settings=self._settings,
                tenant_id=run.tenant_id,
                symbol=run.symbol,
                from_ms=run.from_ms,
                to_ms=run.to_ms,
                comparator=run.comparator,
            )
            large_prints = await load_large_print_series(
                self._session_factory,
                settings=self._settings,
                tenant_id=run.tenant_id,
                symbol=run.symbol,
                from_ms=run.from_ms,
                to_ms=run.to_ms,
                comparator=run.comparator,
            )
            result = await evaluate_rule(
                client=client,
                settings=self._settings,
                tenant_id=run.tenant_id,
                symbol=run.symbol,
                interval=run.interval,
                from_ms=run.from_ms,
                to_ms=run.to_ms,
                comparator=run.comparator,
                threshold=run.threshold,
                window_seconds=run.window_seconds,
                cooldown_seconds=run.cooldown_seconds,
                expression=run.expression,
                symbol_b=run.symbol_b,
                liquidations=liquidations,
                imbalances=imbalances,
                large_prints=large_prints,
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


async def evaluate_rule(
    *,
    client: httpx.AsyncClient,
    settings: Settings,
    tenant_id: str,
    symbol: str,
    interval: str,
    from_ms: int,
    to_ms: int,
    comparator: str,
    threshold: float,
    window_seconds: int | None,
    cooldown_seconds: int,
    expression: dict[str, Any] | None,
    symbol_b: str | None,
    liquidations: list[LiquidationPoint] | None = None,
    imbalances: list[ImbalancePoint] | None = None,
    large_prints: list[LargePrintPoint] | None = None,
) -> dict[str, Any]:
    """Fetch a rule's series and replay it over the window.

    Shared by the queued backtest worker and the synchronous replay-trigger
    route so both evaluate a rule exactly the same way. Every candle read goes
    through query-service with the caller's tenant.
    """
    loaded = await load_rule_series(
        client=client,
        settings=settings,
        tenant_id=tenant_id,
        symbol=symbol,
        interval=interval,
        from_ms=from_ms,
        to_ms=to_ms,
        comparator=comparator,
        expression=expression,
        symbol_b=symbol_b,
        liquidations=liquidations,
        imbalances=imbalances,
        large_prints=large_prints,
    )
    return replay_loaded(
        loaded,
        comparator=comparator,
        threshold=threshold,
        window_seconds=window_seconds,
        cooldown_seconds=cooldown_seconds,
        interval=interval,
        settings=settings,
        symbol_b=symbol_b,
    )


async def load_rule_series(
    *,
    client: httpx.AsyncClient,
    settings: Settings,
    tenant_id: str,
    symbol: str,
    interval: str,
    from_ms: int,
    to_ms: int,
    comparator: str,
    expression: dict[str, Any] | None,
    symbol_b: str | None,
    liquidations: list[LiquidationPoint] | None = None,
    imbalances: list[ImbalancePoint] | None = None,
    large_prints: list[LargePrintPoint] | None = None,
) -> dict[str, Any]:
    """Fetch every series a rule reads over the window, exactly once.

    Returns the replay keyword arguments shared by the backtest worker, the
    synchronous replay route, and the optimizer, which fetches once and then
    slices the same data into its in-sample and out-of-sample windows instead
    of re-reading query-service for every combination.

    Close-based rules fetch only closes. Order-flow rules (delta divergence,
    absorption) fetch full bars with volume and the taker split, and pass them
    to the replay engine alongside the closes.
    """
    needs_orderflow = orderflow_required(comparator) or (
        expression is not None and expression_uses_orderflow(expression)
    )

    async def read(series_symbol: str) -> tuple[list[Any], list[Any] | None]:
        if needs_orderflow:
            bars = await fetch_bars(
                client,
                settings,
                tenant_id=tenant_id,
                symbol=series_symbol,
                interval=interval,
                from_ms=from_ms,
                to_ms=to_ms,
            )
            return [(bar.open_time_ms, bar.close) for bar in bars], bars
        closes = await fetch_closes(
            client,
            settings,
            tenant_id=tenant_id,
            symbol=series_symbol,
            interval=interval,
            from_ms=from_ms,
            to_ms=to_ms,
        )
        return closes, None

    series = None
    bar_series: dict[str, list[Any]] | None = None
    closes_b = None
    bars = None
    if expression is not None:
        # A composite run needs every series its tree reads.
        series = {}
        bar_series = {} if needs_orderflow else None
        for expr_symbol in expression_symbols(expression):
            expr_closes, expr_bars = await read(expr_symbol)
            series[expr_symbol] = expr_closes
            if bar_series is not None:
                bar_series[expr_symbol] = expr_bars or []
        closes = series.get(symbol) or []
        if bar_series is not None:
            bars = bar_series.get(symbol)
    else:
        closes, bars = await read(symbol)
        if symbol_b:
            # A flat spread rule replays against both legs over the same
            # range; alignment happens in the replay itself.
            closes_b, _ = await read(symbol_b)
    return {
        "closes": closes,
        "series": series,
        "closes_b": closes_b,
        "bars": bars,
        "bar_series": bar_series,
        "expression": expression,
        "liquidations": liquidations,
        "imbalances": imbalances,
        "large_prints": large_prints,
    }


async def load_liquidation_series(
    session_factory: SessionFactory,
    *,
    settings: Settings,
    tenant_id: str,
    symbol: str,
    from_ms: int,
    to_ms: int,
    comparator: str,
) -> list[LiquidationPoint] | None:
    """Load the forced orders a replay reads, or None when it reads none.

    Liquidation rules replay against the same stored feed the live engine
    evaluates, bounded like the in-memory window. Other rules return None so
    their replay payload is unchanged.
    """
    if comparator not in LIQUIDATION_COMPARATORS:
        return None
    return await load_range(
        session_factory,
        tenant_id=tenant_id,
        symbol=symbol,
        from_ms=from_ms,
        to_ms=to_ms,
        limit=settings.liquidation_history_maxlen,
    )


async def load_imbalance_series(
    session_factory: SessionFactory,
    *,
    settings: Settings,
    tenant_id: str,
    symbol: str,
    from_ms: int,
    to_ms: int,
    comparator: str,
) -> list[ImbalancePoint] | None:
    """Load the depth observations a replay reads, or None when it reads none.

    Book-imbalance rules replay against the same stored feed the live engine
    evaluates, bounded like the in-memory window. Other rules return None so
    their replay payload is unchanged.
    """
    if comparator not in BOOK_IMBALANCE_COMPARATORS:
        return None
    return await load_imbalance_range(
        session_factory,
        tenant_id=tenant_id,
        symbol=symbol,
        from_ms=from_ms,
        to_ms=to_ms,
        limit=settings.imbalance_history_maxlen,
    )


async def load_large_print_series(
    session_factory: SessionFactory,
    *,
    settings: Settings,
    tenant_id: str,
    symbol: str,
    from_ms: int,
    to_ms: int,
    comparator: str,
) -> list[LargePrintPoint] | None:
    """Load the large prints a replay reads, or None when it reads none.

    Large-print rules replay against the same stored feed the live engine
    evaluates, bounded like the in-memory window. Other rules return None so
    their replay payload is unchanged.
    """
    if comparator not in LARGE_PRINT_COMPARATORS:
        return None
    return await load_large_print_range(
        session_factory,
        tenant_id=tenant_id,
        symbol=symbol,
        from_ms=from_ms,
        to_ms=to_ms,
        limit=settings.large_print_history_maxlen,
    )


def _open_time(row: Any) -> int:
    if isinstance(row, tuple):
        return int(row[0])
    return int(row.open_time_ms)


def slice_loaded(
    loaded: dict[str, Any], *, from_ms: int, to_ms: int
) -> dict[str, Any]:
    """Keep only rows whose open time falls inside ``[from_ms, to_ms]``.

    Slicing by time rather than by count is what makes the walk-forward split
    honest: no bar can land on both sides, whatever the interval's gaps.
    """

    def keep(rows: list[Any]) -> list[Any]:
        return [row for row in rows if from_ms <= _open_time(row) <= to_ms]

    sliced = dict(loaded)
    for key in ("closes", "bars", "closes_b", "liquidations", "imbalances", "large_prints"):
        if sliced.get(key) is not None:
            sliced[key] = keep(sliced[key])
    for key in ("series", "bar_series"):
        if sliced.get(key) is not None:
            sliced[key] = {name: keep(rows) for name, rows in sliced[key].items()}
    return sliced


def replay_loaded(
    loaded: dict[str, Any],
    *,
    comparator: str,
    threshold: float,
    window_seconds: int | None,
    cooldown_seconds: int,
    interval: str,
    settings: Settings,
    symbol_b: str | None,
) -> dict[str, Any]:
    """Replay one parameter set over already-loaded series."""
    return run_backtest(
        comparator=comparator,
        threshold=threshold,
        window_seconds=window_seconds,
        cooldown_seconds=cooldown_seconds,
        interval=interval,
        history_maxlen=settings.price_history_maxlen,
        baseline_maxlen=settings.price_history_retention_maxlen,
        symbol_b=symbol_b,
        **loaded,
    )
