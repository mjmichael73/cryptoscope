"""Resolve asset names to market pairs available in this tenant's data."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

_COINGECKO_SEARCH_URL = "https://api.coingecko.com/api/v3/search"
_BINANCE_MARKETS_URL = "https://api.binance.com/api/v3/exchangeInfo"
_COINBASE_MARKETS_URL = "https://api.exchange.coinbase.com/products"
_QUOTE_ASSETS = (
    "USDT", "USDC", "FDUSD", "BUSD", "TUSD", "USDP", "DAI", "EUR", "TRY",
    "BRL", "BIDR", "IDRT", "NGN", "UAH", "RUB", "BTC", "ETH", "BNB", "AUD",
    "GBP", "ZAR", "JPY", "PLN", "RON", "ARS", "MXN", "USD",
)
_MARKET_CACHE_SECONDS = 900
_market_cache: tuple[float, list[dict[str, str]]] | None = None
_market_cache_lock = asyncio.Lock()


def _client(timeout: float) -> httpx.AsyncClient:
    """The one HTTP client constructor; tests replace it with a mock transport."""
    return httpx.AsyncClient(timeout=timeout)


async def _coingecko_coins(
    client: httpx.AsyncClient, query: str, api_key: str
) -> list[dict[str, Any]]:
    """The first 20 CoinGecko coins matching a query, with their metadata."""
    headers = {"x-cg-demo-api-key": api_key} if api_key else {}
    response = await client.get(
        _COINGECKO_SEARCH_URL,
        params={"query": query.strip()},
        headers=headers,
    )
    response.raise_for_status()
    return response.json().get("coins", [])[:20]


async def search_market_pairs(query: str, api_key: str = "") -> list[dict[str, Any]]:
    """Find exchange-listed pairs whose base asset matches a CoinGecko result."""

    async with _client(12.0) as client:
        coins = await _coingecko_coins(client, query, api_key)
        markets = await _market_catalog(client)

    result: list[dict[str, Any]] = []
    for coin in coins:
        ticker = str(coin.get("symbol", "")).strip().upper()
        if not ticker:
            continue
        pairs: dict[str, dict[str, Any]] = {}
        for market in markets:
            if market["base_symbol"] != ticker:
                continue
            pair = pairs.setdefault(
                market["symbol"],
                {
                    "symbol": market["symbol"],
                    "base_symbol": ticker,
                    "quote_symbol": market["quote_symbol"],
                    "exchanges": [],
                },
            )
            if market["exchange"] not in pair["exchanges"]:
                pair["exchanges"].append(market["exchange"])
        result.append(
            {
                "id": str(coin.get("id", "")),
                "name": str(coin.get("name", ticker)),
                "symbol": ticker,
                "market_cap_rank": coin.get("market_cap_rank"),
                "pairs": sorted(pairs.values(), key=lambda pair: pair["symbol"]),
            }
        )
    return result


async def _market_catalog(client: httpx.AsyncClient) -> list[dict[str, str]]:
    global _market_cache
    async with _market_cache_lock:
        if _market_cache and time.monotonic() - _market_cache[0] < _MARKET_CACHE_SECONDS:
            return _market_cache[1]
        binance_result, coinbase_result = await asyncio.gather(
            client.get(_BINANCE_MARKETS_URL),
            client.get(_COINBASE_MARKETS_URL),
            return_exceptions=True,
        )
        markets: list[dict[str, str]] = []
        failed = 0
        if isinstance(binance_result, httpx.Response) and binance_result.is_success:
            for item in binance_result.json().get("symbols", []):
                if item.get("status") == "TRADING":
                    markets.append(
                        {
                            "symbol": str(item.get("symbol", "")).upper(),
                            "base_symbol": str(item.get("baseAsset", "")).upper(),
                            "quote_symbol": str(item.get("quoteAsset", "")).upper(),
                            "exchange": "Binance",
                        }
                    )
        else:
            failed += 1
        if isinstance(coinbase_result, httpx.Response) and coinbase_result.is_success:
            for item in coinbase_result.json():
                if item.get("status") == "online" and not item.get("trading_disabled", False):
                    base = str(item.get("base_currency", "")).upper()
                    quote = str(item.get("quote_currency", "")).upper()
                    if base and quote == "USD":
                        markets.append(
                            {
                                "symbol": f"{base}{quote}",
                                "base_symbol": base,
                                "quote_symbol": quote,
                                "exchange": "Coinbase",
                            }
                        )
        else:
            failed += 1
        if failed == 2:
            raise httpx.HTTPError("all market catalog providers are unavailable")
        _market_cache = (time.monotonic(), markets)
        return markets


async def search_assets(
    query: str, available_symbols: list[str], api_key: str = ""
) -> list[dict[str, Any]]:
    """Search CoinGecko names/tickers and attach supported pairs from ClickHouse."""

    async with _client(8.0) as client:
        coins_payload = await _coingecko_coins(client, query, api_key)

    normalized_symbols = sorted({symbol.strip().upper() for symbol in available_symbols})
    coins: list[dict[str, Any]] = []
    for item in coins_payload:
        ticker = str(item.get("symbol", "")).strip().upper()
        if not ticker:
            continue
        pairs = [
            market_symbol
            for market_symbol in normalized_symbols
            if any(
                market_symbol.endswith(quote)
                and market_symbol[: -len(quote)] == ticker
                for quote in _QUOTE_ASSETS
            )
        ]
        if not pairs:
            continue
        coins.append(
            {
                "id": str(item.get("id", "")),
                "name": str(item.get("name", ticker)),
                "symbol": ticker,
                "market_cap_rank": item.get("market_cap_rank"),
                "pairs": pairs,
            }
        )
    return coins
