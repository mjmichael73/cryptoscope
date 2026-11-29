"""The candle contract exposes the taker-buy part of volume."""

from __future__ import annotations

import csv
import io
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _candle(open_time_ms: int = 1_700_000_000_000) -> Candle:
    return Candle(
        open_time_ms=open_time_ms,
        open=100.0,
        high=110.0,
        low=90.0,
        close=105.0,
        volume=10.0,
        buy_volume=4.0,
    )


def _app(candles: list[Candle]) -> Any:
    app = create_app()
    app.state.query_service = QueryService(
        FakeReadRepository(candles=candles, symbols=["BTCUSDT"])
    )
    return app


@pytest.fixture
def headers() -> dict[str, str]:
    return {"X-Tenant-Id": TENANT_ID, "X-Tenant-Slug": "test"}


class TestCandleBuyVolume:
    async def test_candles_include_buy_volume(self, headers) -> None:
        app = _app([_candle()])
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/v1/candles",
                params={"symbol": "BTCUSDT", "interval": "1m"},
                headers=headers,
            )

        assert resp.status_code == 200
        body = resp.json()
        assert len(body) == 1
        assert body[0]["volume"] == 10.0
        assert body[0]["buy_volume"] == 4.0

    async def test_export_json_includes_buy_volume(self, headers) -> None:
        app = _app([_candle()])
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/v1/candles/export",
                params={"symbol": "BTCUSDT", "interval": "1m", "format": "json"},
                headers=headers,
            )

        assert resp.status_code == 200
        assert resp.json()[0]["buy_volume"] == 4.0

    async def test_export_csv_includes_buy_volume(self, headers) -> None:
        app = _app([_candle()])
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/v1/candles/export",
                params={"symbol": "BTCUSDT", "interval": "1m", "format": "csv"},
                headers=headers,
            )

        rows = list(csv.reader(io.StringIO(resp.text)))
        assert rows[0][-1] == "buy_volume"
        assert rows[1][6] == "10.0"
        assert rows[1][7] == "4.0"


def test_candle_out_defaults_missing_buy_volume_to_zero() -> None:
    """Rows written before trade ingestion still serialize, reading as no buys."""
    from app.api.schemas import CandleOut

    out = CandleOut(
        open_time_ms=1, open=1.0, high=2.0, low=0.5, close=1.5, volume=3.0
    )
    assert out.buy_volume == 0.0
