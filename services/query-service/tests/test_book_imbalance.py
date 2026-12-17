"""Tests for the order-book imbalance gauge."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import book_imbalance
from app.domain.errors import ValidationError
from app.domain.models import DepthLevel, DepthSnapshot
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _book(
    ts_ms: int,
    bids: list[tuple[float, float]],
    asks: list[tuple[float, float]],
    source: str = "binance",
) -> DepthSnapshot:
    return DepthSnapshot(
        ts_ms=ts_ms,
        source=source,
        bids=[DepthLevel(price=price, size=size) for price, size in bids],
        asks=[DepthLevel(price=price, size=size) for price, size in asks],
    )


def test_bid_heavy_book_reads_buyers() -> None:
    report = book_imbalance.build(
        [_book(1_000, [(100, 5), (99, 5)], [(101, 1)])]
    )

    assert report.snapshots == 1
    assert report.mean_imbalance == pytest.approx(9 / 11)
    assert report.pressure == "buyers"
    assert report.best_bid_size == 5
    assert report.best_ask_size == 1


def test_ask_heavy_book_reads_sellers() -> None:
    report = book_imbalance.build(
        [_book(1_000, [(100, 1)], [(101, 5), (102, 5)])]
    )

    assert report.mean_imbalance == pytest.approx(-9 / 11)
    assert report.pressure == "sellers"


def test_balanced_book_is_neutral() -> None:
    report = book_imbalance.build([_book(1_000, [(100, 2)], [(101, 2)])])

    assert report.mean_imbalance == pytest.approx(0.0)
    assert report.pressure == "balanced"


def test_spread_is_measured_in_basis_points() -> None:
    report = book_imbalance.build([_book(1_000, [(100, 1)], [(101, 1)])])

    assert report.mean_spread_bps == pytest.approx(1 / 100.5 * 10_000)
    assert report.points[0].mid == pytest.approx(100.5)


def test_aggregation_tracks_the_trend() -> None:
    report = book_imbalance.build(
        [
            _book(1_000, [(100, 3)], [(101, 2)]),
            _book(2_000, [(100, 2)], [(101, 3)]),
            _book(3_000, [(100, 1)], [(101, 4)]),
            _book(4_000, [(100, 1)], [(101, 9)]),
        ]
    )

    values = [point.imbalance for point in report.points]
    assert report.mean_imbalance == pytest.approx(sum(values) / 4)
    assert report.latest_imbalance == pytest.approx(values[-1])
    assert report.trend < 0  # the book gets more ask-heavy over time


def test_empty_history_is_an_empty_report() -> None:
    report = book_imbalance.build([])

    assert report.snapshots == 0
    assert report.points == ()
    assert report.pressure == "balanced"
    assert report.mean_imbalance == 0.0


def test_invalid_snapshots_are_skipped() -> None:
    crossed = _book(1_000, [(101, 1)], [(100, 1)])
    empty = _book(2_000, [], [])
    good = _book(3_000, [(100, 1)], [(101, 1)])

    report = book_imbalance.build([crossed, empty, good])

    assert report.snapshots == 1
    assert report.skipped == 2
    assert [point.ts_ms for point in report.points] == [3_000]


def test_sources_are_reported() -> None:
    report = book_imbalance.build(
        [
            _book(1_000, [(100, 1)], [(101, 1)], source="binance"),
            _book(2_000, [(100, 1)], [(101, 1)], source="coinbase"),
        ]
    )

    assert report.sources == ("binance", "coinbase")


async def test_service_reads_depth_for_the_tenant() -> None:
    repo = FakeReadRepository(depth=[_book(1_000, [(100, 1)], [(101, 1)])])

    report = await QueryService(repo).book_imbalance(TENANT_ID, " btcusdt ", 10)

    assert repo.depth_calls == [(TENANT_ID, "BTCUSDT", 10)]
    assert report.snapshots == 1


@pytest.mark.parametrize("limit", [0, -1, 100_000])
async def test_service_rejects_invalid_limits(limit: int) -> None:
    with pytest.raises(ValidationError, match="limit"):
        await QueryService(FakeReadRepository()).book_imbalance(
            TENANT_ID, "BTCUSDT", limit
        )


async def test_route_returns_the_gauge() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(
            depth=[
                _book(1_000, [(100, 3)], [(101, 1)]),
                _book(2_000, [(100, 4)], [(101, 1)]),
            ]
        )
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/book-imbalance",
            params={"symbol": "btcusdt", "limit": 10},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["snapshots"] == 2
    assert body["pressure"] == "buyers"
    assert len(body["points"]) == 2


@pytest.mark.parametrize("limit", [0, 100_000])
async def test_route_rejects_invalid_limits(limit: int) -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/book-imbalance",
            params={"symbol": "BTCUSDT", "limit": limit},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
