"""Trade-journal chart notes: service rules, tenant scoping, and routes."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.domain.commands import CreateChartNote, UpdateChartNote
from app.domain.errors import NotFoundError, ValidationError
from app.domain.service import CommandService
from tests.conftest import TENANT_ID

TENANT = TENANT_ID
OTHER_TENANT = "22222222-2222-2222-2222-222222222222"
HEADERS = {"X-Tenant-Id": TENANT, "X-Tenant-Slug": "test"}


def command(**overrides: object) -> CreateChartNote:
    values: dict[str, object] = {
        "tenant_id": TENANT,
        "idempotency_key": "note-key",
        "symbol": " btcusdt ",
        "interval": "5m",
        "open_time_ms": 60_000,
        "price": 50_000.5,
        "note": "  Breakout retest ",
        "tag": " Setup ",
    }
    values.update(overrides)
    return CreateChartNote(**values)  # type: ignore[arg-type]


class TestNoteService:
    async def test_create_normalizes_the_anchor_and_text(self, repo, publisher) -> None:
        note_id = await CommandService(repo, publisher).create_chart_note(command())

        note = repo.chart_notes[note_id]
        assert note.symbol == "BTCUSDT"
        assert note.interval == "5m"
        assert note.open_time_ms == 60_000
        assert note.price == 50_000.5
        assert note.note == "Breakout retest"
        assert note.tag == "setup"

    async def test_create_is_idempotent(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        first = await service.create_chart_note(command())
        second = await service.create_chart_note(command())

        assert first == second
        assert len(repo.chart_notes) == 1

    @pytest.mark.parametrize(
        ("overrides", "message"),
        [
            ({"note": "   "}, "note must not be empty"),
            ({"note": "x" * 1001}, "at most 1000"),
            ({"tag": "t" * 33}, "at most 32"),
            ({"interval": "2m"}, "interval must be one of"),
            ({"price": -1}, "price must not be negative"),
            ({"open_time_ms": -1}, "open_time_ms must not be negative"),
            ({"symbol": "   "}, "symbol is required"),
        ],
    )
    async def test_create_validates_input(
        self, repo, publisher, overrides: dict[str, object], message: str
    ) -> None:
        with pytest.raises(ValidationError, match=message):
            await CommandService(repo, publisher).create_chart_note(
                command(**overrides)
            )

    async def test_reads_updates_and_deletes_are_tenant_scoped(
        self, repo, publisher
    ) -> None:
        service = CommandService(repo, publisher)
        note_id = await service.create_chart_note(command())

        with pytest.raises(NotFoundError):
            await service.get_chart_note(OTHER_TENANT, note_id)
        with pytest.raises(NotFoundError):
            await service.delete_chart_note(OTHER_TENANT, note_id)
        with pytest.raises(NotFoundError):
            await service.update_chart_note(
                UpdateChartNote(
                    tenant_id=OTHER_TENANT, note_id=note_id, note="Stolen"
                )
            )

        updated = await service.update_chart_note(
            UpdateChartNote(
                tenant_id=TENANT,
                note_id=note_id,
                note="  Failed breakout ",
                tag=" Mistake ",
            )
        )
        assert updated.note == "Failed breakout"
        assert updated.tag == "mistake"
        # The anchor is not editable.
        assert updated.open_time_ms == 60_000
        assert updated.price == 50_000.5

        assert [n.id for n in await service.list_chart_notes(TENANT)] == [note_id]
        assert await service.list_chart_notes(OTHER_TENANT) == []

        await service.delete_chart_note(TENANT, note_id)
        assert note_id not in repo.chart_notes

    async def test_list_filters_by_series(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        btc = await service.create_chart_note(command())
        eth = await service.create_chart_note(
            command(
                idempotency_key="eth-note",
                symbol="ETHUSDT",
                interval="1h",
                open_time_ms=120_000,
            )
        )

        assert [n.id for n in await service.list_chart_notes(TENANT, "btcusdt")] == [btc]
        assert [n.id for n in await service.list_chart_notes(TENANT, None, "1h")] == [eth]
        assert [n.id for n in await service.list_chart_notes(TENANT, "BTCUSDT", "1h")] == []

    async def test_list_rejects_an_unsupported_interval(self, repo, publisher) -> None:
        with pytest.raises(ValidationError, match="interval must be one of"):
            await CommandService(repo, publisher).list_chart_notes(
                TENANT, None, "2m"
            )


class TestNoteRoutes:
    async def test_create_list_get_update_delete(self, client: AsyncClient) -> None:
        headers = {**HEADERS, "Idempotency-Key": "route-note"}
        payload = {
            "symbol": "btcusdt",
            "interval": "1m",
            "open_time_ms": 60_000,
            "price": 50_000,
            "note": "Watching the retest",
            "tag": "Setup",
        }
        first = await client.post("/v1/chart-notes", headers=headers, json=payload)
        second = await client.post("/v1/chart-notes", headers=headers, json=payload)
        assert first.status_code == second.status_code == 201
        note_id = first.json()["id"]
        assert second.json()["id"] == note_id

        listing = await client.get("/v1/chart-notes", headers=HEADERS)
        assert listing.status_code == 200
        assert [row["id"] for row in listing.json()] == [note_id]
        assert listing.json()[0]["symbol"] == "BTCUSDT"
        assert listing.json()[0]["tag"] == "setup"

        filtered = await client.get(
            "/v1/chart-notes", params={"symbol": "ETHUSDT"}, headers=HEADERS
        )
        assert filtered.json() == []

        one = await client.get(f"/v1/chart-notes/{note_id}", headers=HEADERS)
        assert one.status_code == 200
        assert one.json()["note"] == "Watching the retest"

        updated = await client.put(
            f"/v1/chart-notes/{note_id}",
            headers=HEADERS,
            json={"note": "Rejected at resistance", "tag": "mistake"},
        )
        assert updated.status_code == 200
        assert updated.json()["note"] == "Rejected at resistance"
        assert updated.json()["tag"] == "mistake"
        assert updated.json()["open_time_ms"] == 60_000

        deleted = await client.delete(f"/v1/chart-notes/{note_id}", headers=HEADERS)
        assert deleted.status_code == 204
        missing = await client.get(f"/v1/chart-notes/{note_id}", headers=HEADERS)
        assert missing.status_code == 404

    async def test_other_tenant_cannot_read_update_or_delete(
        self, client: AsyncClient
    ) -> None:
        created = await client.post(
            "/v1/chart-notes",
            headers={**HEADERS, "Idempotency-Key": "tenant-note"},
            json={
                "symbol": "BTCUSDT",
                "interval": "1m",
                "open_time_ms": 0,
                "price": 1,
                "note": "Mine",
            },
        )
        note_id = created.json()["id"]
        other = {"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"}

        assert (
            await client.get(f"/v1/chart-notes/{note_id}", headers=other)
        ).status_code == 404
        assert (
            await client.put(
                f"/v1/chart-notes/{note_id}", headers=other, json={"note": "Stolen"}
            )
        ).status_code == 404
        assert (
            await client.delete(f"/v1/chart-notes/{note_id}", headers=other)
        ).status_code == 404

    async def test_create_requires_tenant_and_idempotency_key(
        self, client: AsyncClient
    ) -> None:
        payload = {
            "symbol": "BTCUSDT",
            "interval": "1m",
            "open_time_ms": 0,
            "price": 1,
            "note": "No tenant",
        }
        assert (await client.post("/v1/chart-notes", json=payload)).status_code == 401
        assert (
            await client.post("/v1/chart-notes", headers=HEADERS, json=payload)
        ).status_code == 400

    async def test_invalid_note_is_rejected(self, client: AsyncClient) -> None:
        response = await client.post(
            "/v1/chart-notes",
            headers={**HEADERS, "Idempotency-Key": "bad-note"},
            json={
                "symbol": "BTCUSDT",
                "interval": "2m",
                "open_time_ms": -1,
                "price": -5,
                "note": "",
            },
        )

        assert response.status_code == 422
