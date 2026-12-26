"""Saved screener screens: tenant-owned filter sets over the command API."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.domain.commands import CreateScreenerScreen, RenameScreenerScreen
from app.domain.errors import NotFoundError, ValidationError
from app.domain.service import CommandService

TENANT = "11111111-1111-1111-1111-111111111111"
OTHER_TENANT = "22222222-2222-2222-2222-222222222222"
HEADERS = {"X-Tenant-Id": TENANT, "X-Tenant-Slug": "test"}


class TestScreenerScreenService:
    async def test_create_stores_the_filters(self, repo, publisher) -> None:
        screen_id = await CommandService(repo, publisher).create_screener_screen(
            CreateScreenerScreen(
                tenant_id=TENANT,
                idempotency_key="screen-key",
                name="  Oversold  ",
                filters={"interval": "1h", "sigma": 2},
            )
        )

        screen = repo.screener_screens[screen_id]
        assert screen.name == "Oversold"
        assert screen.filters == {"interval": "1h", "sigma": 2}
        assert screen.tenant_id == TENANT

    async def test_create_is_idempotent(self, repo, publisher) -> None:
        command = CreateScreenerScreen(
            tenant_id=TENANT,
            idempotency_key="screen-key",
            name="Oversold",
            filters={},
        )
        service = CommandService(repo, publisher)

        first = await service.create_screener_screen(command)
        second = await service.create_screener_screen(command)

        assert first == second
        assert len(repo.screener_screens) == 1

    async def test_blank_name_is_rejected(self, repo, publisher) -> None:
        with pytest.raises(ValidationError, match="name"):
            await CommandService(repo, publisher).create_screener_screen(
                CreateScreenerScreen(
                    tenant_id=TENANT,
                    idempotency_key="screen-key",
                    name="   ",
                    filters={},
                )
            )

    async def test_list_is_tenant_scoped(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        for index, tenant in enumerate((TENANT, OTHER_TENANT)):
            await service.create_screener_screen(
                CreateScreenerScreen(
                    tenant_id=tenant,
                    idempotency_key=f"screen-{index}",
                    name=f"screen-{index}",
                    filters={},
                )
            )

        mine = await service.list_screener_screens(TENANT)

        assert [screen.name for screen in mine] == ["screen-0"]

    async def test_delete_is_tenant_scoped(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        screen_id = await service.create_screener_screen(
            CreateScreenerScreen(
                tenant_id=TENANT,
                idempotency_key="screen-key",
                name="Oversold",
                filters={},
            )
        )

        with pytest.raises(NotFoundError):
            await service.delete_screener_screen(OTHER_TENANT, screen_id)

        await service.delete_screener_screen(TENANT, screen_id)
        assert repo.screener_screens == {}

    async def test_rename_updates_name_and_is_scoped(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        screen_id = await service.create_screener_screen(
            CreateScreenerScreen(
                tenant_id=TENANT,
                idempotency_key="screen-key",
                name="Oversold",
                filters={"interval": "1h"},
            )
        )

        renamed = await service.rename_screener_screen(
            RenameScreenerScreen(tenant_id=TENANT, screen_id=screen_id, name="  Momentum  ")
        )
        assert renamed.name == "Momentum"
        assert repo.screener_screens[screen_id].name == "Momentum"

        with pytest.raises(NotFoundError):
            await service.rename_screener_screen(
                RenameScreenerScreen(tenant_id=OTHER_TENANT, screen_id=screen_id, name="Nope")
            )

        with pytest.raises(ValidationError, match="name"):
            await service.rename_screener_screen(
                RenameScreenerScreen(tenant_id=TENANT, screen_id=screen_id, name="   ")
            )


class TestScreenerScreenRoutes:
    async def test_create_list_delete_roundtrip(self, client: AsyncClient) -> None:
        created = await client.post(
            "/v1/screener-screens",
            headers={**HEADERS, "Idempotency-Key": "screen-route"},
            json={"name": "Oversold", "filters": {"interval": "1h", "sigma": 2}},
        )
        assert created.status_code == 201
        screen_id = created.json()["id"]

        listed = await client.get("/v1/screener-screens", headers=HEADERS)
        assert listed.status_code == 200
        assert [row["name"] for row in listed.json()] == ["Oversold"]
        assert listed.json()[0]["filters"] == {"interval": "1h", "sigma": 2}

        deleted = await client.delete(
            f"/v1/screener-screens/{screen_id}", headers=HEADERS
        )
        assert deleted.status_code == 204

        listed = await client.get("/v1/screener-screens", headers=HEADERS)
        assert listed.json() == []

    async def test_another_tenants_screen_is_invisible(self, client: AsyncClient) -> None:
        created = await client.post(
            "/v1/screener-screens",
            headers={**HEADERS, "Idempotency-Key": "screen-route"},
            json={"name": "Oversold", "filters": {}},
        )
        screen_id = created.json()["id"]

        listed = await client.get(
            "/v1/screener-screens", headers={"X-Tenant-Id": OTHER_TENANT}
        )
        assert listed.json() == []

        deleted = await client.delete(
            f"/v1/screener-screens/{screen_id}",
            headers={"X-Tenant-Id": OTHER_TENANT},
        )
        assert deleted.status_code == 404

    async def test_patch_rename_screen(self, client: AsyncClient) -> None:
        created = await client.post(
            "/v1/screener-screens",
            headers={**HEADERS, "Idempotency-Key": "screen-route"},
            json={"name": "Oversold", "filters": {"interval": "1h"}},
        )
        screen_id = created.json()["id"]

        renamed = await client.patch(
            f"/v1/screener-screens/{screen_id}",
            headers=HEADERS,
            json={"name": "Renamed"},
        )
        assert renamed.status_code == 200
        assert renamed.json()["name"] == "Renamed"

        listed = await client.get("/v1/screener-screens", headers=HEADERS)
        assert listed.json()[0]["name"] == "Renamed"

        missing = await client.patch(
            "/v1/screener-screens/00000000-0000-0000-0000-000000000000",
            headers=HEADERS,
            json={"name": "Nope"},
        )
        assert missing.status_code == 404

        other = await client.patch(
            f"/v1/screener-screens/{screen_id}",
            headers={"X-Tenant-Id": OTHER_TENANT},
            json={"name": "Nope"},
        )
        assert other.status_code == 404


class TestScreenerScreenDuplicate:
    async def test_duplicate_copies_screen(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        screen_id = await service.create_screener_screen(
            CreateScreenerScreen(
                tenant_id=TENANT,
                idempotency_key="screen-key",
                name="Oversold",
                filters={"interval": "1h", "sigma": 2},
            )
        )
        new_id = await service.duplicate_screener_screen(TENANT, screen_id, "dup-key")
        assert new_id != screen_id
        copy = repo.screener_screens[new_id]
        assert copy.name == "Copy of Oversold"
        assert copy.filters == {"interval": "1h", "sigma": 2}

    async def test_duplicate_is_idempotent(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        screen_id = await service.create_screener_screen(
            CreateScreenerScreen(
                tenant_id=TENANT, idempotency_key="screen-key", name="Oversold", filters={}
            )
        )
        first = await service.duplicate_screener_screen(TENANT, screen_id, "dup-key")
        second = await service.duplicate_screener_screen(TENANT, screen_id, "dup-key")
        assert first == second

    async def test_duplicate_rejects_foreign(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        screen_id = await service.create_screener_screen(
            CreateScreenerScreen(
                tenant_id=TENANT, idempotency_key="screen-key", name="Oversold", filters={}
            )
        )
        with pytest.raises(NotFoundError):
            await service.duplicate_screener_screen(OTHER_TENANT, screen_id, "dup-key")

    async def test_duplicate_route(self, client: AsyncClient) -> None:
        created = await client.post(
            "/v1/screener-screens",
            headers={**HEADERS, "Idempotency-Key": "screen-dup-src"},
            json={"name": "Oversold", "filters": {"interval": "1h"}},
        )
        screen_id = created.json()["id"]

        dup = await client.post(
            f"/v1/screener-screens/{screen_id}/duplicate",
            headers={**HEADERS, "Idempotency-Key": "screen-dup"},
        )
        assert dup.status_code == 201
        new_id = dup.json()["id"]
        assert new_id != screen_id

        dup2 = await client.post(
            f"/v1/screener-screens/{screen_id}/duplicate",
            headers={**HEADERS, "Idempotency-Key": "screen-dup"},
        )
        assert dup2.json()["id"] == new_id

        missing = await client.post(
            "/v1/screener-screens/nope/duplicate",
            headers={**HEADERS, "Idempotency-Key": "screen-dup-missing"},
        )
        assert missing.status_code == 404
