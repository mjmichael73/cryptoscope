"""Tests for the batched indicator endpoint."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.routes import router
from app.domain.service import MAX_BATCH_INDICATORS, QueryService
from tests.conftest import TENANT_ID, FakeReadRepository, make_candles


def _app(repo: FakeReadRepository) -> Any:
    """Route-level app, so the tests do not need the gRPC server to import."""
    app = FastAPI()
    app.include_router(router)
    app.state.query_service = QueryService(repo)
    return app


async def _get(params: dict[str, Any], repo: FakeReadRepository) -> Any:
    async with AsyncClient(
        transport=ASGITransport(app=_app(repo)), base_url="http://test"
    ) as client:
        return await client.get(
            "/v1/indicators/batch",
            params=params,
            headers={"X-Tenant-Id": TENANT_ID},
        )


async def test_batch_returns_every_requested_series_from_one_read() -> None:
    repo = FakeReadRepository(candles=make_candles([1, 2, 3, 4, 5]))

    resp = await _get(
        {"symbol": "btcusdt", "types": "sma,ema", "interval": "1m", "period": 3},
        repo,
    )

    assert resp.status_code == 200
    series = resp.json()["series"]
    assert list(series) == ["sma", "ema"]
    assert [point["value"] for point in series["sma"]] == [2.0, 3.0, 4.0]
    assert len(series["ema"]) == 3
    # Both series are computed from one candle read.
    assert len(repo.calls) == 1
    assert repo.calls[0][0] == TENANT_ID
    assert repo.calls[0][1] == "BTCUSDT"


async def test_batch_rejects_an_unknown_type_before_reading_candles() -> None:
    repo = FakeReadRepository(candles=make_candles([1, 2, 3]))

    resp = await _get({"symbol": "BTCUSDT", "types": "sma,momentum"}, repo)

    assert resp.status_code == 422
    assert "momentum" in resp.json()["detail"]
    assert repo.calls == []


async def test_batch_rejects_more_than_the_cap() -> None:
    repo = FakeReadRepository(candles=make_candles([1, 2, 3]))
    kinds = ",".join(["sma"] * (MAX_BATCH_INDICATORS + 1))

    resp = await _get({"symbol": "BTCUSDT", "types": kinds}, repo)

    assert resp.status_code == 422
    assert str(MAX_BATCH_INDICATORS) in resp.json()["detail"]
    assert repo.calls == []


async def test_batch_requires_types() -> None:
    resp = await _get({"symbol": "BTCUSDT", "types": ""}, FakeReadRepository())

    assert resp.status_code == 422


async def test_batch_requires_tenant() -> None:
    async with AsyncClient(
        transport=ASGITransport(app=_app(FakeReadRepository())), base_url="http://test"
    ) as client:
        resp = await client.get(
            "/v1/indicators/batch", params={"symbol": "BTCUSDT", "types": "sma"}
        )

    assert resp.status_code == 401


async def test_single_type_route_is_unchanged() -> None:
    repo = FakeReadRepository(candles=make_candles([1, 2, 3, 4, 5]))

    async with AsyncClient(
        transport=ASGITransport(app=_app(repo)), base_url="http://test"
    ) as client:
        resp = await client.get(
            "/v1/indicators",
            params={"symbol": "BTCUSDT", "type": "sma", "period": 3},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert resp.status_code == 200
    # The single-type route keeps returning a bare list of points.
    assert [point["value"] for point in resp.json()] == [2.0, 3.0, 4.0]
    assert len(repo.calls) == 1
