"""Order-book depth: tenant-scoped reads, imbalance, and validation."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain.errors import ValidationError
from app.domain.models import DepthLevel, DepthSnapshot
from app.domain.service import MAX_DEPTH_SNAPSHOTS, QueryService
from app.main import create_app
from tests.conftest import TENANT_ID, FakeReadRepository

SNAPSHOTS = [
    DepthSnapshot(
        ts_ms=1_700_000_000_000,
        source="binance",
        bids=[DepthLevel(price=50_000.0, size=2.0)],
        asks=[DepthLevel(price=50_001.0, size=1.0)],
    ),
    DepthSnapshot(
        ts_ms=1_700_000_001_000,
        source="binance",
        bids=[DepthLevel(price=50_002.0, size=1.0)],
        asks=[DepthLevel(price=50_003.0, size=3.0)],
    ),
]


def _app(depth: list[DepthSnapshot]) -> Any:
    app = create_app()
    app.state.query_service = QueryService(FakeReadRepository(depth=depth))
    return app


@pytest.fixture
def headers() -> dict[str, str]:
    return {"X-Tenant-Id": TENANT_ID, "X-Tenant-Slug": "test"}


class TestDepthRoute:
    async def test_returns_snapshots_oldest_first(self, headers) -> None:
        app = _app(SNAPSHOTS)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/v1/depth", params={"symbol": "btcusdt"}, headers=headers
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["symbol"] == "BTCUSDT"
        assert [s["ts_ms"] for s in body["snapshots"]] == [
            1_700_000_000_000,
            1_700_000_001_000,
        ]
        assert body["snapshots"][0]["bids"][0] == {"price": 50_000.0, "size": 2.0}
        # (2 - 1) / (2 + 1) for the first snapshot.
        assert body["snapshots"][0]["imbalance"] == pytest.approx(1 / 3)
        # (1 - 3) / (1 + 3) for the second.
        assert body["snapshots"][1]["imbalance"] == pytest.approx(-0.5)

    async def test_scopes_the_read_to_the_caller_tenant(self, headers) -> None:
        repo = FakeReadRepository(depth=SNAPSHOTS)
        app = create_app()
        app.state.query_service = QueryService(repo)

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            await client.get(
                "/v1/depth", params={"symbol": "BTCUSDT", "limit": 1}, headers=headers
            )

        assert repo.depth_calls == [(TENANT_ID, "BTCUSDT", 1)]

    async def test_requires_a_tenant(self) -> None:
        app = _app(SNAPSHOTS)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/v1/depth", params={"symbol": "BTCUSDT"})

        assert resp.status_code == 401

    async def test_requires_a_symbol(self, headers) -> None:
        app = _app(SNAPSHOTS)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/v1/depth", headers=headers)

        assert resp.status_code == 422


class TestDepthValidation:
    async def test_rejects_an_oversized_page(self) -> None:
        service = QueryService(FakeReadRepository(depth=SNAPSHOTS))
        with pytest.raises(ValidationError, match="limit"):
            await service.get_depth(TENANT_ID, "BTCUSDT", MAX_DEPTH_SNAPSHOTS + 1)

    async def test_rejects_a_blank_symbol(self) -> None:
        service = QueryService(FakeReadRepository(depth=SNAPSHOTS))
        with pytest.raises(ValidationError, match="symbol"):
            await service.get_depth(TENANT_ID, "   ", 10)

    def test_imbalance_of_an_empty_book_is_zero(self) -> None:
        snapshot = DepthSnapshot(ts_ms=1, source="binance", bids=[], asks=[])
        assert snapshot.imbalance == 0.0
