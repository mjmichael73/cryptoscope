"""Tests for the effective-spread estimator."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import liquidity
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _candle(open_time_ms: int, close: float, range_pct: float = 0.0) -> Candle:
    half = close * range_pct / 100
    return Candle(
        open_time_ms=open_time_ms,
        open=close,
        high=close + half,
        low=close - half,
        close=close,
        volume=1.0,
    )


def _series(range_pct: float, length: int = 100) -> list[Candle]:
    return [_candle(index * 1000, 100.0, range_pct) for index in range(length)]


def test_wide_ranges_grade_wider_than_tight_ranges() -> None:
    tight = liquidity.build(_series(range_pct=0.02))
    wide = liquidity.build(_series(range_pct=2.0))

    assert tight.median_bps is not None
    assert wide.median_bps is not None
    assert wide.median_bps > tight.median_bps
    assert tight.grade == "tight"
    assert wide.grade == "wide"


def test_constant_price_reports_no_spread() -> None:
    flat = [_candle(index * 1000, 100.0) for index in range(50)]

    report = liquidity.build(flat)

    assert report.samples == 0
    assert report.mean_bps is None
    assert report.median_bps is None
    assert report.roll_bps is None
    assert report.grade == "unknown"
    assert report.points == ()


def test_alternating_closes_give_a_roll_estimate() -> None:
    candles = [
        _candle(index * 1000, 100.0 + (index % 2), range_pct=0.1)
        for index in range(40)
    ]

    report = liquidity.build(candles)

    assert report.roll_bps is not None
    assert report.roll_bps > 0


def test_trending_closes_have_no_roll_estimate() -> None:
    candles = [_candle(index * 1000, 100.0 + index, range_pct=0.1) for index in range(40)]

    report = liquidity.build(candles)

    assert report.roll_bps is None


def test_summary_order_and_series_cap() -> None:
    report = liquidity.build(_series(range_pct=0.5, length=600))

    assert report.p25_bps is not None and report.p75_bps is not None
    assert report.median_bps is not None
    assert report.p25_bps <= report.median_bps <= report.p75_bps
    assert report.samples == 599
    assert len(report.points) == liquidity.MAX_POINTS
    # The series keeps the newest points.
    assert report.points[-1].open_time_ms == 599 * 1000


def test_one_bar_has_no_pairs() -> None:
    report = liquidity.build([_candle(0, 100.0, 1.0)])

    assert report.samples == 0
    assert report.roll_bps is None


async def test_service_reads_the_normalized_symbol() -> None:
    repo = FakeReadRepository(candles=_series(range_pct=0.5))

    report = await QueryService(repo).liquidity_report(
        TENANT_ID, " btcusdt ", "1h", 0, 10**12
    )

    assert repo.calls[0][1] == "BTCUSDT"
    assert report.samples > 0


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms must not be after to_ms"),
        ({"from_ms": -1}, "must not be negative"),
    ],
)
async def test_service_rejects_invalid_requests(
    kwargs: dict[str, Any], message: str
) -> None:
    params: dict[str, Any] = {"interval": "1m", "from_ms": 0, "to_ms": 1_000}
    params.update(kwargs)

    with pytest.raises(ValidationError, match=message):
        await QueryService(FakeReadRepository()).liquidity_report(
            TENANT_ID,
            "BTCUSDT",
            params["interval"],
            params["from_ms"],
            params["to_ms"],
        )


async def test_route_returns_the_report() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=_series(range_pct=0.5))
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/liquidity",
            params={"symbol": "btcusdt", "interval": "1h"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["grade"] in {"tight", "normal", "wide"}
    assert body["median_bps"] is not None
    assert len(body["points"]) == body["samples"]


async def test_route_rejects_invalid_parameters() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/liquidity",
            params={"symbol": "BTCUSDT", "from_ms": 10, "to_ms": 5},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
