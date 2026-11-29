"""Large-print markers: tenant-scoped reads and validation."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain.errors import ValidationError
from app.domain.models import LargePrint
from app.domain.service import MAX_LARGE_PRINTS, QueryService
from app.main import create_app
from tests.conftest import TENANT_ID, FakeReadRepository

PRINTS = [
    LargePrint(ts_ms=1_700_000_000_000, price=50_000.0, size=4.0, buy=True, notional=200_000.0),
    LargePrint(ts_ms=1_700_000_001_000, price=50_100.0, size=3.0, buy=False, notional=150_300.0),
]


def _app(prints: list[LargePrint]) -> Any:
    app = create_app()
    app.state.query_service = QueryService(FakeReadRepository(prints=prints))
    return app


@pytest.fixture
def headers() -> dict[str, str]:
    return {"X-Tenant-Id": TENANT_ID, "X-Tenant-Slug": "test"}


class TestLargePrintRoute:
    async def test_returns_prints_oldest_first(self, headers) -> None:
        app = _app(PRINTS)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/v1/large-prints",
                params={"symbol": "btcusdt"},
                headers=headers,
            )

        assert resp.status_code == 200
        body = resp.json()
        assert [p["ts_ms"] for p in body["prints"]] == [
            1_700_000_000_000,
            1_700_000_001_000,
        ]
        assert body["prints"][0]["buy"] is True
        assert body["prints"][1]["notional"] == 150_300.0

    async def test_scopes_the_read_to_the_caller_tenant(self, headers) -> None:
        repo = FakeReadRepository(prints=PRINTS)
        app = create_app()
        app.state.query_service = QueryService(repo)

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            await client.get(
                "/v1/large-prints", params={"symbol": "BTCUSDT"}, headers=headers
            )

        assert repo.print_calls[0][0] == TENANT_ID
        # The symbol is normalized before it reaches the store.
        assert repo.print_calls[0][1] == "BTCUSDT"

    async def test_min_notional_filters_without_a_reprocess(self, headers) -> None:
        app = _app(PRINTS)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/v1/large-prints",
                params={"symbol": "BTCUSDT", "min_notional": 175_000},
                headers=headers,
            )

        assert resp.status_code == 200
        assert len(resp.json()["prints"]) == 1
        assert resp.json()["prints"][0]["notional"] == 200_000.0

    async def test_rejects_a_reversed_window(self, headers) -> None:
        app = _app(PRINTS)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/v1/large-prints",
                params={"symbol": "BTCUSDT", "from_ms": 10, "to_ms": 5},
                headers=headers,
            )

        assert resp.status_code == 422

    async def test_requires_a_tenant(self) -> None:
        app = _app(PRINTS)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/v1/large-prints", params={"symbol": "BTCUSDT"})

        assert resp.status_code == 401

    async def test_requires_a_symbol(self, headers) -> None:
        app = _app(PRINTS)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/v1/large-prints", headers=headers)

        assert resp.status_code == 422


class TestLargePrintValidation:
    async def test_rejects_a_negative_threshold(self) -> None:
        service = QueryService(FakeReadRepository(prints=PRINTS))
        with pytest.raises(ValidationError, match="min_notional"):
            await service.get_large_prints(TENANT_ID, "BTCUSDT", 0, 1, -1.0)

    async def test_rejects_an_oversized_page(self) -> None:
        service = QueryService(FakeReadRepository(prints=PRINTS))
        with pytest.raises(ValidationError, match="limit"):
            await service.get_large_prints(
                TENANT_ID, "BTCUSDT", 0, 1, 0.0, MAX_LARGE_PRINTS + 1
            )
