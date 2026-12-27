"""Saved chart workspaces: service rules, tenant scoping, and routes."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.domain.commands import CreateChartWorkspace, RenameChartWorkspace, UpdateChartWorkspace
from app.domain.errors import NotFoundError, ValidationError
from app.domain.service import CommandService
from tests.conftest import TENANT_ID

TENANT = TENANT_ID
OTHER_TENANT = "22222222-2222-2222-2222-222222222222"
HEADERS = {"X-Tenant-Id": TENANT, "X-Tenant-Slug": "test"}


def command(**overrides: object) -> CreateChartWorkspace:
    values: dict[str, object] = {
        "tenant_id": TENANT,
        "idempotency_key": "workspace-key",
        "name": "  Scalping view ",
        "symbol": " btcusdt ",
        "interval": "5m",
        "indicators": ["sma", "rsi", "sma"],
    }
    values.update(overrides)
    return CreateChartWorkspace(**values)  # type: ignore[arg-type]


class TestWorkspaceService:
    async def test_create_normalizes_and_dedupes(self, repo, publisher) -> None:
        workspace_id = await CommandService(repo, publisher).create_chart_workspace(
            command()
        )

        workspace = repo.chart_workspaces[workspace_id]
        assert workspace.name == "Scalping view"
        assert workspace.symbol == "BTCUSDT"
        assert workspace.interval == "5m"
        assert workspace.indicators == ["sma", "rsi"]

    async def test_create_is_idempotent(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        first = await service.create_chart_workspace(command())
        second = await service.create_chart_workspace(command())

        assert first == second
        assert len(repo.chart_workspaces) == 1

    async def test_duplicate_name_is_rejected(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        await service.create_chart_workspace(command())

        with pytest.raises(ValidationError, match="already exists"):
            await service.create_chart_workspace(
                command(idempotency_key="other-key", name="Scalping view")
            )

    @pytest.mark.parametrize(
        ("overrides", "message"),
        [
            ({"name": "   "}, "name must not be empty"),
            ({"interval": "2m"}, "interval must be one of"),
            ({"indicators": [""]}, "indicator names must not be empty"),
            ({"indicators": [f"i{n}" for n in range(21)]}, "at most 20 indicators"),
        ],
    )
    async def test_create_validates_input(
        self, repo, publisher, overrides: dict[str, object], message: str
    ) -> None:
        with pytest.raises(ValidationError, match=message):
            await CommandService(repo, publisher).create_chart_workspace(
                command(**overrides)
            )

    async def test_reads_updates_and_deletes_are_tenant_scoped(
        self, repo, publisher
    ) -> None:
        service = CommandService(repo, publisher)
        workspace_id = await service.create_chart_workspace(command())

        with pytest.raises(NotFoundError):
            await service.get_chart_workspace(OTHER_TENANT, workspace_id)
        with pytest.raises(NotFoundError):
            await service.delete_chart_workspace(OTHER_TENANT, workspace_id)

        updated = await service.update_chart_workspace(
            UpdateChartWorkspace(
                tenant_id=TENANT,
                workspace_id=workspace_id,
                name="Swing view",
                symbol="ethusdt",
                interval="1h",
                indicators=["ema"],
            )
        )
        assert updated.name == "Swing view"
        assert updated.symbol == "ETHUSDT"
        assert updated.interval == "1h"
        assert updated.indicators == ["ema"]

        assert [w.id for w in await service.list_chart_workspaces(TENANT)] == [
            workspace_id
        ]
        assert await service.list_chart_workspaces(OTHER_TENANT) == []

        await service.delete_chart_workspace(TENANT, workspace_id)
        assert workspace_id not in repo.chart_workspaces

    async def test_rename_updates_name_only(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        workspace_id = await service.create_chart_workspace(command())

        renamed = await service.rename_chart_workspace(
            RenameChartWorkspace(tenant_id=TENANT, workspace_id=workspace_id, name="  Macro view  ")
        )

        assert renamed.name == "Macro view"
        workspace = repo.chart_workspaces[workspace_id]
        assert workspace.name == "Macro view"
        assert workspace.symbol == "BTCUSDT"
        assert workspace.interval == "5m"
        assert workspace.indicators == ["sma", "rsi"]

    async def test_rename_rejects_duplicate_or_missing(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        workspace_id = await service.create_chart_workspace(command())
        await service.create_chart_workspace(command(idempotency_key="second", name="Other view"))

        with pytest.raises(ValidationError, match="already exists"):
            await service.rename_chart_workspace(
                RenameChartWorkspace(tenant_id=TENANT, workspace_id=workspace_id, name="Other view")
            )
        with pytest.raises(NotFoundError):
            await service.rename_chart_workspace(
                RenameChartWorkspace(tenant_id=OTHER_TENANT, workspace_id=workspace_id, name="Nope")
            )

    async def test_duplicate_copies_config_and_is_idempotent(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        workspace_id = await service.create_chart_workspace(command(name="Scalping view"))

        first = await service.duplicate_chart_workspace(TENANT, workspace_id, "dup-1")
        second = await service.duplicate_chart_workspace(TENANT, workspace_id, "dup-1")
        third = await service.duplicate_chart_workspace(TENANT, workspace_id, "dup-2")

        assert first == second
        assert third != first
        original = repo.chart_workspaces[workspace_id]
        copy = repo.chart_workspaces[first]
        another = repo.chart_workspaces[third]
        assert copy.name == "Copy of Scalping view"
        assert another.name == "Copy of Scalping view (2)"
        assert copy.symbol == original.symbol == "BTCUSDT"
        assert copy.interval == original.interval == "5m"
        assert copy.indicators == original.indicators == ["sma", "rsi"]
        assert copy.id != original.id

    async def test_duplicate_missing_or_foreign_is_not_found(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        workspace_id = await service.create_chart_workspace(command())
        with pytest.raises(NotFoundError):
            await service.duplicate_chart_workspace(OTHER_TENANT, workspace_id, "dup-x")
        with pytest.raises(NotFoundError):
            await service.duplicate_chart_workspace(TENANT, "missing", "dup-y")

    async def test_update_rejects_another_workspaces_name(
        self, repo, publisher
    ) -> None:
        service = CommandService(repo, publisher)
        first = await service.create_chart_workspace(command())
        second = await service.create_chart_workspace(
            command(idempotency_key="second", name="Other view")
        )

        with pytest.raises(ValidationError, match="already exists"):
            await service.update_chart_workspace(
                UpdateChartWorkspace(
                    tenant_id=TENANT,
                    workspace_id=second,
                    name="Scalping view",
                    symbol="BTCUSDT",
                    interval="1m",
                    indicators=[],
                )
            )
        assert first != second


class TestWorkspaceRoutes:
    async def test_create_list_get_update_delete(self, client: AsyncClient) -> None:
        headers = {**HEADERS, "Idempotency-Key": "route-workspace"}
        payload = {
            "name": "Route view",
            "symbol": "btcusdt",
            "interval": "1m",
            "indicators": ["sma", "rsi"],
        }
        first = await client.post("/v1/chart-workspaces", headers=headers, json=payload)
        second = await client.post("/v1/chart-workspaces", headers=headers, json=payload)
        assert first.status_code == second.status_code == 201
        workspace_id = first.json()["id"]
        assert second.json()["id"] == workspace_id

        listing = await client.get("/v1/chart-workspaces", headers=HEADERS)
        assert listing.status_code == 200
        assert [row["id"] for row in listing.json()] == [workspace_id]

        one = await client.get(
            f"/v1/chart-workspaces/{workspace_id}", headers=HEADERS
        )
        assert one.status_code == 200
        assert one.json()["symbol"] == "BTCUSDT"
        assert one.json()["indicators"] == ["sma", "rsi"]

        updated = await client.put(
            f"/v1/chart-workspaces/{workspace_id}",
            headers=HEADERS,
            json={**payload, "name": "Renamed view", "indicators": ["ema"]},
        )
        assert updated.status_code == 200
        assert updated.json()["name"] == "Renamed view"
        assert updated.json()["indicators"] == ["ema"]

        deleted = await client.delete(
            f"/v1/chart-workspaces/{workspace_id}", headers=HEADERS
        )
        assert deleted.status_code == 204
        missing = await client.get(
            f"/v1/chart-workspaces/{workspace_id}", headers=HEADERS
        )
        assert missing.status_code == 404

    async def test_rename_route_scoped_to_tenant(self, client: AsyncClient) -> None:
        created = await client.post(
            "/v1/chart-workspaces",
            headers={**HEADERS, "Idempotency-Key": "rename-workspace"},
            json={"name": "Mine", "symbol": "BTCUSDT", "interval": "1m", "indicators": ["sma"]},
        )
        assert created.status_code == 201
        workspace_id = created.json()["id"]
        other = {"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"}

        renamed = await client.patch(
            f"/v1/chart-workspaces/{workspace_id}",
            headers=HEADERS,
            json={"name": "Renamed"},
        )
        assert renamed.status_code == 200
        body = renamed.json()
        assert body["name"] == "Renamed"
        assert body["symbol"] == "BTCUSDT"
        assert body["indicators"] == ["sma"]

        foreign = await client.patch(
            f"/v1/chart-workspaces/{workspace_id}",
            headers=other,
            json={"name": "Nope"},
        )
        assert foreign.status_code == 404

    async def test_duplicate_route_copies_and_is_tenant_scoped(self, client: AsyncClient) -> None:
        created = await client.post(
            "/v1/chart-workspaces",
            headers={**HEADERS, "Idempotency-Key": "dup-workspace"},
            json={"name": "Mine", "symbol": "BTCUSDT", "interval": "1h", "indicators": ["sma"]},
        )
        assert created.status_code == 201
        workspace_id = created.json()["id"]
        other = {"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"}

        dup = await client.post(
            f"/v1/chart-workspaces/{workspace_id}/duplicate",
            headers={**HEADERS, "Idempotency-Key": "dup-workspace-1"},
        )
        assert dup.status_code == 201
        new_id = dup.json()["id"]
        assert new_id != workspace_id

        listing = await client.get("/v1/chart-workspaces", headers=HEADERS)
        names = {row["name"] for row in listing.json()}
        assert "Mine" in names
        assert "Copy of Mine" in names

        foreign = await client.post(
            f"/v1/chart-workspaces/{workspace_id}/duplicate",
            headers={**other, "Idempotency-Key": "dup-workspace-2"},
        )
        assert foreign.status_code == 404

    async def test_other_tenant_cannot_read_update_or_delete(
        self, client: AsyncClient
    ) -> None:
        created = await client.post(
            "/v1/chart-workspaces",
            headers={**HEADERS, "Idempotency-Key": "tenant-workspace"},
            json={"name": "Mine", "symbol": "BTCUSDT", "interval": "1m", "indicators": []},
        )
        workspace_id = created.json()["id"]
        other = {"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"}

        assert (
            await client.get(f"/v1/chart-workspaces/{workspace_id}", headers=other)
        ).status_code == 404
        assert (
            await client.put(
                f"/v1/chart-workspaces/{workspace_id}",
                headers=other,
                json={"name": "Stolen", "symbol": "BTCUSDT", "interval": "1m", "indicators": []},
            )
        ).status_code == 404
        assert (
            await client.delete(f"/v1/chart-workspaces/{workspace_id}", headers=other)
        ).status_code == 404

    async def test_create_requires_tenant_and_idempotency_key(
        self, client: AsyncClient
    ) -> None:
        payload = {"name": "No tenant", "symbol": "BTCUSDT"}
        assert (
            await client.post("/v1/chart-workspaces", json=payload)
        ).status_code == 401
        assert (
            await client.post("/v1/chart-workspaces", headers=HEADERS, json=payload)
        ).status_code == 400

    async def test_invalid_workspace_is_rejected(self, client: AsyncClient) -> None:
        response = await client.post(
            "/v1/chart-workspaces",
            headers={**HEADERS, "Idempotency-Key": "bad-workspace"},
            json={"name": "Bad", "symbol": "BTCUSDT", "interval": "2m", "indicators": []},
        )

        assert response.status_code == 422
