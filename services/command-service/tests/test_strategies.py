"""Strategy definitions: service rules, tenant scoping, and routes."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.domain.commands import CreateStrategy
from app.domain.errors import NotFoundError, ValidationError
from app.domain.service import CommandService
from tests.conftest import TENANT_ID

TENANT = TENANT_ID
OTHER_TENANT = "22222222-2222-2222-2222-222222222222"
HEADERS = {"X-Tenant-Id": TENANT, "X-Tenant-Slug": "test"}


def entry(symbol: str = "BTCUSDT", threshold: float = 100.0) -> dict[str, object]:
    return {
        "type": "condition",
        "symbol": symbol,
        "comparator": "above",
        "threshold": threshold,
    }


def exit_(symbol: str = "BTCUSDT", threshold: float = 90.0) -> dict[str, object]:
    return {
        "type": "condition",
        "symbol": symbol,
        "comparator": "below",
        "threshold": threshold,
    }


def command(**overrides: object) -> CreateStrategy:
    values: dict[str, object] = {
        "tenant_id": TENANT,
        "idempotency_key": "strategy-key",
        "name": "Breakout",
        "symbol": "btcusdt",
        "interval": "1m",
        "entry_expression": entry(),
        "exit_expression": exit_(),
        "position_size": 0.5,
    }
    values.update(overrides)
    return CreateStrategy(**values)  # type: ignore[arg-type]


class TestStrategyService:
    async def test_create_persists_and_normalizes(self, repo, publisher) -> None:
        strategy_id = await CommandService(repo, publisher).create_strategy(command())

        strategy = repo.strategies[strategy_id]
        assert strategy.symbol == "BTCUSDT"
        assert strategy.name == "Breakout"
        assert strategy.position_size == 0.5
        assert strategy.entry_expression["type"] == "condition"

    async def test_create_is_idempotent(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        first = await service.create_strategy(command())
        second = await service.create_strategy(command())

        assert first == second
        assert len(repo.strategies) == 1

    async def test_expression_must_reference_the_symbol(self, repo, publisher) -> None:
        with pytest.raises(ValidationError, match="entry expression"):
            await CommandService(repo, publisher).create_strategy(
                command(entry_expression=entry(symbol="ETHUSDT"))
            )

    async def test_rejects_an_unsupported_interval(self, repo, publisher) -> None:
        with pytest.raises(ValidationError, match="interval"):
            await CommandService(repo, publisher).create_strategy(command(interval="2m"))

    async def test_rejects_an_out_of_range_position_size(self, repo, publisher) -> None:
        with pytest.raises(ValidationError, match="position_size"):
            await CommandService(repo, publisher).create_strategy(command(position_size=1.5))

    async def test_get_and_delete_are_tenant_scoped(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        strategy_id = await service.create_strategy(command())

        with pytest.raises(NotFoundError):
            await service.get_strategy(OTHER_TENANT, strategy_id)
        with pytest.raises(NotFoundError):
            await service.delete_strategy(OTHER_TENANT, strategy_id)

        await service.delete_strategy(TENANT, strategy_id)
        assert strategy_id not in repo.strategies


class TestStrategyRoutes:
    async def test_create_list_get_and_delete(self, client: AsyncClient) -> None:
        headers = {**HEADERS, "Idempotency-Key": "route-strategy"}
        payload = {
            "name": "Route breakout",
            "symbol": "BTCUSDT",
            "interval": "1m",
            "entry_expression": entry(),
            "exit_expression": exit_(),
            "position_size": 0.25,
        }
        first = await client.post("/v1/strategies", headers=headers, json=payload)
        second = await client.post("/v1/strategies", headers=headers, json=payload)
        assert first.status_code == second.status_code == 201
        strategy_id = first.json()["id"]
        assert second.json()["id"] == strategy_id

        listing = await client.get("/v1/strategies", headers=HEADERS)
        assert listing.status_code == 200
        assert [row["id"] for row in listing.json()] == [strategy_id]

        one = await client.get(f"/v1/strategies/{strategy_id}", headers=HEADERS)
        assert one.status_code == 200
        assert one.json()["name"] == "Route breakout"

        deleted = await client.delete(f"/v1/strategies/{strategy_id}", headers=HEADERS)
        assert deleted.status_code == 204
        missing = await client.get(f"/v1/strategies/{strategy_id}", headers=HEADERS)
        assert missing.status_code == 404

    async def test_cannot_read_another_tenants_strategy(self, client: AsyncClient) -> None:
        headers = {**HEADERS, "Idempotency-Key": "tenant-strategy"}
        created = await client.post(
            "/v1/strategies",
            headers=headers,
            json={
                "name": "Mine",
                "symbol": "BTCUSDT",
                "entry_expression": entry(),
                "exit_expression": exit_(),
            },
        )
        strategy_id = created.json()["id"]

        other = await client.get(
            f"/v1/strategies/{strategy_id}",
            headers={"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"},
        )
        assert other.status_code == 404

    async def test_create_requires_tenant_and_idempotency_key(self, client: AsyncClient) -> None:
        payload = {
            "name": "No tenant",
            "symbol": "BTCUSDT",
            "entry_expression": entry(),
            "exit_expression": exit_(),
        }
        assert (await client.post("/v1/strategies", json=payload)).status_code == 401
        assert (
            await client.post("/v1/strategies", headers=HEADERS, json=payload)
        ).status_code == 400
