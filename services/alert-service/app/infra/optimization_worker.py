"""Asynchronous walk-forward optimization worker.

The HTTP request only validates and queues a run. This worker loads the rule's
series once, replays every grid combination over the in-sample and
out-of-sample windows, and records the ranked result so the UI can poll.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain import optimizer, strategy_optimizer
from app.domain.strategy import simulate
from app.infra.backfill import fetch_closes
from app.infra.backtest_worker import (
    load_imbalance_series,
    load_large_print_series,
    load_liquidation_series,
    load_rule_series,
    replay_loaded,
    slice_loaded,
)
from app.infra.db import OptimizationRunModel
from app.infra.optimization_store import (
    claim_next_run,
    fail_stale_runs,
    mark_failed,
    mark_succeeded,
)
from app.settings import Settings

# A run older than this lost its worker. It comfortably exceeds a bounded fetch
# plus the capped sweep, so a rolling restart does not fail an in-flight run.
STALE_RUN_SECONDS = 15 * 60

SessionFactory = async_sessionmaker[AsyncSession]


class OptimizationWorker:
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
                self._logger.warning("marked stale optimization runs as failed", count=count)
        except Exception:
            self._logger.exception("could not reconcile stale optimization runs")

    async def process_once(self, client: httpx.AsyncClient) -> bool:
        run = await claim_next_run(self._session_factory)
        if run is None:
            return False
        await self._execute(run, client)
        return True

    async def _execute(
        self, run: OptimizationRunModel, client: httpx.AsyncClient
    ) -> None:
        try:
            if run.kind == "strategy":
                result = await optimize_strategy(
                    client=client, settings=self._settings, run=run
                )
            else:
                result = await optimize_rule(
                    client=client,
                    settings=self._settings,
                    run=run,
                    session_factory=self._session_factory,
                )
            await mark_succeeded(
                self._session_factory,
                run_id=run.id,
                combinations=result["combinations"],
                completed=result["completed"],
                best=result["best"],
                result=result,
            )
            self._logger.info(
                "optimization run succeeded",
                run_id=run.id,
                rule_id=run.rule_id,
                combinations=result["combinations"],
            )
        except Exception as exc:
            self._logger.exception("optimization run failed", run_id=run.id)
            try:
                await mark_failed(self._session_factory, run_id=run.id, error=str(exc))
            except Exception:
                self._logger.exception(
                    "could not mark optimization run failed", run_id=run.id
                )


async def optimize_rule(
    *,
    client: httpx.AsyncClient,
    settings: Settings,
    run: OptimizationRunModel,
    session_factory: SessionFactory,
) -> dict[str, Any]:
    """Replay one run's grid over both splits and rank the outcomes.

    The rule's series are read once for the whole range and sliced by open
    time, so the sweep costs one query-service read per series instead of two
    per combination. Each split is replayed independently; the out-of-sample
    replay warms up from the split boundary, which the stored result states so
    early out-of-sample triggers are read as conservative, not missing.
    """
    grid = run.grid or {}
    combinations = optimizer.expand_grid(
        base_threshold=run.threshold,
        base_window=run.window_seconds,
        thresholds=[float(value) for value in grid.get("thresholds") or []],
        windows=[int(value) for value in grid.get("windows") or []],
    )
    boundary_ms = optimizer.split_boundary(
        from_ms=run.from_ms, to_ms=run.to_ms, train_fraction=run.train_fraction
    )
    loaded = await load_rule_series(
        client=client,
        settings=settings,
        tenant_id=run.tenant_id,
        symbol=run.symbol,
        interval=run.interval,
        from_ms=run.from_ms,
        to_ms=run.to_ms,
        comparator=run.comparator,
        expression=run.expression,
        symbol_b=run.symbol_b,
        liquidations=await load_liquidation_series(
            session_factory,
            settings=settings,
            tenant_id=run.tenant_id,
            symbol=run.symbol,
            from_ms=run.from_ms,
            to_ms=run.to_ms,
            comparator=run.comparator,
        ),
        imbalances=await load_imbalance_series(
            session_factory,
            settings=settings,
            tenant_id=run.tenant_id,
            symbol=run.symbol,
            from_ms=run.from_ms,
            to_ms=run.to_ms,
            comparator=run.comparator,
        ),
        large_prints=await load_large_print_series(
            session_factory,
            settings=settings,
            tenant_id=run.tenant_id,
            symbol=run.symbol,
            from_ms=run.from_ms,
            to_ms=run.to_ms,
            comparator=run.comparator,
        ),
    )

    rows = []
    for combination in combinations:
        train_result = replay_loaded(
            slice_loaded(loaded, from_ms=run.from_ms, to_ms=boundary_ms - 1),
            comparator=run.comparator,
            threshold=combination.threshold,
            window_seconds=combination.window_seconds,
            cooldown_seconds=run.cooldown_seconds,
            interval=run.interval,
            settings=settings,
            symbol_b=run.symbol_b,
        )
        test_result = replay_loaded(
            slice_loaded(loaded, from_ms=boundary_ms, to_ms=run.to_ms),
            comparator=run.comparator,
            threshold=combination.threshold,
            window_seconds=combination.window_seconds,
            cooldown_seconds=run.cooldown_seconds,
            interval=run.interval,
            settings=settings,
            symbol_b=run.symbol_b,
        )
        rows.append(
            optimizer.summarize(
                combination, train_result=train_result, test_result=test_result
            )
        )

    ranked = optimizer.rank(rows)
    return {
        "train_fraction": run.train_fraction,
        "split_ms": boundary_ms,
        "combinations": len(combinations),
        "completed": len(rows),
        "best": asdict(ranked[0]) if ranked else None,
        "rows": [asdict(row) for row in ranked],
    }


async def optimize_strategy(
    *,
    client: httpx.AsyncClient,
    settings: Settings,
    run: OptimizationRunModel,
) -> dict[str, Any]:
    """Simulate one run's grid over both splits and rank the outcomes.

    The closes are read once for the whole window and split by open time, so
    the sweep costs one query-service read instead of two per combination.
    The out-of-sample half starts flat at the boundary: early test trades are
    read as conservative, not missing.
    """
    snapshot = run.strategy_snapshot or {}
    entry_tree = snapshot.get("entry_expression") or {}
    exit_tree = snapshot.get("exit_expression") or {}
    position_size = float(snapshot.get("position_size") or 1.0)
    grid = run.grid or {}
    combinations = strategy_optimizer.expand_grid(
        base_entry=strategy_optimizer.first_threshold(entry_tree),
        base_exit=strategy_optimizer.first_threshold(exit_tree),
        entry_thresholds=[float(value) for value in grid.get("entry_thresholds") or []],
        exit_thresholds=[float(value) for value in grid.get("exit_thresholds") or []],
    )
    boundary_ms = optimizer.split_boundary(
        from_ms=run.from_ms, to_ms=run.to_ms, train_fraction=run.train_fraction
    )
    closes = await fetch_closes(
        client,
        settings,
        tenant_id=run.tenant_id,
        symbol=run.symbol,
        interval=run.interval,
        from_ms=run.from_ms,
        to_ms=run.to_ms,
    )
    train = [row for row in closes if row[0] < boundary_ms]
    test = [row for row in closes if row[0] >= boundary_ms]

    rows: list[strategy_optimizer.CombinationResult] = []
    for combination in combinations:
        entry = strategy_optimizer.with_threshold(
            entry_tree, combination.entry_threshold
        )
        exit_ = strategy_optimizer.with_threshold(exit_tree, combination.exit_threshold)
        rows.append(
            strategy_optimizer.summarize(
                combination,
                train_result=simulate(
                    train,
                    entry,
                    exit_,
                    symbol=run.symbol,
                    position_size=position_size,
                ),
                test_result=simulate(
                    test,
                    entry,
                    exit_,
                    symbol=run.symbol,
                    position_size=position_size,
                ),
            )
        )

    ranked = strategy_optimizer.rank(rows)
    return {
        "kind": "strategy",
        "strategy_id": run.strategy_id,
        "train_fraction": run.train_fraction,
        "boundary_ms": boundary_ms,
        "combinations": len(combinations),
        "completed": len(rows),
        "best": asdict(ranked[0]) if ranked else None,
        "rows": [asdict(row) for row in ranked],
        "note": (
            "In-sample and out-of-sample are simulated independently; the "
            "out-of-sample half starts flat at the split boundary."
        ),
    }
