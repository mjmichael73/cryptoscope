"""Copilot usage analytics: pure aggregation, service scoping, and route."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from httpx import AsyncClient

from app.domain import usage
from app.domain.errors import ValidationError
from app.domain.models import LlmUsage
from app.domain.service import CommandService
from tests.conftest import TENANT_ID

OTHER_TENANT = "22222222-2222-2222-2222-222222222222"
HEADERS = {"X-Tenant-Id": TENANT_ID, "X-Tenant-Slug": "test"}


class TestUsageBuild:
    def test_zero_fills_the_window_and_sums_totals(self) -> None:
        today = date(2027, 1, 1)
        rows = [
            SimpleNamespace(day=today, tokens=100, cost_usd=0.5),
            SimpleNamespace(day=today - timedelta(days=2), tokens=50, cost_usd=0.25),
        ]
        report = usage.build(
            rows, days=5, today=today, token_limit=1000, cost_limit_usd=10.0
        )

        assert report.days == 5
        assert report.start_day == today - timedelta(days=4)
        assert report.end_day == today
        assert [day.day for day in report.daily] == [
            today - timedelta(days=4 - i) for i in range(5)
        ]
        assert report.daily[-1].tokens == 100
        assert report.daily[-3].tokens == 50
        assert report.total_tokens == 150
        assert report.total_cost_usd == pytest.approx(0.75)
        assert report.active_days == 2
        assert report.today_tokens == 100
        assert report.today_cost_usd == pytest.approx(0.5)
        # Budget remaining is measured against TODAY's usage.
        assert report.tokens_remaining == 900
        assert report.cost_remaining_usd == pytest.approx(9.5)

    def test_rows_outside_the_window_are_ignored(self) -> None:
        today = date(2027, 1, 10)
        rows = [
            SimpleNamespace(day=today - timedelta(days=40), tokens=999, cost_usd=9),
            SimpleNamespace(day=today, tokens=7, cost_usd=0.01),
        ]
        report = usage.build(rows, days=7, today=today)
        assert report.total_tokens == 7
        assert len(report.daily) == 7

    def test_disabled_budget_reports_no_remaining(self) -> None:
        today = date(2027, 1, 1)
        report = usage.build([], days=7, today=today, token_limit=0, cost_limit_usd=0)
        assert report.tokens_remaining is None
        assert report.cost_remaining_usd is None
        assert report.total_tokens == 0
        assert report.active_days == 0


class TestUsageService:
    async def test_aggregates_only_the_callers_ledger(self, repo, publisher) -> None:
        today = datetime.now(UTC).date()
        repo.llm_usage[(TENANT_ID, today)] = LlmUsage(
            tenant_id=TENANT_ID, day=today, tokens=500, cost_usd=0.01
        )
        repo.llm_usage[(TENANT_ID, today - timedelta(days=1))] = LlmUsage(
            tenant_id=TENANT_ID, day=today - timedelta(days=1), tokens=30, cost_usd=0.001
        )
        repo.llm_usage[(OTHER_TENANT, today)] = LlmUsage(
            tenant_id=OTHER_TENANT, day=today, tokens=999_999, cost_usd=99
        )

        report = await CommandService(repo, publisher).copilot_usage(
            TENANT_ID, 7, token_limit=1000, cost_limit_usd=2.0
        )

        assert report.total_tokens == 530
        assert report.today_tokens == 500
        assert report.tokens_remaining == 500
        assert report.active_days == 2
        assert len(report.daily) == 7

    async def test_days_are_bounded(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        with pytest.raises(ValidationError):
            await service.copilot_usage(TENANT_ID, 0)
        with pytest.raises(ValidationError):
            await service.copilot_usage(TENANT_ID, 91)


class TestUsageRoutes:
    async def test_route_returns_the_callers_usage(self, client: AsyncClient, app) -> None:
        today = datetime.now(UTC).date()
        async with app.state.session_factory() as session:
            session.add_all(
                [
                    LlmUsage(tenant_id=TENANT_ID, day=today, tokens=1234, cost_usd=0.01234),
                    LlmUsage(
                        tenant_id=TENANT_ID,
                        day=today - timedelta(days=1),
                        tokens=100,
                        cost_usd=0.0002,
                    ),
                    LlmUsage(tenant_id=OTHER_TENANT, day=today, tokens=999_999, cost_usd=99),
                ]
            )
            await session.commit()

        response = await client.get("/v1/copilot/usage?days=7", headers=HEADERS)

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["days"] == 7
        assert len(body["daily"]) == 7
        assert body["total_tokens"] == 1334
        assert body["today_tokens"] == 1234
        assert body["active_days"] == 2
        # The other tenant's row never contributes.
        assert body["total_tokens"] < 999_999
        # Default Settings() budgets.
        assert body["token_limit"] == 200_000
        assert body["tokens_remaining"] == 200_000 - 1234

    async def test_route_rejects_out_of_range_days(self, client: AsyncClient) -> None:
        response = await client.get("/v1/copilot/usage?days=999", headers=HEADERS)
        assert response.status_code == 422
