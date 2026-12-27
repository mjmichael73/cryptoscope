"""Manual portfolios: holdings CRUD, PnL math, tenant scoping, and routes."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.domain.commands import (
    AddPortfolioPosition,
    ClosePortfolioPosition,
    CreatePortfolio,
    UpdatePortfolio,
    UpdatePortfolioPosition,
)
from app.domain.errors import NotFoundError, ValidationError
from app.domain.service import CommandService
from tests.conftest import TENANT_ID

TENANT = TENANT_ID
OTHER_TENANT = "22222222-2222-2222-2222-222222222222"
HEADERS = {"X-Tenant-Id": TENANT, "X-Tenant-Slug": "test"}


def create(**overrides: object) -> CreatePortfolio:
    values: dict[str, object] = {
        "tenant_id": TENANT,
        "idempotency_key": "portfolio-key",
        "name": "  Spot book ",
    }
    values.update(overrides)
    return CreatePortfolio(**values)  # type: ignore[arg-type]


def add(portfolio_id: str, **overrides: object) -> AddPortfolioPosition:
    values: dict[str, object] = {
        "tenant_id": TENANT,
        "portfolio_id": portfolio_id,
        "symbol": " btcusdt ",
        "side": " long ",
        "quantity": 0.5,
        "price": 100.0,
    }
    values.update(overrides)
    return AddPortfolioPosition(**values)  # type: ignore[arg-type]


class TestPortfolioService:
    async def test_create_normalizes_and_is_idempotent(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        first = await service.create_portfolio(create())
        second = await service.create_portfolio(create())

        assert first == second
        assert repo.portfolios[first].name == "Spot book"
        assert len(repo.portfolios) == 1

    async def test_create_rejects_an_empty_name(self, repo, publisher) -> None:
        with pytest.raises(ValidationError, match="name must not be empty"):
            await CommandService(repo, publisher).create_portfolio(create(name="   "))

    async def test_reads_updates_and_deletes_are_tenant_scoped(
        self, repo, publisher
    ) -> None:
        service = CommandService(repo, publisher)
        portfolio_id = await service.create_portfolio(create())

        with pytest.raises(NotFoundError):
            await service.get_portfolio(OTHER_TENANT, portfolio_id)
        with pytest.raises(NotFoundError):
            await service.delete_portfolio(OTHER_TENANT, portfolio_id)

        updated = await service.update_portfolio(
            UpdatePortfolio(
                tenant_id=TENANT, portfolio_id=portfolio_id, name=" Swing book "
            )
        )
        assert updated.name == "Swing book"
        assert [p.id for p in await service.list_portfolios(TENANT)] == [portfolio_id]
        assert await service.list_portfolios(OTHER_TENANT) == []

        await service.delete_portfolio(TENANT, portfolio_id)
        assert portfolio_id not in repo.portfolios

    async def test_delete_removes_the_positions(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        portfolio_id = await service.create_portfolio(create())
        position = await service.add_portfolio_position(add(portfolio_id))

        await service.delete_portfolio(TENANT, portfolio_id)
        assert position.id not in repo.portfolio_positions

    async def test_duplicate_copies_positions_and_is_idempotent(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        portfolio_id = await service.create_portfolio(create(name="Spot book"))
        await service.add_portfolio_position(add(portfolio_id, symbol="BTCUSDT", quantity=1.5, price=100.0))
        await service.add_portfolio_position(add(portfolio_id, symbol="ETHUSDT", quantity=2.0, price=50.0))

        first = await service.duplicate_portfolio(TENANT, portfolio_id, "dup-p-1")
        second = await service.duplicate_portfolio(TENANT, portfolio_id, "dup-p-1")
        third = await service.duplicate_portfolio(TENANT, portfolio_id, "dup-p-2")

        assert first == second
        assert third != first
        assert repo.portfolios[first].name == "Copy of Spot book"
        assert repo.portfolios[third].name == "Copy of Spot book (2)"
        first_positions = [p for p in repo.portfolio_positions.values() if p.portfolio_id == first]
        third_positions = [p for p in repo.portfolio_positions.values() if p.portfolio_id == third]
        assert {(p.symbol, p.quantity, p.average_cost, p.side) for p in first_positions} == {
            ("BTCUSDT", 1.5, 100.0, "long"),
            ("ETHUSDT", 2.0, 50.0, "long"),
        }
        assert {(p.symbol, p.quantity, p.average_cost) for p in third_positions} == {
            ("BTCUSDT", 1.5, 100.0),
            ("ETHUSDT", 2.0, 50.0),
        }

    async def test_duplicate_portfolio_missing_or_foreign(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        portfolio_id = await service.create_portfolio(create())
        with pytest.raises(NotFoundError):
            await service.duplicate_portfolio(OTHER_TENANT, portfolio_id, "dup-x")
        with pytest.raises(NotFoundError):
            await service.duplicate_portfolio(TENANT, "missing", "dup-y")

    async def test_add_position_normalizes_and_aggregates(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        portfolio_id = await service.create_portfolio(create())

        first = await service.add_portfolio_position(add(portfolio_id))
        second = await service.add_portfolio_position(
            add(portfolio_id, quantity=1.5, price=200.0)
        )

        assert first.id == second.id
        assert second.symbol == "BTCUSDT"
        assert second.side == "long"
        assert second.quantity == pytest.approx(2.0)
        # Weighted average: (0.5*100 + 1.5*200) / 2.
        assert second.average_cost == pytest.approx(175.0)
        assert len(repo.portfolio_positions) == 1

    async def test_add_position_keeps_sides_apart(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        portfolio_id = await service.create_portfolio(create())

        long_id = (await service.add_portfolio_position(add(portfolio_id))).id
        short_id = (
            await service.add_portfolio_position(add(portfolio_id, side="short"))
        ).id

        assert long_id != short_id
        assert len(repo.portfolio_positions) == 2

    @pytest.mark.parametrize(
        ("overrides", "message"),
        [
            ({"symbol": "   "}, "symbol is required"),
            ({"side": "flat"}, "side must be"),
            ({"quantity": 0}, "quantity must be positive"),
            ({"price": 0}, "price must be positive"),
        ],
    )
    async def test_add_position_validates_input(
        self, repo, publisher, overrides: dict[str, object], message: str
    ) -> None:
        service = CommandService(repo, publisher)
        portfolio_id = await service.create_portfolio(create())

        with pytest.raises(ValidationError, match=message):
            await service.add_portfolio_position(add(portfolio_id, **overrides))

    async def test_position_writes_are_scoped_to_the_portfolio_owner(
        self, repo, publisher
    ) -> None:
        service = CommandService(repo, publisher)
        portfolio_id = await service.create_portfolio(create())
        position = await service.add_portfolio_position(add(portfolio_id))

        with pytest.raises(NotFoundError):
            await service.add_portfolio_position(
                add(portfolio_id, tenant_id=OTHER_TENANT)
            )
        with pytest.raises(NotFoundError):
            await service.update_portfolio_position(
                UpdatePortfolioPosition(
                    tenant_id=OTHER_TENANT,
                    portfolio_id=portfolio_id,
                    position_id=position.id,
                    quantity=1.0,
                    average_cost=100.0,
                )
            )
        with pytest.raises(NotFoundError):
            await service.close_portfolio_position(
                ClosePortfolioPosition(
                    tenant_id=OTHER_TENANT,
                    portfolio_id=portfolio_id,
                    position_id=position.id,
                    quantity=0.1,
                    price=110.0,
                )
            )

    async def test_update_position_reconciles_fields(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        portfolio_id = await service.create_portfolio(create())
        position = await service.add_portfolio_position(add(portfolio_id))

        updated = await service.update_portfolio_position(
            UpdatePortfolioPosition(
                tenant_id=TENANT,
                portfolio_id=portfolio_id,
                position_id=position.id,
                quantity=2.0,
                average_cost=90.0,
            )
        )

        assert updated.quantity == pytest.approx(2.0)
        assert updated.average_cost == pytest.approx(90.0)
        assert updated.closed_at is None

        emptied = await service.update_portfolio_position(
            UpdatePortfolioPosition(
                tenant_id=TENANT,
                portfolio_id=portfolio_id,
                position_id=position.id,
                quantity=0.0,
                average_cost=90.0,
            )
        )
        assert emptied.closed_at is not None

    @pytest.mark.parametrize(
        ("overrides", "message"),
        [
            ({"quantity": -1.0}, "quantity must not be negative"),
            ({"average_cost": -0.1}, "average_cost must not be negative"),
        ],
    )
    async def test_update_position_validates_input(
        self, repo, publisher, overrides: dict[str, object], message: str
    ) -> None:
        service = CommandService(repo, publisher)
        portfolio_id = await service.create_portfolio(create())
        position = await service.add_portfolio_position(add(portfolio_id))
        values: dict[str, object] = {
            "tenant_id": TENANT,
            "portfolio_id": portfolio_id,
            "position_id": position.id,
            "quantity": 1.0,
            "average_cost": 100.0,
        }
        values.update(overrides)

        with pytest.raises(ValidationError, match=message):
            await service.update_portfolio_position(
                UpdatePortfolioPosition(**values)  # type: ignore[arg-type]
            )

    async def test_close_long_realizes_pnl_and_leaves_the_remainder(
        self, repo, publisher
    ) -> None:
        service = CommandService(repo, publisher)
        portfolio_id = await service.create_portfolio(create())
        position = await service.add_portfolio_position(
            add(portfolio_id, quantity=2.0, price=100.0)
        )

        closed = await service.close_portfolio_position(
            ClosePortfolioPosition(
                tenant_id=TENANT,
                portfolio_id=portfolio_id,
                position_id=position.id,
                quantity=0.5,
                price=120.0,
            )
        )

        assert closed.quantity == pytest.approx(1.5)
        assert closed.realized_pnl == pytest.approx(10.0)
        assert closed.closed_at is None
        assert any(
            event.event_type == "portfolio_position_closed"
            for event in publisher.published
        )

    async def test_close_short_realizes_inverse_pnl(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        portfolio_id = await service.create_portfolio(create())
        position = await service.add_portfolio_position(
            add(portfolio_id, side="short", quantity=1.0, price=100.0)
        )

        closed = await service.close_portfolio_position(
            ClosePortfolioPosition(
                tenant_id=TENANT,
                portfolio_id=portfolio_id,
                position_id=position.id,
                quantity=1.0,
                price=90.0,
            )
        )

        assert closed.quantity == pytest.approx(0.0)
        assert closed.realized_pnl == pytest.approx(10.0)
        assert closed.closed_at is not None

    async def test_close_rejects_more_than_the_open_quantity(
        self, repo, publisher
    ) -> None:
        service = CommandService(repo, publisher)
        portfolio_id = await service.create_portfolio(create())
        position = await service.add_portfolio_position(add(portfolio_id))

        with pytest.raises(ValidationError, match="exceeds"):
            await service.close_portfolio_position(
                ClosePortfolioPosition(
                    tenant_id=TENANT,
                    portfolio_id=portfolio_id,
                    position_id=position.id,
                    quantity=1.0,
                    price=110.0,
                )
            )


class TestPortfolioRoutes:
    async def test_portfolio_and_position_flow(self, client: AsyncClient) -> None:
        headers = {**HEADERS, "Idempotency-Key": "route-portfolio"}
        first = await client.post(
            "/v1/portfolios", headers=headers, json={"name": "My book"}
        )
        second = await client.post(
            "/v1/portfolios", headers=headers, json={"name": "My book"}
        )
        assert first.status_code == second.status_code == 201
        portfolio_id = first.json()["id"]
        assert second.json()["id"] == portfolio_id

        listing = await client.get("/v1/portfolios", headers=HEADERS)
        assert [row["id"] for row in listing.json()] == [portfolio_id]

        opened = await client.post(
            f"/v1/portfolios/{portfolio_id}/positions",
            headers=HEADERS,
            json={"symbol": "btcusdt", "side": "long", "quantity": 1.0, "price": 100.0},
        )
        assert opened.status_code == 201
        position_id = opened.json()["id"]
        assert opened.json()["symbol"] == "BTCUSDT"

        detail = await client.get(f"/v1/portfolios/{portfolio_id}", headers=HEADERS)
        assert detail.status_code == 200
        assert [p["id"] for p in detail.json()["positions"]] == [position_id]

        edited = await client.put(
            f"/v1/portfolios/{portfolio_id}/positions/{position_id}",
            headers=HEADERS,
            json={"quantity": 2.0, "average_cost": 95.0},
        )
        assert edited.status_code == 200
        assert edited.json()["quantity"] == pytest.approx(2.0)

        closed = await client.post(
            f"/v1/portfolios/{portfolio_id}/positions/{position_id}/close",
            headers=HEADERS,
            json={"quantity": 1.0, "price": 110.0},
        )
        assert closed.status_code == 200
        assert closed.json()["realized_pnl"] == pytest.approx(15.0)
        assert closed.json()["quantity"] == pytest.approx(1.0)

        renamed = await client.put(
            f"/v1/portfolios/{portfolio_id}", headers=HEADERS, json={"name": "Renamed"}
        )
        assert renamed.status_code == 200
        assert renamed.json()["name"] == "Renamed"

        deleted = await client.delete(f"/v1/portfolios/{portfolio_id}", headers=HEADERS)
        assert deleted.status_code == 204
        assert (
            await client.get(f"/v1/portfolios/{portfolio_id}", headers=HEADERS)
        ).status_code == 404

    async def test_other_tenant_cannot_touch_the_portfolio(
        self, client: AsyncClient
    ) -> None:
        created = await client.post(
            "/v1/portfolios",
            headers={**HEADERS, "Idempotency-Key": "tenant-portfolio"},
            json={"name": "Mine"},
        )
        portfolio_id = created.json()["id"]
        other = {"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"}

        assert (
            await client.get(f"/v1/portfolios/{portfolio_id}", headers=other)
        ).status_code == 404
        assert (
            await client.put(
                f"/v1/portfolios/{portfolio_id}", headers=other, json={"name": "Stolen"}
            )
        ).status_code == 404
        assert (
            await client.delete(f"/v1/portfolios/{portfolio_id}", headers=other)
        ).status_code == 404

    async def test_patch_rename_portfolio(self, client: AsyncClient) -> None:
        created = await client.post(
            "/v1/portfolios",
            headers={**HEADERS, "Idempotency-Key": "rename-portfolio"},
            json={"name": "Original"},
        )
        portfolio_id = created.json()["id"]

        renamed = await client.patch(
            f"/v1/portfolios/{portfolio_id}", headers=HEADERS, json={"name": " Renamed "}
        )
        assert renamed.status_code == 200
        assert renamed.json()["name"] == "Renamed"

        detail = await client.get(f"/v1/portfolios/{portfolio_id}", headers=HEADERS)
        assert detail.json()["name"] == "Renamed"

        other = {"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"}
        assert (
            await client.patch(
                f"/v1/portfolios/{portfolio_id}", headers=other, json={"name": "Nope"}
            )
        ).status_code == 404

        missing = await client.patch(
            "/v1/portfolios/00000000-0000-0000-0000-000000000000",
            headers=HEADERS,
            json={"name": "Missing"},
        )
        assert missing.status_code == 404

        empty = await client.patch(
            f"/v1/portfolios/{portfolio_id}", headers=HEADERS, json={"name": "   "}
        )
        assert empty.status_code == 422

    async def test_create_requires_tenant_and_idempotency_key(
        self, client: AsyncClient
    ) -> None:
        assert (
            await client.post("/v1/portfolios", json={"name": "No tenant"})
        ).status_code == 401
        assert (
            await client.post("/v1/portfolios", headers=HEADERS, json={"name": "No key"})
        ).status_code == 400

    async def test_invalid_position_is_rejected(self, client: AsyncClient) -> None:
        created = await client.post(
            "/v1/portfolios",
            headers={**HEADERS, "Idempotency-Key": "bad-position"},
            json={"name": "Bad"},
        )
        portfolio_id = created.json()["id"]

        response = await client.post(
            f"/v1/portfolios/{portfolio_id}/positions",
            headers=HEADERS,
            json={"symbol": "BTCUSDT", "side": "long", "quantity": -1, "price": 100},
        )

        assert response.status_code == 422

async def test_portfolio_snapshot_create_list_and_tenant_scope(client: AsyncClient) -> None:
    created = await client.post(
        "/v1/portfolios",
        headers={**HEADERS, "Idempotency-Key": "snap-portfolio"},
        json={"name": "Snapshots"},
    )
    assert created.status_code == 201
    portfolio_id = created.json()["id"]

    snap = await client.post(
        f"/v1/portfolios/{portfolio_id}/snapshots",
        headers={**HEADERS, "Idempotency-Key": "snap-1"},
        json={
            "total_market_value": 12500.5,
            "total_cost_basis": 10000.0,
            "total_unrealized_pnl": 2500.5,
            "as_of_ms": 1717200000000,
        },
    )
    assert snap.status_code == 201
    body = snap.json()
    assert body["portfolio_id"] == portfolio_id
    assert body["total_market_value"] == pytest.approx(12500.5)
    assert body["as_of_ms"] == 1717200000000

    listed = await client.get(f"/v1/portfolios/{portfolio_id}/snapshots", headers=HEADERS)
    assert listed.status_code == 200
    rows = listed.json()
    assert len(rows) == 1
    assert rows[0]["id"] == body["id"]

    other = {"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"}
    forbidden = await client.get(f"/v1/portfolios/{portfolio_id}/snapshots", headers=other)
    assert forbidden.status_code == 404

    missing = await client.post(
        f"/v1/portfolios/{portfolio_id}/snapshots",
        headers={**other, "Idempotency-Key": "snap-other"},
        json={
            "total_market_value": 1.0,
            "total_cost_basis": 1.0,
            "total_unrealized_pnl": 0.0,
            "as_of_ms": 1,
        },
    )
    assert missing.status_code == 404


async def test_export_portfolio_positions_csv_and_json(client: AsyncClient) -> None:
    created = await client.post(
        "/v1/portfolios",
        headers={**HEADERS, "Idempotency-Key": "exp-portfolio"},
        json={"name": "Export me"},
    )
    assert created.status_code == 201
    portfolio_id = created.json()["id"]

    added = await client.post(
        f"/v1/portfolios/{portfolio_id}/positions",
        headers=HEADERS,
        json={"symbol": "BTCUSDT", "side": "long", "quantity": 1.5, "price": 100.0},
    )
    assert added.status_code == 201

    csv_resp = await client.get(
        f"/v1/portfolios/{portfolio_id}/positions/export?format=csv", headers=HEADERS
    )
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    assert "BTCUSDT" in csv_resp.text
    assert "position_id" in csv_resp.text

    json_resp = await client.get(
        f"/v1/portfolios/{portfolio_id}/positions/export?format=json", headers=HEADERS
    )
    assert json_resp.status_code == 200
    body = json_resp.json()
    assert body["portfolio_id"] == portfolio_id
    assert body["positions"][0]["symbol"] == "BTCUSDT"

    other = {"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"}
    forbidden = await client.get(
        f"/v1/portfolios/{portfolio_id}/positions/export?format=csv", headers=other
    )
    assert forbidden.status_code == 404


async def test_export_portfolio_csv_and_json(client: AsyncClient) -> None:
    created = await client.post(
        "/v1/portfolios",
        headers={**HEADERS, "Idempotency-Key": "exp-portfolio-full"},
        json={"name": "Export Full", "currency": "USD"},
    )
    assert created.status_code == 201
    portfolio_id = created.json()["id"]

    added = await client.post(
        f"/v1/portfolios/{portfolio_id}/positions",
        headers=HEADERS,
        json={"symbol": "ETHUSDT", "side": "long", "quantity": 2, "price": 50.0},
    )
    assert added.status_code == 201

    csv_resp = await client.get(
        f"/v1/portfolios/{portfolio_id}/export?format=csv", headers=HEADERS
    )
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    assert "Export Full" in csv_resp.text
    assert "ETHUSDT" in csv_resp.text

    json_resp = await client.get(
        f"/v1/portfolios/{portfolio_id}/export?format=json", headers=HEADERS
    )
    assert json_resp.status_code == 200
    body = json_resp.json()
    assert body["portfolio"]["id"] == portfolio_id
    assert body["portfolio"]["name"] == "Export Full"
    assert body["positions"][0]["symbol"] == "ETHUSDT"

    other = {"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"}
    forbidden = await client.get(
        f"/v1/portfolios/{portfolio_id}/export?format=csv", headers=other
    )
    assert forbidden.status_code == 404


async def test_portfolio_snapshot_delete_and_tenant_scope(client: AsyncClient) -> None:
    created = await client.post(
        "/v1/portfolios",
        headers={**HEADERS, "Idempotency-Key": "snap-del-portfolio"},
        json={"name": "Snapshots"},
    )
    portfolio_id = created.json()["id"]
    snap = await client.post(
        f"/v1/portfolios/{portfolio_id}/snapshots",
        headers={**HEADERS, "Idempotency-Key": "snap-del-1"},
        json={
            "total_market_value": 100.0,
            "total_cost_basis": 80.0,
            "total_unrealized_pnl": 20.0,
            "as_of_ms": 1717200000000,
        },
    )
    snapshot_id = snap.json()["id"]

    other = {"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"}
    forbidden = await client.delete(
        f"/v1/portfolios/{portfolio_id}/snapshots/{snapshot_id}",
        headers=other,
    )
    assert forbidden.status_code == 404

    deleted = await client.delete(
        f"/v1/portfolios/{portfolio_id}/snapshots/{snapshot_id}",
        headers=HEADERS,
    )
    assert deleted.status_code == 204

    listed = await client.get(f"/v1/portfolios/{portfolio_id}/snapshots", headers=HEADERS)
    assert listed.status_code == 200
    assert listed.json() == []

    missing = await client.delete(
        f"/v1/portfolios/{portfolio_id}/snapshots/{snapshot_id}",
        headers=HEADERS,
    )
    assert missing.status_code == 404

async def test_clear_portfolio_snapshots_deletes_all_for_owner(client: AsyncClient) -> None:
    created = await client.post(
        "/v1/portfolios",
        headers={**HEADERS, "Idempotency-Key": "snap-clear-portfolio"},
        json={"name": "Snapshots"},
    )
    portfolio_id = created.json()["id"]
    for i in range(2):
        resp = await client.post(
            f"/v1/portfolios/{portfolio_id}/snapshots",
            headers={**HEADERS, "Idempotency-Key": f"snap-clear-{i}"},
            json={
                "total_market_value": 100.0 + i,
                "total_cost_basis": 80.0,
                "total_unrealized_pnl": 20.0 + i,
                "as_of_ms": 1717200000000 + i,
            },
        )
        assert resp.status_code == 201

    other = {"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"}
    forbidden = await client.delete(f"/v1/portfolios/{portfolio_id}/snapshots", headers=other)
    assert forbidden.status_code == 404

    cleared = await client.delete(f"/v1/portfolios/{portfolio_id}/snapshots", headers=HEADERS)
    assert cleared.status_code == 204

    listed = await client.get(f"/v1/portfolios/{portfolio_id}/snapshots", headers=HEADERS)
    assert listed.status_code == 200
    assert listed.json() == []

    # idempotent
    again = await client.delete(f"/v1/portfolios/{portfolio_id}/snapshots", headers=HEADERS)
    assert again.status_code == 204



async def test_import_portfolio_positions_upserts_and_scopes(client: AsyncClient) -> None:
    created = await client.post(
        "/v1/portfolios",
        headers={**HEADERS, "Idempotency-Key": "pos-import-portfolio"},
        json={"name": "Import"},
    )
    portfolio_id = created.json()["id"]

    # seed one position to prove upsert
    await client.post(
        f"/v1/portfolios/{portfolio_id}/positions",
        headers={**HEADERS, "Idempotency-Key": "pos-import-seed"},
        json={"symbol": "BTCUSDT", "side": "long", "quantity": 1, "price": 100},
    )

    resp = await client.post(
        f"/v1/portfolios/{portfolio_id}/positions/import",
        headers=HEADERS,
        json={
            "positions": [
                {"symbol": "btcusdt", "side": "long", "quantity": 2, "average_cost": 110},
                {"symbol": "ETHUSDT", "side": "long", "quantity": 5, "average_cost": 2000},
            ]
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["created"] == 1
    assert body["updated"] == 1
    by_symbol = {p["symbol"]: p for p in body["positions"]}
    assert by_symbol["BTCUSDT"]["quantity"] == 2
    assert by_symbol["BTCUSDT"]["average_cost"] == 110
    assert by_symbol["ETHUSDT"]["quantity"] == 5

    other = {"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"}
    forbidden = await client.post(
        f"/v1/portfolios/{portfolio_id}/positions/import",
        headers=other,
        json={"positions": [{"symbol": "XRPUSDT", "side": "long", "quantity": 1, "average_cost": 1}]},
    )
    assert forbidden.status_code == 404


async def test_clear_portfolio_positions_removes_all_for_owner(client: AsyncClient) -> None:
    created = await client.post(
        "/v1/portfolios",
        headers={**HEADERS, "Idempotency-Key": "pos-clear-portfolio"},
        json={"name": "Positions"},
    )
    portfolio_id = created.json()["id"]
    for i, sym in enumerate(["BTCUSDT", "ETHUSDT"]):
        resp = await client.post(
            f"/v1/portfolios/{portfolio_id}/positions",
            headers={**HEADERS, "Idempotency-Key": f"pos-clear-{i}"},
            json={"symbol": sym, "side": "long", "quantity": 1, "price": 100},
        )
        assert resp.status_code == 201

    other = {"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"}
    forbidden = await client.delete(f"/v1/portfolios/{portfolio_id}/positions", headers=other)
    assert forbidden.status_code == 404

    cleared = await client.delete(f"/v1/portfolios/{portfolio_id}/positions", headers=HEADERS)
    assert cleared.status_code == 204

    detail = await client.get(f"/v1/portfolios/{portfolio_id}", headers=HEADERS)
    assert detail.status_code == 200
    assert detail.json()["positions"] == []

    # idempotent
    again = await client.delete(f"/v1/portfolios/{portfolio_id}/positions", headers=HEADERS)
    assert again.status_code == 204


    async def test_duplicate_portfolio_route_copies_positions(self, client: AsyncClient) -> None:
        created = await client.post(
            "/v1/portfolios",
            headers={**HEADERS, "Idempotency-Key": "dup-route-p"},
            json={"name": "My book"},
        )
        assert created.status_code == 201
        portfolio_id = created.json()["id"]
        pos = await client.post(
            f"/v1/portfolios/{portfolio_id}/positions",
            headers=HEADERS,
            json={"symbol": "BTCUSDT", "side": "long", "quantity": 1.0, "price": 100.0},
        )
        assert pos.status_code == 201

        dup = await client.post(
            f"/v1/portfolios/{portfolio_id}/duplicate",
            headers={**HEADERS, "Idempotency-Key": "dup-route-p-2"},
        )
        assert dup.status_code == 201
        new_id = dup.json()["id"]
        assert new_id != portfolio_id

        detail = await client.get(f"/v1/portfolios/{new_id}", headers=HEADERS)
        assert detail.status_code == 200
        assert detail.json()["name"] == "Copy of My book"
        assert len(detail.json()["positions"]) == 1
        assert detail.json()["positions"][0]["symbol"] == "BTCUSDT"

        other = {"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"}
        foreign = await client.post(
            f"/v1/portfolios/{portfolio_id}/duplicate",
            headers={**other, "Idempotency-Key": "dup-route-p-3"},
        )
        assert foreign.status_code == 404
