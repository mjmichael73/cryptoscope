"""Derivatives ingestion, storage, and reads.

The poller is the only writer of ``derivative_samples``: every cycle it polls
Binance's public USD-M futures endpoints for the symbols active funding rules
watch plus a configured default list, stores one sample per symbol, and hands
each sample to the alert engine so a funding rule fires through the same
trigger path candles use.

The data is exchange-level, not tenant-ingested: BTCUSDT funding is identical
for every tenant, so samples carry no tenant_id. The API still requires an
authenticated tenant before reading them.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Protocol

import httpx
from cryptoscope_shared.comparators import FUNDING_COMPARATORS
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.derivatives import (
    DerivativeSample,
    parse_long_short_ratio,
    parse_open_interest,
    parse_premium_index,
)
from app.infra.db import AlertRuleModel, DerivativeSampleModel

PREMIUM_PATH = "/fapi/v1/premiumIndex"
INTEREST_PATH = "/fapi/v1/openInterest"
LONG_SHORT_PATH = "/futures/data/globalLongShortAccountRatio"


async def _get_json(
    client: httpx.AsyncClient, path: str, params: dict[str, Any]
) -> Any:
    response = await client.get(path, params=params)
    response.raise_for_status()
    return response.json()


async def fetch_derivatives(
    client: httpx.AsyncClient,
    symbol: str,
    *,
    ts_ms: int,
    period: str = "5m",
) -> DerivativeSample:
    """Fetch one symbol's funding, open interest, and long/short ratio.

    Funding is required: it is what funding rules compare. The other two
    endpoints are best effort, so an outage there still leaves a usable sample.
    """
    clean = symbol.strip().upper()
    premium = await _get_json(client, PREMIUM_PATH, {"symbol": clean})
    rate, mark = parse_premium_index(premium)

    open_interest: float | None = None
    try:
        interest = await _get_json(client, INTEREST_PATH, {"symbol": clean})
        open_interest = parse_open_interest(interest)
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        pass

    long_short: float | None = None
    try:
        ratio = await _get_json(
            client, LONG_SHORT_PATH, {"symbol": clean, "period": period, "limit": 1}
        )
        long_short = parse_long_short_ratio(ratio)
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        pass

    return DerivativeSample(
        symbol=clean,
        ts_ms=ts_ms,
        funding_rate=rate,
        mark_price=mark,
        open_interest=open_interest,
        long_short_ratio=long_short,
    )


async def active_funding_symbols(session: AsyncSession) -> list[str]:
    """Symbols watched by an active funding rule, across tenants."""
    result = await session.execute(
        select(AlertRuleModel.symbol)
        .where(
            AlertRuleModel.comparator.in_(sorted(FUNDING_COMPARATORS)),
            AlertRuleModel.status == "active",
        )
        .distinct()
    )
    return sorted(str(row) for row in result.scalars().all())


async def save_sample(session: AsyncSession, sample: DerivativeSample) -> None:
    session.add(
        DerivativeSampleModel(
            symbol=sample.symbol,
            ts_millis=sample.ts_ms,
            funding_rate=sample.funding_rate,
            mark_price=sample.mark_price,
            open_interest=sample.open_interest,
            long_short_ratio=sample.long_short_ratio,
            source=sample.source,
        )
    )


async def list_samples(
    session: AsyncSession,
    symbol: str,
    limit: int,
    since_ms: int | None = None,
) -> list[DerivativeSampleModel]:
    """The newest ``limit`` samples for one symbol, oldest first for charting."""
    query = select(DerivativeSampleModel).where(DerivativeSampleModel.symbol == symbol)
    if since_ms is not None:
        query = query.where(DerivativeSampleModel.ts_millis >= since_ms)
    result = await session.execute(
        query.order_by(DerivativeSampleModel.ts_millis.desc()).limit(limit)
    )
    return list(reversed(result.scalars().all()))


async def latest_samples(
    session: AsyncSession, limit: int = 500
) -> list[DerivativeSample]:
    """The newest sample of every symbol, as domain objects.

    The ranking read only needs one row per symbol; keeping it in SQL avoids
    loading the whole history just to discard all but the newest row.
    """
    row_number = (
        func.row_number()
        .over(
            partition_by=DerivativeSampleModel.symbol,
            order_by=DerivativeSampleModel.ts_millis.desc(),
        )
        .label("rn")
    )
    ranked = select(
        DerivativeSampleModel.symbol,
        DerivativeSampleModel.ts_millis,
        DerivativeSampleModel.funding_rate,
        DerivativeSampleModel.mark_price,
        DerivativeSampleModel.open_interest,
        DerivativeSampleModel.long_short_ratio,
        DerivativeSampleModel.source,
        row_number,
    ).subquery()
    statement = (
        select(ranked)
        .where(ranked.c.rn == 1)
        .order_by(ranked.c.symbol)
        .limit(limit)
    )
    result = await session.execute(statement)
    return [
        DerivativeSample(
            symbol=str(row.symbol),
            ts_ms=int(row.ts_millis),
            funding_rate=float(row.funding_rate),
            mark_price=row.mark_price,
            open_interest=row.open_interest,
            long_short_ratio=row.long_short_ratio,
            source=str(row.source),
        )
        for row in result.all()
    ]


class FundingEngine(Protocol):
    async def evaluate_funding(self, sample: DerivativeSample) -> None: ...


class DerivativePoller:
    """Polls derivatives metrics and feeds funding rules on a fixed cadence."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        engine: FundingEngine,
        symbols: list[str],
        logger: Any,
        base_url: str = "https://fapi.binance.com",
        interval_seconds: float = 60.0,
        client: httpx.AsyncClient | None = None,
        now_ms: Any = None,
    ) -> None:
        self._session_factory = session_factory
        self._engine = engine
        self._symbols = [symbol.strip().upper() for symbol in symbols if symbol.strip()]
        self._logger = logger
        self._base_url = base_url
        self._interval = interval_seconds
        # An injected client is owned by the caller (tests); run() opens and
        # closes its own otherwise.
        self._client = client
        self._now_ms = now_ms or (lambda: int(time.time() * 1000))

    async def run(self) -> None:
        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(
            base_url=self._base_url, timeout=10.0
        )
        try:
            while True:
                try:
                    await self.poll_once(client)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    self._logger.exception("derivatives poll cycle failed")
                await asyncio.sleep(self._interval)
        finally:
            if owns_client:
                await client.aclose()

    async def poll_once(self, client: httpx.AsyncClient | None = None) -> int:
        """One poll cycle: fetch, store, and evaluate every target symbol.

        Returns the number of samples stored. A symbol whose fetch fails is
        logged and skipped so one bad symbol cannot stop the cycle.
        """
        http_client = client or self._client
        if http_client is None:
            raise RuntimeError("no HTTP client for the derivatives poll")

        async with self._session_factory() as session:
            rule_symbols = await active_funding_symbols(session)
        targets = sorted(set(rule_symbols) | set(self._symbols))

        stored = 0
        for symbol in targets:
            try:
                sample = await fetch_derivatives(
                    http_client, symbol, ts_ms=self._now_ms()
                )
            except Exception:  # noqa: BLE001 — the poller must survive any fetch failure
                self._logger.warning(f"derivatives fetch failed for {symbol}")
                continue
            async with self._session_factory() as session:
                await save_sample(session, sample)
                await session.commit()
            await self._engine.evaluate_funding(sample)
            stored += 1
        return stored
