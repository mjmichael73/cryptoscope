"""Route error mapping and the asset-search endpoints."""

from __future__ import annotations

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.api import routes as routes_module
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _app(repo: FakeReadRepository | None = None):
    app = create_app(Settings())
    app.state.query_service = QueryService(repo or FakeReadRepository())
    return app


async def _get(app, path: str, params: dict | None = None):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        return await client.get(
            path, params=params, headers={"X-Tenant-Id": TENANT_ID}
        )


async def test_symbols_route_lists_the_tenants_symbols():
    resp = await _get(_app(FakeReadRepository(symbols=["BTCUSDT", "ETHUSDT"])), "/v1/symbols")

    assert resp.status_code == 200
    assert resp.json() == {"symbols": ["BTCUSDT", "ETHUSDT"]}


@pytest.mark.parametrize(
    ("path", "params", "detail"),
    [
        ("/v1/candles", {"symbol": "BTCUSDT", "interval": "7m"}, "unsupported interval: 7m"),
        ("/v1/indicators", {"symbol": "BTCUSDT", "type": "nope"}, "unsupported indicator: nope"),
    ],
)
async def test_validation_errors_render_the_same_422_body(path, params, detail):
    resp = await _get(_app(), path, params)

    assert resp.status_code == 422
    assert resp.json() == {"detail": detail}


async def test_assets_search_route_serializes_coins(monkeypatch):
    async def fake_search(query, available_symbols, api_key):
        assert available_symbols == ["BTCUSDT"]
        return [
            {
                "id": "bitcoin",
                "name": "Bitcoin",
                "symbol": "BTC",
                "market_cap_rank": 1,
                "pairs": ["BTCUSDT"],
            }
        ]

    monkeypatch.setattr(routes_module, "search_assets", fake_search)

    resp = await _get(
        _app(FakeReadRepository(symbols=["BTCUSDT"])), "/v1/assets/search", {"q": "btc"}
    )

    assert resp.status_code == 200
    assert resp.json()["coins"][0]["pairs"] == ["BTCUSDT"]


async def test_assets_search_maps_provider_errors_to_502(monkeypatch):
    async def failing_search(query, available_symbols, api_key):
        raise httpx.HTTPError("provider down")

    monkeypatch.setattr(routes_module, "search_assets", failing_search)

    resp = await _get(_app(), "/v1/assets/search", {"q": "btc"})

    assert resp.status_code == 502
    assert resp.json() == {"detail": "Asset search provider is unavailable"}


async def test_assets_search_maps_status_errors_to_502(monkeypatch):
    async def failing_search(query, available_symbols, api_key):
        raise httpx.HTTPStatusError(
            "rate limited",
            request=httpx.Request("GET", "https://api.coingecko.com"),
            response=httpx.Response(429),
        )

    monkeypatch.setattr(routes_module, "search_assets", failing_search)

    resp = await _get(_app(), "/v1/assets/search", {"q": "btc"})

    assert resp.status_code == 502


async def test_market_pairs_route_serializes_coins(monkeypatch):
    async def fake_search(query, api_key):
        return [
            {
                "id": "bitcoin",
                "name": "Bitcoin",
                "symbol": "BTC",
                "market_cap_rank": 1,
                "pairs": [
                    {
                        "symbol": "BTCUSDT",
                        "base_symbol": "BTC",
                        "quote_symbol": "USDT",
                        "exchanges": ["Binance"],
                    }
                ],
            }
        ]

    monkeypatch.setattr(routes_module, "search_market_pairs", fake_search)

    resp = await _get(_app(), "/v1/admin/market-pairs/search", {"q": "btc"})

    assert resp.status_code == 200
    assert resp.json()["coins"][0]["pairs"][0]["exchanges"] == ["Binance"]


async def test_market_pairs_maps_provider_errors_to_502(monkeypatch):
    async def failing_search(query, api_key):
        raise httpx.HTTPError("provider down")

    monkeypatch.setattr(routes_module, "search_market_pairs", failing_search)

    resp = await _get(_app(), "/v1/admin/market-pairs/search", {"q": "btc"})

    assert resp.status_code == 502
    assert resp.json() == {"detail": "Market search providers are unavailable"}
