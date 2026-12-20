"""Alert-rule paper actions: validation, tenant scoping, and the route."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.domain.commands import CreateAlertRule, CreatePaperPortfolio, CreateStrategy
from app.domain.errors import NotFoundError, ValidationError
from app.domain.service import CommandService
from tests.conftest import TENANT_ID

TENANT = TENANT_ID
OTHER_TENANT = "22222222-2222-2222-2222-222222222222"
HEADERS = {"X-Tenant-Id": TENANT, "X-Tenant-Slug": "test"}

CONDITION = {
    "type": "condition",
    "symbol": "BTCUSDT",
    "comparator": "above",
    "threshold": 100.0,
}


async def _paper_portfolio(repo, publisher, tenant: str = TENANT) -> str:
    service = CommandService(repo, publisher)
    strategy_id = await service.create_strategy(
        CreateStrategy(
            tenant_id=tenant,
            idempotency_key=f"strategy-{tenant}",
            name=f"Base {tenant}",
            symbol="BTCUSDT",
            interval="1m",
            entry_expression=CONDITION,
            exit_expression={**CONDITION, "comparator": "below", "threshold": 90.0},
            position_size=0.5,
        )
    )
    return await service.create_paper_portfolio(
        CreatePaperPortfolio(
            tenant_id=tenant,
            idempotency_key=f"paper-{tenant}",
            strategy_id=strategy_id,
        )
    )


def rule_command(
    portfolio_id: str | None, action: str | None = "buy", **overrides: object
) -> CreateAlertRule:
    values: dict[str, object] = {
        "tenant_id": TENANT,
        "idempotency_key": "rule-action",
        "symbol": "BTCUSDT",
        "comparator": "above",
        "threshold": 100.0,
        "paper_action": action,
        "paper_portfolio_id": portfolio_id,
    }
    values.update(overrides)
    return CreateAlertRule(**values)  # type: ignore[arg-type]


class TestRulePaperActionService:
    async def test_action_is_persisted_on_the_rule(self, repo, publisher) -> None:
        portfolio_id = await _paper_portfolio(repo, publisher)
        service = CommandService(repo, publisher)

        rule_id = await service.create_alert_rule(rule_command(portfolio_id, "sell"))

        rule = repo.alert_rules[rule_id]
        assert rule.paper_action == "sell"
        assert rule.paper_portfolio_id == portfolio_id

    async def test_rule_without_action_stays_plain(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)

        rule_id = await service.create_alert_rule(rule_command(None, None))

        rule = repo.alert_rules[rule_id]
        assert rule.paper_action is None
        assert rule.paper_portfolio_id is None

    async def test_unknown_portfolio_is_not_found(self, repo, publisher) -> None:
        with pytest.raises(NotFoundError, match="paper portfolio"):
            await CommandService(repo, publisher).create_alert_rule(
                rule_command("missing-portfolio")
            )

    async def test_another_tenants_portfolio_is_not_found(
        self, repo, publisher
    ) -> None:
        foreign = await _paper_portfolio(repo, publisher, OTHER_TENANT)

        with pytest.raises(NotFoundError, match="paper portfolio"):
            await CommandService(repo, publisher).create_alert_rule(
                rule_command(foreign)
            )

    @pytest.mark.parametrize(
        ("portfolio_id", "action", "message"),
        [
            (None, "buy", "requires a paper_portfolio_id"),
            ("some-portfolio", "hold", "must be buy or sell"),
            ("some-portfolio", None, "must be buy or sell"),
        ],
    )
    async def test_action_shape_is_validated(
        self,
        repo,
        publisher,
        portfolio_id: str | None,
        action: str | None,
        message: str,
    ) -> None:
        with pytest.raises(ValidationError, match=message):
            await CommandService(repo, publisher).create_alert_rule(
                rule_command(portfolio_id, action)
            )


class TestRulePaperActionRoutes:
    async def _portfolio(self, client: AsyncClient) -> str:
        strategy = await client.post(
            "/v1/strategies",
            headers={**HEADERS, "Idempotency-Key": "action-strategy"},
            json={
                "name": "Action base",
                "symbol": "BTCUSDT",
                "entry_expression": CONDITION,
                "exit_expression": {
                    **CONDITION,
                    "comparator": "below",
                    "threshold": 90.0,
                },
            },
        )
        portfolio = await client.post(
            "/v1/paper-portfolios",
            headers={**HEADERS, "Idempotency-Key": "action-paper"},
            json={"strategy_id": strategy.json()["id"]},
        )
        return portfolio.json()["id"]

    async def test_create_rule_with_action(self, client: AsyncClient) -> None:
        portfolio_id = await self._portfolio(client)

        response = await client.post(
            "/v1/alert-rules",
            headers={**HEADERS, "Idempotency-Key": "action-rule"},
            json={
                "symbol": "BTCUSDT",
                "comparator": "above",
                "threshold": 100.0,
                "paper_action": "buy",
                "paper_portfolio_id": portfolio_id,
            },
        )

        assert response.status_code == 201
        assert response.json()["id"]

    async def test_create_rule_rejects_foreign_portfolio(
        self, client: AsyncClient
    ) -> None:
        response = await client.post(
            "/v1/alert-rules",
            headers={**HEADERS, "Idempotency-Key": "foreign-action"},
            json={
                "symbol": "BTCUSDT",
                "comparator": "above",
                "threshold": 100.0,
                "paper_action": "buy",
                "paper_portfolio_id": "missing-portfolio",
            },
        )

        assert response.status_code == 404

    async def test_create_rule_rejects_unknown_action(
        self, client: AsyncClient
    ) -> None:
        portfolio_id = await self._portfolio(client)

        response = await client.post(
            "/v1/alert-rules",
            headers={**HEADERS, "Idempotency-Key": "bad-action"},
            json={
                "symbol": "BTCUSDT",
                "comparator": "above",
                "threshold": 100.0,
                "paper_action": "hold",
                "paper_portfolio_id": portfolio_id,
            },
        )

        assert response.status_code == 422
