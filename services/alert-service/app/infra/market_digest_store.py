"""Scheduled market digests and their stored reports.

The worker is the only writer of ``market_digest_reports``. Every cycle it
reads the tenants that opted in, checks that the configured local hour is due
and that today's report does not exist yet, gathers movers from the screener
read, marks the tenant's open portfolio positions, counts recent triggers,
renders the summary, stores it, and hands it to the notification channels.

A failed delivery keeps the stored report: the API can still serve it. The
digest is a summary, so a slow or unavailable screener does not abort the rest -
it logs and falls back to an empty mover list.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.market_digest import (
    is_due,
    movers_from_screener,
    portfolio_pnl,
    render_summary,
)
from app.infra.db import (
    AlertTriggerModel,
    MarketDigestReportModel,
    MarketDigestSettingsModel,
    PortfolioPositionReadModel,
    WatchlistReadModel,
)

# The stored summary is text; a year of guard keeps one row small even if a
# future renderer grows sections.
MAX_REPORT_CHARS = 200_000

ReportStore = Callable[[MarketDigestReportModel], Awaitable[None]]
Deliver = Callable[[str, str], Awaitable[bool]]


async def get_settings(
    session_factory: async_sessionmaker[AsyncSession], tenant_id: str
) -> MarketDigestSettingsModel | None:
    async with session_factory() as session:
        result = await session.execute(
            select(MarketDigestSettingsModel).where(
                MarketDigestSettingsModel.tenant_id == tenant_id
            )
        )
        return result.scalar_one_or_none()


async def save_settings(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: str,
    *,
    enabled: bool,
    hour: int,
) -> MarketDigestSettingsModel:
    """Upsert one tenant's schedule; the digest is opt-in until this is called."""
    async with session_factory() as session:
        result = await session.execute(
            select(MarketDigestSettingsModel).where(
                MarketDigestSettingsModel.tenant_id == tenant_id
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            row = MarketDigestSettingsModel(
                tenant_id=tenant_id, enabled=enabled, hour=hour
            )
            session.add(row)
        else:
            row.enabled = enabled
            row.hour = hour
        await session.commit()
    return row


async def list_reports(
    session_factory: async_sessionmaker[AsyncSession], tenant_id: str, limit: int = 30
) -> list[MarketDigestReportModel]:
    async with session_factory() as session:
        result = await session.execute(
            select(MarketDigestReportModel)
            .where(MarketDigestReportModel.tenant_id == tenant_id)
            .order_by(MarketDigestReportModel.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def get_report(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: str,
    report_id: str,
) -> MarketDigestReportModel | None:
    async with session_factory() as session:
        result = await session.execute(
            select(MarketDigestReportModel).where(
                MarketDigestReportModel.id == report_id,
                MarketDigestReportModel.tenant_id == tenant_id,
            )
        )
        return result.scalar_one_or_none()


class MarketDigestWorker:
    """Generates one market digest per tenant per configured local day."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        query_client: httpx.AsyncClient,
        logger: Any,
        timezone: str = "UTC",
        internal_token: str = "",
        interval_seconds: float = 60.0,
        deliver: Deliver | None = None,
        store_report: ReportStore | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._client = query_client
        self._logger = logger
        self._timezone = timezone
        self._internal_token = internal_token
        self._interval = interval_seconds
        self._deliver = deliver
        self._store_report = store_report or self._persist_report

    async def run(self) -> None:
        while True:
            try:
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                self._logger.exception("market digest cycle failed")
            await asyncio.sleep(self._interval)

    async def poll_once(self, now: datetime | None = None) -> int:
        """One scheduling pass; returns how many digests were generated.

        A tenant is due when its row is enabled, the configured local hour
        matches, and no report exists for that local date yet.
        """
        now = now or datetime.now(UTC)
        async with self._session_factory() as session:
            settings_rows = list(
                (
                    await session.execute(select(MarketDigestSettingsModel))
                )
                .scalars()
                .all()
            )

        generated = 0
        for row in settings_rows:
            if not row.enabled:
                continue
            async with self._session_factory() as session:
                last_date = (
                    await session.execute(
                        select(MarketDigestReportModel.digest_date)
                        .where(MarketDigestReportModel.tenant_id == row.tenant_id)
                        .order_by(MarketDigestReportModel.digest_date.desc())
                        .limit(1)
                    )
                ).scalar_one_or_none()
            if not is_due(
                enabled=row.enabled,
                hour=row.hour,
                timezone=self._timezone,
                now=now,
                last_date=last_date,
            ):
                continue

            digest_date = now.astimezone(ZoneInfo(self._timezone)).date().isoformat()
            summary = await self._gather(row.tenant_id, digest_date)
            delivered = (
                await self._deliver(row.tenant_id, summary)
                if self._deliver is not None
                else False
            )
            report = MarketDigestReportModel(
                id=str(uuid.uuid4()),
                tenant_id=row.tenant_id,
                digest_date=digest_date,
                content=summary[:MAX_REPORT_CHARS],
                status="sent" if delivered else "failed",
            )
            await self._store_report(report)
            generated += 1
        return generated

    async def _gather(self, tenant_id: str, digest_date: str) -> str:
        async with self._session_factory() as session:
            watchlists = list(
                (
                    await session.execute(
                        select(WatchlistReadModel).where(
                            WatchlistReadModel.tenant_id == tenant_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            positions = list(
                (
                    await session.execute(
                        select(PortfolioPositionReadModel).where(
                            PortfolioPositionReadModel.tenant_id == tenant_id,
                            PortfolioPositionReadModel.closed_at.is_(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
            since = datetime.now(UTC) - timedelta(hours=24)
            triggers = int(
                (
                    await session.execute(
                        select(func.count())
                        .select_from(AlertTriggerModel)
                        .where(
                            AlertTriggerModel.tenant_id == tenant_id,
                            AlertTriggerModel.triggered_at >= since,
                        )
                    )
                ).scalar()
                or 0
            )

        rows: list[dict[str, Any]] = []
        try:
            headers = {"X-Tenant-Id": tenant_id}
            if self._internal_token:
                headers["X-Internal-Auth"] = self._internal_token
            response = await self._client.get(
                "/v1/screener",
                params={"interval": "1h", "days": 2},
                headers=headers,
            )
            response.raise_for_status()
            rows = list(response.json().get("rows", []))
        except (httpx.HTTPError, ValueError):
            self._logger.warning("market digest could not read the screener")

        prices = {
            str(row["symbol"]): float(row["close"])
            for row in rows
            if row.get("close") is not None
        }
        watchlist_symbols = {
            symbol for watchlist in watchlists for symbol in (watchlist.symbols or [])
        }
        return render_summary(
            digest_date=digest_date,
            movers_=movers_from_screener(rows),
            portfolio=portfolio_pnl(positions, prices),
            trigger_count=triggers,
            watchlist_size=len(watchlist_symbols),
        )

    async def _persist_report(self, report: MarketDigestReportModel) -> None:
        async with self._session_factory() as session:
            session.add(report)
            await session.commit()
