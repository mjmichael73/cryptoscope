"""Asset search: CoinGecko resolution, market catalogs, and caching."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest

from app.infra import asset_search

Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture(autouse=True)
def reset_market_cache():
    asset_search._market_cache = None
    yield
    asset_search._market_cache = None


def _client_factory(handler: Handler):
    def factory(timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    return factory


def _handler(
    *,
    coins: list[dict[str, Any]] | None = None,
    binance: list[dict[str, Any]] | None = None,
    coinbase: list[dict[str, Any]] | None = None,
    coin_status: int = 200,
    binance_status: int = 200,
    coinbase_status: int = 200,
    seen: list[httpx.Request] | None = None,
) -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if request.url.path == "/api/v3/search":
            if coin_status != 200:
                return httpx.Response(coin_status)
            return httpx.Response(200, json={"coins": coins or []})
        if request.url.host == "api.binance.com":
            if binance_status != 200:
                return httpx.Response(binance_status)
            return httpx.Response(200, json={"symbols": binance or []})
        if request.url.host == "api.exchange.coinbase.com":
            if coinbase_status != 200:
                return httpx.Response(coinbase_status)
            return httpx.Response(200, json=coinbase or [])
        raise AssertionError(f"unexpected url {request.url}")

    return handle


def _coin(symbol: str, coin_id: str | None = None, rank: int = 1) -> dict[str, Any]:
    return {
        "id": coin_id or symbol.lower(),
        "name": symbol.upper(),
        "symbol": symbol,
        "market_cap_rank": rank,
    }


async def test_search_assets_keeps_only_supported_pairs(monkeypatch):
    coins = [_coin("btc"), _coin("eth"), _coin("sol")]
    monkeypatch.setattr(
        asset_search, "_client", _client_factory(_handler(coins=coins))
    )

    result = await asset_search.search_assets("b", ["BTCUSDT", "ETHBTC"])

    assert {coin["symbol"]: coin["pairs"] for coin in result} == {
        "BTC": ["BTCUSDT"],
        "ETH": ["ETHBTC"],
    }


async def test_search_assets_skips_coins_without_a_pair(monkeypatch):
    monkeypatch.setattr(
        asset_search, "_client", _client_factory(_handler(coins=[_coin("sol")]))
    )

    assert await asset_search.search_assets("s", ["BTCUSDT"]) == []


async def test_search_assets_trims_and_upper_cases_available_symbols(monkeypatch):
    monkeypatch.setattr(
        asset_search, "_client", _client_factory(_handler(coins=[_coin("btc")]))
    )

    result = await asset_search.search_assets("b", [" btcusdt ", "BTCUSDT", "ethbtc"])

    assert result[0]["pairs"] == ["BTCUSDT"]


async def test_search_assets_sends_the_api_key_header(monkeypatch):
    seen: list[httpx.Request] = []
    monkeypatch.setattr(
        asset_search,
        "_client",
        _client_factory(_handler(coins=[_coin("btc")], seen=seen)),
    )

    await asset_search.search_assets("b", ["BTCUSDT"], api_key="secret")

    assert seen[0].headers["x-cg-demo-api-key"] == "secret"


async def test_search_assets_omits_the_header_without_a_key(monkeypatch):
    seen: list[httpx.Request] = []
    monkeypatch.setattr(
        asset_search,
        "_client",
        _client_factory(_handler(coins=[_coin("btc")], seen=seen)),
    )

    await asset_search.search_assets("b", ["BTCUSDT"])

    assert "x-cg-demo-api-key" not in seen[0].headers


async def test_search_market_pairs_groups_exchanges(monkeypatch):
    coins = [_coin("btc", "bitcoin", rank=1)]
    binance = [
        {"symbol": "BTCUSDT", "status": "TRADING", "baseAsset": "BTC", "quoteAsset": "USDT"},
    ]
    coinbase = [
        {"status": "online", "base_currency": "BTC", "quote_currency": "USD"},
    ]
    monkeypatch.setattr(
        asset_search,
        "_client",
        _client_factory(_handler(coins=coins, binance=binance, coinbase=coinbase)),
    )

    result = await asset_search.search_market_pairs("btc")

    assert result[0]["symbol"] == "BTC"
    pairs = {pair["symbol"]: pair["exchanges"] for pair in result[0]["pairs"]}
    assert pairs == {"BTCUSDT": ["Binance"], "BTCUSD": ["Coinbase"]}


async def test_market_catalog_filters_status(monkeypatch):
    binance = [
        {"symbol": "BTCUSDT", "status": "TRADING", "baseAsset": "BTC", "quoteAsset": "USDT"},
        {"symbol": "ETHUSDT", "status": "BREAK", "baseAsset": "ETH", "quoteAsset": "USDT"},
    ]
    coinbase = [
        {"status": "online", "base_currency": "SOL", "quote_currency": "USD"},
        {"status": "online", "base_currency": "ADA", "quote_currency": "USD", "trading_disabled": True},
        {"status": "online", "base_currency": "DOT", "quote_currency": "EUR"},
    ]
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            _handler(binance=binance, coinbase=coinbase)
        )
    ) as client:
        markets = await asset_search._market_catalog(client)

    assert {market["symbol"] for market in markets} == {"BTCUSDT", "SOLUSD"}


async def test_market_catalog_is_cached(monkeypatch):
    seen: list[httpx.Request] = []
    handler = _handler(
        binance=[{"symbol": "BTCUSDT", "status": "TRADING", "baseAsset": "BTC", "quoteAsset": "USDT"}],
        seen=seen,
    )
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:
        await asset_search._market_catalog(client)
        await asset_search._market_catalog(client)

    assert len(seen) == 2  # one Binance + one Coinbase request, once


async def test_market_catalog_refreshes_after_ttl(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(asset_search.time, "monotonic", lambda: now[0])
    seen: list[httpx.Request] = []
    handler = _handler(seen=seen)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ) as client:
        await asset_search._market_catalog(client)
        now[0] += asset_search._MARKET_CACHE_SECONDS + 1
        await asset_search._market_catalog(client)

    assert len(seen) == 4  # both providers fetched twice


async def test_market_catalog_survives_one_provider_failure():
    coinbase = [{"status": "online", "base_currency": "BTC", "quote_currency": "USD"}]
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            _handler(binance_status=500, coinbase=coinbase)
        )
    ) as client:
        markets = await asset_search._market_catalog(client)

    assert [market["symbol"] for market in markets] == ["BTCUSD"]


async def test_market_catalog_raises_when_both_providers_fail():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            _handler(binance_status=500, coinbase_status=500)
        )
    ) as client:
        with pytest.raises(httpx.HTTPError):
            await asset_search._market_catalog(client)


async def test_search_market_pairs_propagates_coingecko_http_errors(monkeypatch):
    monkeypatch.setattr(
        asset_search, "_client", _client_factory(_handler(coin_status=429))
    )

    with pytest.raises(httpx.HTTPStatusError):
        await asset_search.search_market_pairs("btc")
