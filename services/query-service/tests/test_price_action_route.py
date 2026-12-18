"""HTTP tests for the price-action route and its response schema."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository, make_candles


def _app(repo: FakeReadRepository) -> Any:
    app = create_app(Settings())
    app.state.query_service = QueryService(repo)
    return app


async def _get(params: dict[str, Any], repo: FakeReadRepository) -> Any:
    async with AsyncClient(
        transport=ASGITransport(app=_app(repo)), base_url="http://test"
    ) as client:
        return await client.get(
            "/v1/price-action", params=params, headers={"X-Tenant-Id": TENANT_ID}
        )


async def test_price_action_returns_the_full_report_shape() -> None:
    repo = FakeReadRepository(candles=make_candles([100 + i for i in range(10)]))

    resp = await _get(
        {
            "symbol": "btcusdt",
            "interval": "1m",
            "from_ms": 0,
            "to_ms": 10 * 60_000,
            "intervals": "5m",
        },
        repo,
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["interval"] == "1m"
    assert (body["from_ms"], body["to_ms"]) == (0, 10 * 60_000)
    assert body["bars"] == 10
    assert body["close"] == 109.0
    assert set(body["structure"]) == {"trend", "bias", "swings", "events"}
    assert body["structure"]["trend"] in ("up", "down", "range")
    assert isinstance(body["patterns"], list)
    assert isinstance(body["trendlines"], list)
    assert set(body["mtf"]) == {"intervals", "consensus", "conflicts"}
    assert body["mtf"]["consensus"]["total"] == 0


@pytest.mark.parametrize(
    "params",
    [
        {"interval": "7m"},
        {"from_ms": 10, "to_ms": 5},
        {"lookback": 0},
        {"tolerance_pct": 9},
        {"bars": 10},
        {"intervals": "7m"},
    ],
)
async def test_price_action_rejects_bad_parameters(params: dict[str, Any]) -> None:
    repo = FakeReadRepository(candles=make_candles([100] * 5))

    resp = await _get({"symbol": "BTCUSDT", "interval": "1m", **params}, repo)

    assert resp.status_code == 422


async def test_price_action_requires_a_symbol() -> None:
    resp = await _get({"interval": "1m"}, FakeReadRepository())

    assert resp.status_code == 422
