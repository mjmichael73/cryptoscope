"""Saved dashboard layouts: service rules, tenant scoping, and routes."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.domain.commands import CreateDashboardLayout, RenameDashboardLayout, UpdateDashboardLayout
from app.domain.errors import NotFoundError, ValidationError
from app.domain.service import CommandService
from tests.conftest import TENANT_ID

TENANT = TENANT_ID
OTHER_TENANT = "22222222-2222-2222-2222-222222222222"
HEADERS = {"X-Tenant-Id": TENANT, "X-Tenant-Slug": "test"}


def command(**overrides: object) -> CreateDashboardLayout:
    values: dict[str, object] = {
        "tenant_id": TENANT,
        "idempotency_key": "layout-key",
        "name": "  Morning view ",
        "symbol": " btcusdt ",
        "interval": "1h",
        "widgets": ["stats", "watchlist", "stats"],
    }
    values.update(overrides)
    return CreateDashboardLayout(**values)  # type: ignore[arg-type]


class TestDashboardLayoutService:
    async def test_create_normalizes_and_dedupes(self, repo, publisher) -> None:
        layout_id = await CommandService(repo, publisher).create_dashboard_layout(command())

        layout = repo.dashboard_layouts[layout_id]
        assert layout.name == "Morning view"
        assert layout.symbol == "BTCUSDT"
        assert layout.interval == "1h"
        assert layout.widgets == ["stats", "watchlist"]

    async def test_create_is_idempotent(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        first = await service.create_dashboard_layout(command())
        second = await service.create_dashboard_layout(command())

        assert first == second
        assert len(repo.dashboard_layouts) == 1

    async def test_duplicate_name_is_rejected_per_tenant(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        await service.create_dashboard_layout(command())
        await service.create_dashboard_layout(command(tenant_id=OTHER_TENANT, idempotency_key="other-tenant"))

        with pytest.raises(ValidationError, match="already exists"):
            await service.create_dashboard_layout(command(idempotency_key="other-key", name="Morning view"))

    @pytest.mark.parametrize(
        ("overrides", "message"),
        [
            ({"name": "   "}, "name must not be empty"),
            ({"interval": "2m"}, "interval must be one of"),
            ({"widgets": ["bogus"]}, "widget must be one of"),
            ({"widgets": []}, None),
        ],
    )
    async def test_create_validates_input(
        self, repo, publisher, overrides: dict[str, object], message: str | None
    ) -> None:
        if message is None:
            layout_id = await CommandService(repo, publisher).create_dashboard_layout(command(**overrides))
            assert repo.dashboard_layouts[layout_id].widgets  # defaults filled
            return
        with pytest.raises(ValidationError, match=message):
            await CommandService(repo, publisher).create_dashboard_layout(command(**overrides))

    async def test_reads_updates_and_deletes_are_tenant_scoped(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        layout_id = await service.create_dashboard_layout(command())

        with pytest.raises(NotFoundError):
            await service.get_dashboard_layout(OTHER_TENANT, layout_id)
        with pytest.raises(NotFoundError):
            await service.delete_dashboard_layout(OTHER_TENANT, layout_id)

        updated = await service.update_dashboard_layout(
            UpdateDashboardLayout(
                tenant_id=TENANT,
                layout_id=layout_id,
                name="Swing view",
                symbol="ethusdt",
                interval="5m",
                widgets=["top_movers"],
            )
        )
        assert updated.name == "Swing view"
        assert updated.symbol == "ETHUSDT"
        assert updated.widgets == ["top_movers"]

        assert [layout.id for layout in await service.list_dashboard_layouts(TENANT)] == [layout_id]
        assert await service.list_dashboard_layouts(OTHER_TENANT) == []

        await service.delete_dashboard_layout(TENANT, layout_id)
        assert layout_id not in repo.dashboard_layouts


class TestDashboardLayoutRoutes:
    async def test_crud_and_tenant_isolation(self, client: AsyncClient) -> None:
        headers = {**HEADERS}
        # The shared test client may enforce internal auth; include the token when configured.
        settings = client._transport.app.state.settings  # type: ignore[attr-defined]
        token = getattr(settings, "internal_auth_token", "")
        if token:
            headers["X-Internal-Auth"] = token

        create = await client.post(
            "/v1/dashboards",
            headers={**headers, "Idempotency-Key": "dash-1"},
            json={"name": "Main", "symbol": "BTCUSDT", "interval": "1h", "widgets": ["stats", "watchlist"]},
        )
        assert create.status_code == 201, create.text
        layout_id = create.json()["id"]

        listed = await client.get("/v1/dashboards", headers=headers)
        assert listed.status_code == 200
        assert [row["id"] for row in listed.json()] == [layout_id]

        foreign_headers = {"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"}
        if token:
            foreign_headers["X-Internal-Auth"] = token
        foreign = await client.get("/v1/dashboards", headers=foreign_headers)
        assert foreign.status_code == 200
        assert foreign.json() == []

        updated = await client.put(
            f"/v1/dashboards/{layout_id}",
            headers=headers,
            json={"name": "Renamed", "symbol": "ETHUSDT", "interval": "5m", "widgets": ["top_movers"]},
        )
        assert updated.status_code == 200
        assert updated.json()["name"] == "Renamed"
        assert updated.json()["symbol"] == "ETHUSDT"

        deleted = await client.delete(f"/v1/dashboards/{layout_id}", headers=headers)
        assert deleted.status_code == 204

        missing = await client.get(f"/v1/dashboards/{layout_id}", headers=headers)
        assert missing.status_code == 404


class TestDashboardLayoutDuplicate:
    async def test_rename_updates_name_only(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        layout_id = await service.create_dashboard_layout(command())

        renamed = await service.rename_dashboard_layout(
            RenameDashboardLayout(tenant_id=TENANT, layout_id=layout_id, name="  Evening  ")
        )
        assert renamed.name == "Evening"
        assert renamed.symbol == "BTCUSDT"
        assert renamed.widgets == ["stats", "watchlist"]

        with pytest.raises(NotFoundError):
            await service.rename_dashboard_layout(
                RenameDashboardLayout(tenant_id=OTHER_TENANT, layout_id=layout_id, name="Nope")
            )
        with pytest.raises(ValidationError, match="name"):
            await service.rename_dashboard_layout(
                RenameDashboardLayout(tenant_id=TENANT, layout_id=layout_id, name="   ")
            )

    async def test_duplicate_copies_layout(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        layout_id = await service.create_dashboard_layout(command())
        new_id = await service.duplicate_dashboard_layout(TENANT, layout_id, "dup-key")
        assert new_id != layout_id
        copy = repo.dashboard_layouts[new_id]
        assert copy.name == "Copy of Morning view"
        assert copy.symbol == "BTCUSDT"
        assert copy.interval == "1h"
        assert copy.widgets == ["stats", "watchlist"]

    async def test_duplicate_is_idempotent(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        layout_id = await service.create_dashboard_layout(command())
        first = await service.duplicate_dashboard_layout(TENANT, layout_id, "dup-key")
        second = await service.duplicate_dashboard_layout(TENANT, layout_id, "dup-key")
        assert first == second

    async def test_duplicate_rejects_foreign(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        layout_id = await service.create_dashboard_layout(command())
        with pytest.raises(NotFoundError):
            await service.duplicate_dashboard_layout(OTHER_TENANT, layout_id, "dup-key")

    async def test_duplicate_route(self, client: AsyncClient) -> None:
        headers = {**HEADERS}
        settings = client._transport.app.state.settings  # type: ignore[attr-defined]
        token = getattr(settings, "internal_auth_token", "")
        if token:
            headers["X-Internal-Auth"] = token
        create = await client.post(
            "/v1/dashboards",
            headers={**headers, "Idempotency-Key": "dash-dup-src"},
            json={"name": "Main", "symbol": "BTCUSDT", "interval": "1h", "widgets": ["stats"]},
        )
        assert create.status_code == 201
        layout_id = create.json()["id"]

        dup = await client.post(
            f"/v1/dashboards/{layout_id}/duplicate",
            headers={**headers, "Idempotency-Key": "dash-dup"},
        )
        assert dup.status_code == 201
        new_id = dup.json()["id"]
        assert new_id != layout_id

        dup2 = await client.post(
            f"/v1/dashboards/{layout_id}/duplicate",
            headers={**headers, "Idempotency-Key": "dash-dup"},
        )
        assert dup2.status_code == 201
        assert dup2.json()["id"] == new_id

        missing = await client.post(
            "/v1/dashboards/nope/duplicate",
            headers={**headers, "Idempotency-Key": "dash-dup-missing"},
        )
        assert missing.status_code == 404

    async def test_rename_route(self, client: AsyncClient) -> None:
        created = await client.post(
            "/v1/dashboards",
            headers={**HEADERS, "Idempotency-Key": "dash-rename"},
            json={"name": "Main", "symbol": "BTCUSDT", "interval": "1h", "widgets": ["stats"]},
        )
        assert created.status_code == 201
        layout_id = created.json()["id"]

        renamed = await client.patch(
            f"/v1/dashboards/{layout_id}",
            headers=HEADERS,
            json={"name": "Renamed"},
        )
        assert renamed.status_code == 200
        assert renamed.json()["name"] == "Renamed"
        assert renamed.json()["symbol"] == "BTCUSDT"

        other = await client.patch(
            f"/v1/dashboards/{layout_id}",
            headers={"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"},
            json={"name": "Nope"},
        )
        assert other.status_code == 404
