"""Paper-trading portfolio lifecycle: service rules and routes."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.domain.commands import CreatePaperPortfolio, CreateStrategy
from app.domain.errors import NotFoundError, ValidationError
from app.domain.service import CommandService
from tests.conftest import TENANT_ID

TENANT = TENANT_ID
OTHER_TENANT = "22222222-2222-2222-2222-222222222222"
HEADERS = {"X-Tenant-Id": TENANT, "X-Tenant-Slug": "test"}


def _strategy_command(**overrides: object) -> CreateStrategy:
    condition = {
        "type": "condition",
        "symbol": "BTCUSDT",
        "comparator": "above",
        "threshold": 100.0,
    }
    values: dict[str, object] = {
        "tenant_id": TENANT,
        "idempotency_key": "paper-strategy",
        "name": "Paper base",
        "symbol": "BTCUSDT",
        "interval": "1m",
        "entry_expression": condition,
        "exit_expression": {**condition, "comparator": "below", "threshold": 90.0},
        "position_size": 0.5,
    }
    values.update(overrides)
    return CreateStrategy(**values)  # type: ignore[arg-type]


async def _seed_strategy(repo, publisher) -> str:
    return await CommandService(repo, publisher).create_strategy(_strategy_command())


class TestPaperPortfolioService:
    async def test_create_copies_the_strategy(self, repo, publisher) -> None:
        strategy_id = await _seed_strategy(repo, publisher)
        service = CommandService(repo, publisher)

        portfolio_id = await service.create_paper_portfolio(
            CreatePaperPortfolio(
                tenant_id=TENANT,
                idempotency_key="paper-key",
                strategy_id=strategy_id,
                initial_equity=5_000.0,
            )
        )

        portfolio = repo.paper_portfolios[portfolio_id]
        assert portfolio.symbol == "BTCUSDT"
        assert portfolio.interval == "1m"
        assert portfolio.position_size == 0.5
        assert portfolio.cash == 5_000.0
        assert portfolio.initial_equity == 5_000.0
        assert portfolio.status == "active"

    async def test_create_keeps_the_protective_brackets(self, repo, publisher) -> None:
        strategy_id = await _seed_strategy(repo, publisher)

        portfolio_id = await CommandService(repo, publisher).create_paper_portfolio(
            CreatePaperPortfolio(
                tenant_id=TENANT,
                idempotency_key="paper-key",
                strategy_id=strategy_id,
                stop_loss_pct=2.0,
                take_profit_pct=5.0,
                trailing_stop_pct=3.0,
            )
        )

        portfolio = repo.paper_portfolios[portfolio_id]
        assert portfolio.stop_loss_pct == 2.0
        assert portfolio.take_profit_pct == 5.0
        assert portfolio.trailing_stop_pct == 3.0

    async def test_rejects_an_out_of_range_bracket(self, repo, publisher) -> None:
        strategy_id = await _seed_strategy(repo, publisher)
        with pytest.raises(ValidationError, match="stop_loss_pct"):
            await CommandService(repo, publisher).create_paper_portfolio(
                CreatePaperPortfolio(
                    tenant_id=TENANT,
                    idempotency_key="paper-key",
                    strategy_id=strategy_id,
                    stop_loss_pct=150.0,
                )
            )

    async def test_create_keeps_the_cost_model(self, repo, publisher) -> None:
        strategy_id = await _seed_strategy(repo, publisher)

        portfolio_id = await CommandService(repo, publisher).create_paper_portfolio(
            CreatePaperPortfolio(
                tenant_id=TENANT,
                idempotency_key="paper-key",
                strategy_id=strategy_id,
                fee_bps=5.0,
                slippage_bps=2.0,
            )
        )

        portfolio = repo.paper_portfolios[portfolio_id]
        assert portfolio.fee_bps == 5.0
        assert portfolio.slippage_bps == 2.0

    async def test_rejects_out_of_range_costs(self, repo, publisher) -> None:
        strategy_id = await _seed_strategy(repo, publisher)
        with pytest.raises(ValidationError, match="fee_bps"):
            await CommandService(repo, publisher).create_paper_portfolio(
                CreatePaperPortfolio(
                    tenant_id=TENANT,
                    idempotency_key="paper-key",
                    strategy_id=strategy_id,
                    fee_bps=2_000.0,
                )
            )

    async def test_create_is_idempotent(self, repo, publisher) -> None:
        strategy_id = await _seed_strategy(repo, publisher)
        service = CommandService(repo, publisher)
        command = CreatePaperPortfolio(
            tenant_id=TENANT,
            idempotency_key="paper-key",
            strategy_id=strategy_id,
        )

        first = await service.create_paper_portfolio(command)
        second = await service.create_paper_portfolio(command)

        assert first == second
        assert len(repo.paper_portfolios) == 1

    async def test_rejects_a_non_positive_equity(self, repo, publisher) -> None:
        strategy_id = await _seed_strategy(repo, publisher)
        with pytest.raises(ValidationError, match="initial_equity"):
            await CommandService(repo, publisher).create_paper_portfolio(
                CreatePaperPortfolio(
                    tenant_id=TENANT,
                    idempotency_key="paper-key",
                    strategy_id=strategy_id,
                    initial_equity=0.0,
                )
            )

    async def test_unknown_or_foreign_strategy_is_not_found(self, repo, publisher) -> None:
        strategy_id = await _seed_strategy(repo, publisher)
        service = CommandService(repo, publisher)

        with pytest.raises(NotFoundError):
            await service.create_paper_portfolio(
                CreatePaperPortfolio(
                    tenant_id=OTHER_TENANT,
                    idempotency_key="other-key",
                    strategy_id=strategy_id,
                )
            )

    async def test_stop_marks_the_portfolio(self, repo, publisher) -> None:
        strategy_id = await _seed_strategy(repo, publisher)
        service = CommandService(repo, publisher)
        portfolio_id = await service.create_paper_portfolio(
            CreatePaperPortfolio(
                tenant_id=TENANT,
                idempotency_key="paper-key",
                strategy_id=strategy_id,
            )
        )

        stopped = await service.stop_paper_portfolio(TENANT, portfolio_id)

        assert stopped.status == "stopped"
        with pytest.raises(NotFoundError):
            await service.stop_paper_portfolio(OTHER_TENANT, portfolio_id)


class TestPaperPortfolioRoutes:
    async def test_create_and_stop(self, client: AsyncClient) -> None:
        created_strategy = await client.post(
            "/v1/strategies",
            headers={**HEADERS, "Idempotency-Key": "route-strategy"},
            json={
                "name": "Route paper",
                "symbol": "BTCUSDT",
                "entry_expression": {
                    "type": "condition",
                    "symbol": "BTCUSDT",
                    "comparator": "above",
                    "threshold": 100.0,
                },
                "exit_expression": {
                    "type": "condition",
                    "symbol": "BTCUSDT",
                    "comparator": "below",
                    "threshold": 90.0,
                },
            },
        )
        strategy_id = created_strategy.json()["id"]

        headers = {**HEADERS, "Idempotency-Key": "route-paper"}
        payload = {
            "strategy_id": strategy_id,
            "initial_equity": 2500.0,
            "fee_bps": 12.5,
            "slippage_bps": 3.0,
        }
        first = await client.post("/v1/paper-portfolios", headers=headers, json=payload)
        second = await client.post("/v1/paper-portfolios", headers=headers, json=payload)
        assert first.status_code == second.status_code == 201
        portfolio_id = first.json()["id"]
        assert second.json()["id"] == portfolio_id

        stopped = await client.post(
            f"/v1/paper-portfolios/{portfolio_id}/stop", headers=HEADERS
        )
        assert stopped.status_code == 200
        assert stopped.json()["status"] == "stopped"
        assert stopped.json()["fee_bps"] == 12.5
        assert stopped.json()["slippage_bps"] == 3.0

    async def test_requires_a_tenant_and_key(self, client: AsyncClient) -> None:
        payload = {"strategy_id": "missing"}
        assert (
            await client.post("/v1/paper-portfolios", json=payload)
        ).status_code == 401
        assert (
            await client.post("/v1/paper-portfolios", headers=HEADERS, json=payload)
        ).status_code == 400


async def test_reset_restores_initial_state(repo, publisher) -> None:
    strategy_id = await _seed_strategy(repo, publisher)
    service = CommandService(repo, publisher)
    portfolio_id = await service.create_paper_portfolio(
        CreatePaperPortfolio(
            tenant_id=TENANT,
            idempotency_key="paper-key-reset",
            strategy_id=strategy_id,
            initial_equity=5000.0,
        )
    )
    portfolio = repo.paper_portfolios[portfolio_id]
    portfolio.cash = 123.0
    portfolio.last_open_time_ms = 999
    portfolio.status = "stopped"

    reset = await service.reset_paper_portfolio(TENANT, portfolio_id)

    assert reset.cash == 5000.0
    assert reset.initial_equity == 5000.0
    assert reset.last_open_time_ms == 0
    assert reset.status == "active"
    with pytest.raises(NotFoundError):
        await service.reset_paper_portfolio(OTHER_TENANT, portfolio_id)


async def test_reset_paper_portfolio_route(client: AsyncClient) -> None:
    created_strategy = await client.post(
        "/v1/strategies",
        headers={**HEADERS, "Idempotency-Key": "route-strategy-reset"},
        json={
            "name": "Reset paper",
            "symbol": "BTCUSDT",
            "entry_expression": {"type": "condition", "symbol": "BTCUSDT", "comparator": "above", "threshold": 100.0},
            "exit_expression": {"type": "condition", "symbol": "BTCUSDT", "comparator": "below", "threshold": 90.0},
        },
    )
    strategy_id = created_strategy.json()["id"]
    created = await client.post(
        "/v1/paper-portfolios",
        headers={**HEADERS, "Idempotency-Key": "route-paper-reset"},
        json={"strategy_id": strategy_id, "initial_equity": 2500.0},
    )
    portfolio_id = created.json()["id"]

    reset = await client.post(f"/v1/paper-portfolios/{portfolio_id}/reset", headers=HEADERS)
    assert reset.status_code == 200
    body = reset.json()
    assert body["cash"] == 2500.0
    assert body["initial_equity"] == 2500.0
    assert body["last_open_time_ms"] == 0
    assert body["status"] == "active"

    missing = await client.post("/v1/paper-portfolios/nope/reset", headers=HEADERS)
    assert missing.status_code == 404


async def test_duplicate_paper_portfolio_copies_config(client: AsyncClient) -> None:
    created_strategy = await client.post(
        "/v1/strategies",
        headers={**HEADERS, "Idempotency-Key": "route-strategy-dup"},
        json={
            "name": "Dup paper",
            "symbol": "BTCUSDT",
            "entry_expression": {"type": "condition", "symbol": "BTCUSDT", "comparator": "above", "threshold": 100.0},
            "exit_expression": {"type": "condition", "symbol": "BTCUSDT", "comparator": "below", "threshold": 90.0},
        },
    )
    strategy_id = created_strategy.json()["id"]
    created = await client.post(
        "/v1/paper-portfolios",
        headers={**HEADERS, "Idempotency-Key": "route-paper-dup-src"},
        json={"strategy_id": strategy_id, "initial_equity": 2500.0, "fee_bps": 12.5, "slippage_bps": 3.0},
    )
    portfolio_id = created.json()["id"]

    dup = await client.post(
        f"/v1/paper-portfolios/{portfolio_id}/duplicate",
        headers={**HEADERS, "Idempotency-Key": "route-paper-dup"},
    )
    assert dup.status_code == 201
    new_id = dup.json()["id"]
    assert new_id != portfolio_id

    # idempotent
    dup2 = await client.post(
        f"/v1/paper-portfolios/{portfolio_id}/duplicate",
        headers={**HEADERS, "Idempotency-Key": "route-paper-dup"},
    )
    assert dup2.status_code == 201
    assert dup2.json()["id"] == new_id

    missing = await client.post(
        "/v1/paper-portfolios/nope/duplicate",
        headers={**HEADERS, "Idempotency-Key": "route-paper-dup-missing"},
    )
    assert missing.status_code == 404


async def test_delete_paper_portfolio_removes_owned_record(repo, publisher) -> None:
    strategy_id = await _seed_strategy(repo, publisher)
    service = CommandService(repo, publisher)
    portfolio_id = await service.create_paper_portfolio(
        CreatePaperPortfolio(
            tenant_id=TENANT,
            idempotency_key="paper-del",
            strategy_id=strategy_id,
        )
    )
    assert portfolio_id in repo.paper_portfolios

    await service.delete_paper_portfolio(TENANT, portfolio_id)

    assert portfolio_id not in repo.paper_portfolios
    with pytest.raises(NotFoundError):
        await service.delete_paper_portfolio(TENANT, portfolio_id)
    with pytest.raises(NotFoundError):
        await service.delete_paper_portfolio(OTHER_TENANT, portfolio_id)


async def test_delete_paper_portfolio_route(client: AsyncClient) -> None:
    created_strategy = await client.post(
        "/v1/strategies",
        headers={**HEADERS, "Idempotency-Key": "route-strategy-del"},
        json={
            "name": "Del paper",
            "symbol": "BTCUSDT",
            "entry_expression": {"type": "condition", "symbol": "BTCUSDT", "comparator": "above", "threshold": 100.0},
            "exit_expression": {"type": "condition", "symbol": "BTCUSDT", "comparator": "below", "threshold": 90.0},
        },
    )
    strategy_id = created_strategy.json()["id"]
    created = await client.post(
        "/v1/paper-portfolios",
        headers={**HEADERS, "Idempotency-Key": "route-paper-del"},
        json={"strategy_id": strategy_id, "initial_equity": 2500.0},
    )
    portfolio_id = created.json()["id"]

    deleted = await client.delete(f"/v1/paper-portfolios/{portfolio_id}", headers=HEADERS)
    assert deleted.status_code == 204

    missing = await client.delete(f"/v1/paper-portfolios/{portfolio_id}", headers=HEADERS)
    assert missing.status_code == 404

    other = {**HEADERS, "X-Tenant-Id": OTHER_TENANT}
    created2 = await client.post(
        "/v1/paper-portfolios",
        headers={**HEADERS, "Idempotency-Key": "route-paper-del2"},
        json={"strategy_id": strategy_id, "initial_equity": 2500.0},
    )
    portfolio_id2 = created2.json()["id"]
    foreign = await client.delete(f"/v1/paper-portfolios/{portfolio_id2}", headers=other)
    assert foreign.status_code == 404
