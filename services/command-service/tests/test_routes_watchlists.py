"""Route tests for the watchlist CRUD endpoints.

Runs the real SQLAlchemy models against an in-memory SQLite database through
the same session factory the app uses, so tenant scoping and 404 semantics are
exercised against actual queries rather than fakes.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from app.domain.models import AlertRule, Watchlist

DEMO_TENANT = "11111111-2222-3333-4444-555555555555"
OTHER_TENANT = "22222222-2222-2222-2222-222222222222"

HEADERS = {"X-Tenant-Id": DEMO_TENANT, "X-Tenant-Slug": "demo"}


def _watchlist(watchlist_id: str, tenant: str, name: str, symbols: list[str]) -> Watchlist:
    return Watchlist(
        id=watchlist_id,
        tenant_id=tenant,
        name=name,
        symbols=symbols,
        created_at=datetime(2026, 6, 1, tzinfo=UTC),
    )


async def _seed(db: Any, *watchlists: Watchlist) -> None:
    async with db[0]() as session:
        for wl in watchlists:
            session.add(wl)
        await session.commit()


async def test_list_watchlists_requires_tenant(client: AsyncClient) -> None:
    resp = await client.get("/v1/watchlists")
    assert resp.status_code == 401


async def test_create_watchlist_returns_201_and_is_idempotent(client, db) -> None:
    headers = {**HEADERS, "Idempotency-Key": "wl-key"}
    payload = {"name": "Majors", "symbols": ["btcusdt"]}

    first = await client.post("/v1/watchlists", headers=headers, json=payload)
    second = await client.post("/v1/watchlists", headers=headers, json=payload)

    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    async with db[0]() as session:
        rows = (await session.scalars(select(Watchlist))).all()
    assert len(rows) == 1
    assert rows[0].symbols == ["BTCUSDT"]


async def test_create_watchlist_blank_name_returns_422(client) -> None:
    resp = await client.post(
        "/v1/watchlists",
        headers={**HEADERS, "Idempotency-Key": "k"},
        json={"name": "  ", "symbols": []},
    )

    assert resp.status_code == 422
    assert resp.json() == {"detail": "watchlist name must not be empty"}


async def test_list_watchlists_empty(client: AsyncClient, db) -> None:
    await _seed(db)
    resp = await client.get("/v1/watchlists", headers=HEADERS)
    assert resp.status_code == 200
    assert resp.json() == []


async def test_list_watchlists_returns_seeded_rows(
    client: AsyncClient, db
) -> None:
    await _seed(
        db,
        _watchlist("wl-1", DEMO_TENANT, "Majors", ["BTCUSDT"]),
        _watchlist("wl-2", OTHER_TENANT, "Theirs", ["ETHUSDT"]),
    )
    resp = await client.get("/v1/watchlists", headers=HEADERS)
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 1
    assert body[0]["name"] == "Majors"
    assert body[0]["symbols"] == ["BTCUSDT"]


async def test_get_watchlist_by_id(client: AsyncClient, db) -> None:
    await _seed(db, _watchlist("wl-1", DEMO_TENANT, "Majors", ["BTCUSDT"]))
    resp = await client.get("/v1/watchlists/wl-1", headers=HEADERS)
    assert resp.status_code == 200
    assert resp.json()["name"] == "Majors"


async def test_get_other_tenants_watchlist_returns_404(
    client: AsyncClient, db
) -> None:
    await _seed(
        db, _watchlist("wl-9", OTHER_TENANT, "Theirs", ["BTCUSDT"])
    )
    resp = await client.get("/v1/watchlists/wl-9", headers=HEADERS)
    assert resp.status_code == 404
    assert resp.json() == {"detail": "watchlist not found"}


async def test_update_watchlist(client: AsyncClient, db) -> None:
    await _seed(db, _watchlist("wl-1", DEMO_TENANT, "Majors", ["BTCUSDT"]))
    resp = await client.put(
        "/v1/watchlists/wl-1",
        headers=HEADERS,
        json={"name": "Renamed", "symbols": ["ethusdt", "solusdt"]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["name"] == "Renamed"
    assert body["symbols"] == ["ETHUSDT", "SOLUSDT"]


async def test_update_other_tenants_watchlist_returns_404(
    client: AsyncClient, db
) -> None:
    await _seed(
        db, _watchlist("wl-9", OTHER_TENANT, "Theirs", ["BTCUSDT"])
    )
    resp = await client.put(
        "/v1/watchlists/wl-9", headers=HEADERS, json={"name": "X", "symbols": []}
    )
    assert resp.status_code == 404
    assert resp.json() == {"detail": "watchlist not found"}


async def test_update_watchlist_blank_name_returns_422(
    client: AsyncClient, db
) -> None:
    await _seed(db, _watchlist("wl-1", DEMO_TENANT, "Majors", ["BTCUSDT"]))
    resp = await client.put(
        "/v1/watchlists/wl-1", headers=HEADERS, json={"name": "  ", "symbols": []}
    )
    assert resp.status_code == 422
    assert resp.json() == {"detail": "watchlist name must not be empty"}


async def test_delete_watchlist_returns_204(
    client: AsyncClient, db
) -> None:
    await _seed(db, _watchlist("wl-1", DEMO_TENANT, "Majors", ["BTCUSDT"]))
    resp = await client.delete("/v1/watchlists/wl-1", headers=HEADERS)
    assert resp.status_code == 204

    async with db[0]() as session:
        result = await session.execute(select(Watchlist).where(Watchlist.id == "wl-1"))
        assert result.scalar_one_or_none() is None


async def test_delete_other_tenants_watchlist_returns_404(
    client: AsyncClient, db
) -> None:
    await _seed(
        db, _watchlist("wl-9", OTHER_TENANT, "Theirs", ["BTCUSDT"])
    )
    resp = await client.delete("/v1/watchlists/wl-9", headers=HEADERS)
    assert resp.status_code == 404
    assert resp.json() == {"detail": "watchlist not found"}


# ---------------------------------------------------------------------------
# Phase 5: alert rule delete route
# ---------------------------------------------------------------------------


async def test_delete_alert_rule_returns_204(client: AsyncClient, db) -> None:

    async with db[0]() as session:
        session.add(
            AlertRule(
                id="rule-1",
                tenant_id=DEMO_TENANT,
                symbol="BTCUSDT",
                comparator="above",
                threshold=5.0,
                interval="1m",
                cooldown_seconds=300,
                status="active",
            )
        )
        await session.commit()

    resp = await client.delete("/v1/alert-rules/rule-1", headers=HEADERS)
    assert resp.status_code == 204


async def test_delete_other_tenants_alert_rule_returns_404(
    client: AsyncClient, db
) -> None:

    async with db[0]() as session:
        session.add(
            AlertRule(
                id="rule-9",
                tenant_id=OTHER_TENANT,
                symbol="BTCUSDT",
                comparator="above",
                threshold=5.0,
                interval="1m",
                cooldown_seconds=300,
                status="active",
            )
        )
        await session.commit()

    resp = await client.delete("/v1/alert-rules/rule-9", headers=HEADERS)
    assert resp.status_code == 404
    assert resp.json() == {"detail": "alert rule not found"}


async def test_export_watchlist_csv(client: AsyncClient, db) -> None:
    await _seed(db, _watchlist("wl-1", DEMO_TENANT, "Majors", ["BTCUSDT", "ETHUSDT"]))
    resp = await client.get("/v1/watchlists/wl-1/export?format=csv", headers=HEADERS)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert "attachment;" in resp.headers["content-disposition"]
    body = resp.text
    assert "watchlist_id,watchlist,symbol" in body
    assert "BTCUSDT" in body
    assert "ETHUSDT" in body


async def test_export_watchlist_json(client: AsyncClient, db) -> None:
    await _seed(db, _watchlist("wl-1", DEMO_TENANT, "Majors", ["BTCUSDT"]))
    resp = await client.get("/v1/watchlists/wl-1/export?format=json", headers=HEADERS)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
    payload = resp.json()
    assert payload["name"] == "Majors"
    assert payload["symbols"] == ["BTCUSDT"]
    assert payload["rows"][0]["symbol"] == "BTCUSDT"


async def test_export_watchlist_other_tenant_returns_404(client: AsyncClient, db) -> None:
    await _seed(db, _watchlist("wl-9", OTHER_TENANT, "Theirs", ["BTCUSDT"]))
    resp = await client.get("/v1/watchlists/wl-9/export?format=csv", headers=HEADERS)
    assert resp.status_code == 404


async def test_duplicate_watchlist_copies_name_and_symbols(client: AsyncClient, db) -> None:
    await _seed(db, _watchlist("wl-dup-1", DEMO_TENANT, "Majors", ["BTCUSDT", "ETHUSDT"]))
    resp = await client.post(
        "/v1/watchlists/wl-dup-1/duplicate",
        headers={**HEADERS, "Idempotency-Key": "dup-watchlist-1"},
    )
    assert resp.status_code == 201
    new_id = resp.json()["id"]
    assert new_id != "wl-dup-1"

    listed = await client.get("/v1/watchlists", headers=HEADERS)
    assert listed.status_code == 200
    names = {w["name"] for w in listed.json()}
    assert "Copy of Majors" in names
    copy = next(w for w in listed.json() if w["id"] == new_id)
    assert copy["symbols"] == ["BTCUSDT", "ETHUSDT"]
    assert copy["tenant_id"] == DEMO_TENANT


async def test_duplicate_watchlist_other_tenant_returns_404(client: AsyncClient, db) -> None:
    await _seed(db, _watchlist("wl-dup-9", OTHER_TENANT, "Theirs", ["BTCUSDT"]))
    resp = await client.post(
        "/v1/watchlists/wl-dup-9/duplicate",
        headers={**HEADERS, "Idempotency-Key": "dup-watchlist-9"},
    )
    assert resp.status_code == 404


async def test_duplicate_watchlist_is_idempotent(client: AsyncClient, db) -> None:
    await _seed(db, _watchlist("wl-dup-2", DEMO_TENANT, "Majors", ["BTCUSDT"]))
    headers = {**HEADERS, "Idempotency-Key": "dup-watchlist-2"}
    first = await client.post("/v1/watchlists/wl-dup-2/duplicate", headers=headers)
    second = await client.post("/v1/watchlists/wl-dup-2/duplicate", headers=headers)
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]

async def test_merge_watchlist_symbols_adds_and_dedupes(client: AsyncClient, db) -> None:
    await _seed(db, _watchlist("wl-merge-1", DEMO_TENANT, "Majors", ["BTCUSDT"]))
    resp = await client.post(
        "/v1/watchlists/wl-merge-1/symbols",
        headers=HEADERS,
        json={"symbols": ["ethusdt", "BTCUSDT", "SOLUSDT"]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["symbols"] == ["BTCUSDT", "ETHUSDT", "SOLUSDT"]


async def test_merge_watchlist_symbols_other_tenant_returns_404(client: AsyncClient, db) -> None:
    await _seed(db, _watchlist("wl-merge-2", OTHER_TENANT, "Theirs", ["BTCUSDT"]))
    resp = await client.post(
        "/v1/watchlists/wl-merge-2/symbols",
        headers=HEADERS,
        json={"symbols": ["ETHUSDT"]},
    )
    assert resp.status_code == 404



async def test_remove_watchlist_symbols_removes_and_ignores_missing(client: AsyncClient, db) -> None:
    await _seed(db, _watchlist("wl-rm-1", DEMO_TENANT, "Majors", ["BTCUSDT", "ETHUSDT", "SOLUSDT"]))
    resp = await client.post(
        "/v1/watchlists/wl-rm-1/symbols/remove",
        headers=HEADERS,
        json={"symbols": ["ethusdt", "XRPUSDT"]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["symbols"] == ["BTCUSDT", "SOLUSDT"]


async def test_remove_watchlist_symbols_other_tenant_returns_404(client: AsyncClient, db) -> None:
    await _seed(db, _watchlist("wl-rm-2", OTHER_TENANT, "Theirs", ["BTCUSDT"]))
    resp = await client.post(
        "/v1/watchlists/wl-rm-2/symbols/remove",
        headers=HEADERS,
        json={"symbols": ["BTCUSDT"]},
    )
    assert resp.status_code == 404

async def test_bulk_delete_watchlists_deletes_owned_and_skips_missing(client: AsyncClient, db) -> None:
    await _seed(db, _watchlist("wl-bd-1", DEMO_TENANT, "A", ["BTCUSDT"]))
    await _seed(db, _watchlist("wl-bd-2", DEMO_TENANT, "B", ["ETHUSDT"]))
    await _seed(db, _watchlist("wl-bd-other", OTHER_TENANT, "Theirs", ["XRPUSDT"]))
    resp = await client.post(
        "/v1/watchlists/bulk-delete",
        headers=HEADERS,
        json={"watchlist_ids": ["wl-bd-1", "wl-bd-2", "missing", "wl-bd-other"]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert set(body["deleted"]) == {"wl-bd-1", "wl-bd-2"}
    assert set(body["skipped"]) == {"missing", "wl-bd-other"}

    async with db[0]() as session:
        assert await session.get(Watchlist, "wl-bd-1") is None
        assert await session.get(Watchlist, "wl-bd-2") is None
        assert await session.get(Watchlist, "wl-bd-other") is not None



async def test_rename_watchlist_updates_name_only(client: AsyncClient, db) -> None:
    await _seed(db, _watchlist("wl-ren-1", DEMO_TENANT, "Old", ["BTCUSDT", "ETHUSDT"]))
    resp = await client.patch(
        "/v1/watchlists/wl-ren-1",
        headers=HEADERS,
        json={"name": "Renamed"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["name"] == "Renamed"
    assert body["symbols"] == ["BTCUSDT", "ETHUSDT"]

    async with db[0]() as session:
        row = await session.get(Watchlist, "wl-ren-1")
    assert row is not None
    assert row.name == "Renamed"
    assert row.symbols == ["BTCUSDT", "ETHUSDT"]


async def test_rename_watchlist_blank_name_returns_422(client: AsyncClient, db) -> None:
    await _seed(db, _watchlist("wl-ren-2", DEMO_TENANT, "Old", ["BTCUSDT"]))
    resp = await client.patch(
        "/v1/watchlists/wl-ren-2",
        headers=HEADERS,
        json={"name": "   "},
    )
    assert resp.status_code == 422
    assert resp.json() == {"detail": "watchlist name must not be empty"}


async def test_rename_watchlist_other_tenant_returns_404(client: AsyncClient, db) -> None:
    await _seed(db, _watchlist("wl-ren-3", OTHER_TENANT, "Theirs", ["BTCUSDT"]))
    resp = await client.patch(
        "/v1/watchlists/wl-ren-3",
        headers=HEADERS,
        json={"name": "Hacked"},
    )
    assert resp.status_code == 404

    async with db[0]() as session:
        row = await session.get(Watchlist, "wl-ren-3")
    assert row is not None
    assert row.name == "Theirs"
