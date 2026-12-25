"""Watchlist import: CSV/JSON parsing, validation, tenant scoping, and route."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.domain import watchlist_import
from app.domain.models import Watchlist

DEMO_TENANT = "11111111-2222-3333-4444-555555555555"
HEADERS = {"X-Tenant-Id": DEMO_TENANT, "X-Tenant-Slug": "demo"}


def test_parse_json_object_dedupes_and_uppercases() -> None:
    name, symbols = watchlist_import.parse(
        '{"name": "Majors", "symbols": ["btcusdt", "ETHUSDT", "btcUSDT"]}'
    )
    assert name == "Majors"
    assert symbols == ["BTCUSDT", "ETHUSDT"]


def test_parse_json_string_and_array() -> None:
    assert watchlist_import.parse(
        '{"name": "Majors", "symbols": "btcusdt, ethusdt"}'
    ) == ("Majors", ["BTCUSDT", "ETHUSDT"])
    assert watchlist_import.parse('["SOLUSDT", "btcusdt"]', name="Alts") == (
        "Alts",
        ["SOLUSDT", "BTCUSDT"],
    )


def test_parse_plain_csv_with_name_header() -> None:
    assert watchlist_import.parse("name, Majors\nBTCUSDT\nethusdt,BTCUSDT") == (
        "Majors",
        ["BTCUSDT", "ETHUSDT"],
    )


def test_parse_round_trips_exported_csv() -> None:
    exported = (
        "watchlist_id,watchlist,symbol\n"
        "wl-1,Majors,BTCUSDT\n"
        "wl-1,Majors,ETHUSDT\n"
    )
    assert watchlist_import.parse(exported, fmt="csv") == ("Majors", ["BTCUSDT", "ETHUSDT"])


def test_parse_rejects_invalid_input() -> None:
    with pytest.raises(ValueError, match="at least one symbol"):
        watchlist_import.parse("[]", name="Empty")
    with pytest.raises(ValueError, match="invalid symbol"):
        watchlist_import.parse('{"name": "X", "symbols": ["BAD SYMBOL!"]}')
    with pytest.raises(ValueError, match="at most 50"):
        watchlist_import.parse(
            '{"name": "X", "symbols": [' + ",".join(f'"S{i}"' for i in range(51)) + "]}"
        )
    with pytest.raises(ValueError, match="watchlist name"):
        watchlist_import.parse("BTCUSDT\nETHUSDT")
    with pytest.raises(ValueError, match="format"):
        watchlist_import.parse("BTCUSDT", fmt="xml")


async def test_import_route_creates_tenant_watchlist(client: AsyncClient, db) -> None:
    resp = await client.post(
        "/v1/watchlists/import",
        headers={**HEADERS, "Idempotency-Key": "import-1"},
        json={"content": "name, Majors\nBTCUSDT\nethusdt\nbtcusdt"},
    )
    assert resp.status_code == 201
    watchlist_id = resp.json()["id"]

    async with db[0]() as session:
        row = await session.get(Watchlist, watchlist_id)
        assert row is not None
        assert row.tenant_id == DEMO_TENANT
        assert row.name == "Majors"
        assert row.symbols == ["BTCUSDT", "ETHUSDT"]

    listed = await client.get("/v1/watchlists", headers=HEADERS)
    assert any(item["id"] == watchlist_id for item in listed.json())


async def test_import_route_requires_tenant_and_idempotency(client: AsyncClient) -> None:
    body = {"content": '{"name": "M", "symbols": ["BTCUSDT"]}'}
    assert (await client.post("/v1/watchlists/import", json=body)).status_code == 401
    assert (
        await client.post("/v1/watchlists/import", headers=HEADERS, json=body)
    ).status_code == 400


async def test_import_route_rejects_bad_symbols(client: AsyncClient) -> None:
    resp = await client.post(
        "/v1/watchlists/import",
        headers={**HEADERS, "Idempotency-Key": "import-bad"},
        json={"content": '{"name": "M", "symbols": ["BTC USDT"]}'},
    )
    assert resp.status_code == 422
    assert "invalid symbol" in resp.json()["detail"]
