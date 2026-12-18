"""Read-only share links: signed tokens, expiry, revocation, and routes."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.domain.commands import CreateShareLink
from app.domain.errors import NotFoundError, ValidationError
from app.domain.service import CommandService
from app.domain.share import sign, verify
from tests.conftest import TENANT_ID

TENANT = TENANT_ID
OTHER_TENANT = "22222222-2222-2222-2222-222222222222"
HEADERS = {"X-Tenant-Id": TENANT, "X-Tenant-Slug": "test"}
SECRET = "share-secret"


def command(**overrides: object) -> CreateShareLink:
    values: dict[str, object] = {
        "tenant_id": TENANT,
        "idempotency_key": "share-key",
        "target_type": "watchlist",
        "target_id": "wl-1",
        "title": "  Core assets ",
        "snapshot": {"name": "Core assets", "symbols": ["BTCUSDT"]},
    }
    values.update(overrides)
    return CreateShareLink(**values)  # type: ignore[arg-type]


class TestShareToken:
    def test_sign_and_verify_round_trip(self) -> None:
        token = sign("abc-123", SECRET)

        assert token.startswith("abc-123.")
        assert verify(token, SECRET) == "abc-123"

    @pytest.mark.parametrize(
        "token",
        [
            "abc-123.deadbeef",
            "other-id." + sign("abc-123", SECRET).split(".", 1)[1],
            "no-dot",
            ".only-signature",
        ],
    )
    def test_tampered_or_malformed_tokens_are_rejected(self, token: str) -> None:
        assert verify(token, SECRET) is None

    def test_a_different_secret_does_not_verify(self) -> None:
        assert verify(sign("abc-123", SECRET), "other-secret") is None


class TestShareService:
    async def test_create_normalizes_and_sets_expiry(self, repo, publisher) -> None:
        link = await CommandService(repo, publisher).create_share_link(
            command(expires_in_days=7)
        )

        assert link.title == "Core assets"
        assert link.target_type == "watchlist"
        assert link.expires_at is not None
        assert link.revoked_at is None
        assert repo.share_links[link.id] is link

    async def test_create_is_idempotent(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        first = await service.create_share_link(command())
        second = await service.create_share_link(command())

        assert first.id == second.id
        assert len(repo.share_links) == 1

    @pytest.mark.parametrize(
        ("overrides", "message"),
        [
            ({"target_type": "everything"}, "target_type must be one of"),
            ({"title": "   "}, "title must not be empty"),
            ({"snapshot": {"blob": "x" * 70_000}}, "snapshot must be at most"),
        ],
    )
    async def test_create_validates_input(
        self, repo, publisher, overrides: dict[str, object], message: str
    ) -> None:
        with pytest.raises(ValidationError, match=message):
            await CommandService(repo, publisher).create_share_link(
                command(**overrides)
            )

    async def test_public_resolution_hides_revoked_and_expired_links(
        self, repo, publisher
    ) -> None:
        from datetime import UTC, datetime, timedelta

        service = CommandService(repo, publisher)
        live = await service.create_share_link(command())
        expired = await service.create_share_link(
            command(idempotency_key="expired", expires_in_days=1)
        )
        revoked = await service.create_share_link(command(idempotency_key="revoked"))
        expired.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await service.revoke_share_link(TENANT, revoked.id)

        assert (await service.resolve_public_share(live.id)).id == live.id
        for hidden in (expired.id, revoked.id, "missing"):
            with pytest.raises(NotFoundError):
                await service.resolve_public_share(hidden)

    async def test_list_and_revoke_are_tenant_scoped(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        link = await service.create_share_link(command())

        assert [row.id for row in await service.list_share_links(TENANT)] == [link.id]
        assert await service.list_share_links(OTHER_TENANT) == []
        with pytest.raises(NotFoundError):
            await service.revoke_share_link(OTHER_TENANT, link.id)

        await service.revoke_share_link(TENANT, link.id)
        assert repo.share_links[link.id].revoked_at is not None


class TestShareRoutes:
    async def test_share_flow_and_public_read(self, client: AsyncClient) -> None:
        created = await client.post(
            "/v1/shares",
            headers={**HEADERS, "Idempotency-Key": "route-share"},
            json={
                "target_type": "watchlist",
                "target_id": "wl-1",
                "title": "Core assets",
                "snapshot": {"name": "Core assets", "symbols": ["BTCUSDT"]},
            },
        )
        assert created.status_code == 201
        body = created.json()
        assert body["token"].startswith(body["id"] + ".")
        assert body["path"] == f"/share/{body['token']}"

        listing = await client.get("/v1/shares", headers=HEADERS)
        assert [row["id"] for row in listing.json()] == [body["id"]]

        # Public read: no tenant header at all.
        public = await client.get(f"/v1/public/shares/{body['token']}")
        assert public.status_code == 200
        assert public.json()["snapshot"] == {
            "name": "Core assets",
            "symbols": ["BTCUSDT"],
        }
        assert public.json()["title"] == "Core assets"

        tampered = await client.get(
            f"/v1/public/shares/{body['id']}.{'0' * 64}"
        )
        assert tampered.status_code == 404

        revoked = await client.delete(f"/v1/shares/{body['id']}", headers=HEADERS)
        assert revoked.status_code == 204
        assert (
            await client.get(f"/v1/public/shares/{body['token']}")
        ).status_code == 404

    async def test_public_read_is_tenant_free_but_listing_is_not(
        self, client: AsyncClient
    ) -> None:
        created = await client.post(
            "/v1/shares",
            headers={**HEADERS, "Idempotency-Key": "tenant-free"},
            json={"target_type": "chart", "title": "Chart", "snapshot": {}},
        )
        token = created.json()["token"]

        assert (await client.get(f"/v1/public/shares/{token}")).status_code == 200
        assert (await client.get("/v1/shares")).status_code == 401
