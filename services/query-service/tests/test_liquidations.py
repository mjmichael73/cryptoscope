"""Forced-order reads: tenant scoping, ordering, and validation."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain.errors import ValidationError
from app.domain.models import Liquidation
from app.domain.service import MAX_LIQUIDATIONS, QueryService
from app.main import create_app
from tests.conftest import TENANT_ID, FakeReadRepository

ROWS = [
    Liquidation(
        symbol="BTCUSDT", ts_ms=1_700_000_000_000, source="binance",
        side="long", price=50_000.0, size=0.5,
    ),
    Liquidation(
        symbol="BTCUSDT", ts_ms=1_700_000_001_000, source="binance",
        side="short", price=50_100.0, size=0.2,
    ),
    Liquidation(
        symbol="ETHUSDT", ts_ms=1_700_000_002_000, source="binance",
        side="long", price=2_000.0, size=2.0,
    ),
]


def _app(rows: list[Liquidation]) -> Any:
    app = create_app()
    app.state.query_service = QueryService(FakeReadRepository(liquidations=rows))
    return app


@pytest.fixture
def headers() -> dict[str, str]:
    return {"X-Tenant-Id": TENANT_ID, "X-Tenant-Slug": "test"}


class TestLiquidationsRoute:
    async def test_returns_one_symbols_rows_oldest_first(self, headers) -> None:
        app = _app(ROWS)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/v1/liquidations", params={"symbol": "btcusdt"}, headers=headers
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["symbol"] == "BTCUSDT"
        assert [row["ts_ms"] for row in body["liquidations"]] == [
            1_700_000_000_000,
            1_700_000_001_000,
        ]
        assert body["liquidations"][0]["side"] == "long"
        assert body["liquidations"][0]["price"] == 50_000.0

    async def test_scopes_the_read_to_the_caller_tenant(self, headers) -> None:
        repo = FakeReadRepository(liquidations=ROWS)
        app = create_app()
        app.state.query_service = QueryService(repo)

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            await client.get(
                "/v1/liquidations",
                params={"symbol": "BTCUSDT", "limit": 5},
                headers=headers,
            )

        assert repo.liquidation_calls == [(TENANT_ID, "BTCUSDT", 5)]

    async def test_requires_a_tenant(self) -> None:
        app = _app(ROWS)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/v1/liquidations", params={"symbol": "BTCUSDT"})

        assert resp.status_code == 401

    async def test_requires_a_symbol(self, headers) -> None:
        app = _app(ROWS)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/v1/liquidations", headers=headers)

        assert resp.status_code == 422


class TestLiquidationsValidation:
    async def test_rejects_an_oversized_page(self) -> None:
        service = QueryService(FakeReadRepository())
        with pytest.raises(ValidationError, match="limit"):
            await service.get_liquidations(TENANT_ID, "BTCUSDT", MAX_LIQUIDATIONS + 1)

    async def test_rejects_a_blank_symbol(self) -> None:
        service = QueryService(FakeReadRepository())
        with pytest.raises(ValidationError, match="symbol"):
            await service.get_liquidations(TENANT_ID, "   ", 10)


class TestLiquidationHeatmapRoute:
    async def test_buckets_one_symbols_rows(self, headers) -> None:
        app = _app(ROWS)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/v1/liquidations/heatmap",
                params={"symbol": "btcusdt", "price_buckets": 2, "time_buckets": 2},
                headers=headers,
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["symbol"] == "BTCUSDT"
        assert body["price_buckets"] == 2
        assert body["time_buckets"] == 2
        # Only the two BTC rows are summarized; ETH stays out.
        assert sum(cell["count"] for cell in body["cells"]) == 2
        assert body["max_notional"] > 0

    async def test_scopes_the_read_to_the_caller_tenant(self, headers) -> None:
        repo = FakeReadRepository(liquidations=ROWS)
        app = create_app()
        app.state.query_service = QueryService(repo)

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            await client.get(
                "/v1/liquidations/heatmap",
                params={"symbol": "BTCUSDT", "limit": 5},
                headers=headers,
            )

        assert repo.liquidation_calls == [(TENANT_ID, "BTCUSDT", 5)]

    async def test_rejects_an_oversized_bucket_count(self, headers) -> None:
        app = _app(ROWS)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/v1/liquidations/heatmap",
                params={"symbol": "BTCUSDT", "price_buckets": 61},
                headers=headers,
            )

        assert resp.status_code == 422

    async def test_service_rejects_an_oversized_bucket_count(self) -> None:
        service = QueryService(FakeReadRepository())
        with pytest.raises(ValidationError, match="price_buckets"):
            await service.liquidation_heatmap(TENANT_ID, "BTCUSDT", price_buckets=61)

