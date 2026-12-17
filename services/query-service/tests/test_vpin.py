"""Tests for the VPIN order-flow toxicity gauge."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import vpin
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _candle(volume: float, buy: float, ts_ms: int = 0) -> Candle:
    return Candle(
        open_time_ms=ts_ms,
        open=100.0,
        high=100.0,
        low=100.0,
        close=100.0,
        volume=volume,
        buy_volume=buy,
    )


def test_all_buy_flow_is_maximally_toxic() -> None:
    report = vpin.build([_candle(100, 100)], buckets=10)

    assert report.buckets == 10
    assert report.buy_share == pytest.approx(1.0)
    assert report.mean_vpin == pytest.approx(1.0)
    assert report.latest_vpin == pytest.approx(1.0)
    assert report.toxicity == "toxic"


def test_all_sell_flow_is_maximally_toxic() -> None:
    report = vpin.build([_candle(100, 0)], buckets=10)

    assert report.buy_share == pytest.approx(0.0)
    assert report.mean_vpin == pytest.approx(1.0)
    assert report.toxicity == "toxic"


def test_balanced_flow_is_calm() -> None:
    report = vpin.build([_candle(100, 50)], buckets=10)

    assert report.mean_vpin == pytest.approx(0.0)
    assert report.max_vpin == pytest.approx(0.0)
    assert report.toxicity == "calm"


def test_buckets_split_a_bar_without_losing_volume() -> None:
    report = vpin.build([_candle(100, 100)], buckets=10)

    assert sum(b.buy_volume for b in report.points) == pytest.approx(100)
    assert sum(b.sell_volume for b in report.points) == pytest.approx(0)
    assert report.bucket_volume == pytest.approx(10)
    assert all(b.imbalance == pytest.approx(1.0) for b in report.points)


def test_partial_bucket_mixes_both_sides() -> None:
    # 100 total volume in 2 buckets of 50: the second bar spans both.
    report = vpin.build(
        [_candle(30, 30, ts_ms=0), _candle(70, 35, ts_ms=60_000)], buckets=2
    )

    first, second = report.points
    assert first.buy_volume == pytest.approx(40)
    assert first.sell_volume == pytest.approx(10)
    assert first.imbalance == pytest.approx(0.6)
    assert second.buy_volume == pytest.approx(25)
    assert second.sell_volume == pytest.approx(25)
    assert second.imbalance == pytest.approx(0.0)
    assert report.mean_vpin == pytest.approx(0.3)
    assert report.toxicity == "elevated"


def test_zero_volume_is_an_empty_report() -> None:
    report = vpin.build([_candle(0, 0)], buckets=10)

    assert report.buckets == 0
    assert report.points == ()
    assert report.mean_vpin == 0.0
    assert report.toxicity == "calm"


def test_legacy_rows_count_as_taker_sell() -> None:
    # buy_volume defaults to 0 on older rows, so they read as all sell.
    report = vpin.build([_candle(100, 0)], buckets=10)

    assert report.buy_share == 0.0
    assert report.toxicity == "toxic"


def test_buy_volume_is_clamped_to_the_bar() -> None:
    report = vpin.build([_candle(10, 25)], buckets=5)

    assert report.volume == pytest.approx(10)
    assert report.buy_share == pytest.approx(1.0)


async def test_service_reads_candles_for_the_tenant() -> None:
    repo = FakeReadRepository(candles=[_candle(100, 50)])

    report = await QueryService(repo).vpin_toxicity(
        TENANT_ID, " btcusdt ", "5m", 0, 2**63 - 1, 10
    )

    assert repo.calls == [(TENANT_ID, "BTCUSDT", "5m", 0, 2**63 - 1)]
    assert report.buckets == 10


@pytest.mark.parametrize("buckets", [0, 4, 501])
async def test_service_rejects_invalid_bucket_counts(buckets: int) -> None:
    with pytest.raises(ValidationError, match="buckets"):
        await QueryService(FakeReadRepository()).vpin_toxicity(
            TENANT_ID, "BTCUSDT", "1m", 0, 1, buckets
        )


async def test_service_rejects_an_inverted_window() -> None:
    with pytest.raises(ValidationError, match="from_ms"):
        await QueryService(FakeReadRepository()).vpin_toxicity(
            TENANT_ID, "BTCUSDT", "1m", 10, 5
        )


async def test_route_returns_the_gauge() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=[_candle(100, 50), _candle(100, 50)])
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/vpin",
            params={"symbol": "btcusdt", "buckets": 10},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["buckets"] == 10
    assert body["toxicity"] == "calm"
    assert len(body["points"]) == 10


@pytest.mark.parametrize("buckets", [0, 501])
async def test_route_rejects_invalid_bucket_counts(buckets: int) -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/vpin",
            params={"symbol": "BTCUSDT", "buckets": buckets},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
