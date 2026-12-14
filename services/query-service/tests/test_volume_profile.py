"""Tests for the volume profile: bin math, POC/value area, and the route."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.domain.volume_profile import build, checked_bins, checked_value_area
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _candle(
    low: float,
    high: float,
    volume: float,
    buy_volume: float = 0.0,
    open_time_ms: int = 0,
) -> Candle:
    return Candle(
        open_time_ms=open_time_ms,
        open=low,
        high=high,
        low=low,
        close=high,
        volume=volume,
        buy_volume=buy_volume,
    )


def _app(repo: FakeReadRepository) -> Any:
    app = create_app(Settings())
    app.state.query_service = QueryService(repo)
    return app


async def _get(params: dict[str, Any], repo: FakeReadRepository) -> Any:
    async with AsyncClient(
        transport=ASGITransport(app=_app(repo)), base_url="http://test"
    ) as client:
        return await client.get(
            "/v1/volume-profile", params=params, headers={"X-Tenant-Id": TENANT_ID}
        )


def _covered(profile, low: float, high: float) -> float:
    return sum(
        row.volume
        for row in profile.bins
        if row.price_low >= low and row.price_high <= high
    )


def test_one_bar_spreads_volume_uniformly_across_its_range() -> None:
    profile = build([_candle(100.0, 110.0, 10.0, 4.0)], bins=10, value_area=70.0)

    assert len(profile.bins) == 10
    assert profile.total_volume == pytest.approx(10.0)
    assert all(row.volume == pytest.approx(1.0) for row in profile.bins)
    assert profile.buy_volume == pytest.approx(4.0)
    assert profile.sell_volume == pytest.approx(6.0)
    assert sum(row.buy_volume for row in profile.bins) == pytest.approx(4.0)
    # A tie picks the lowest-price bin, then the area grows upward.
    assert profile.poc == pytest.approx(100.5)
    assert profile.value_area_low == pytest.approx(100.0)
    assert profile.value_area_high == pytest.approx(107.0)


def test_value_area_holds_at_least_the_requested_share() -> None:
    profile = build(
        [
            _candle(100.0, 101.0, 2.0),
            _candle(101.0, 102.0, 5.0),
            _candle(102.0, 103.0, 1.0),
            _candle(103.0, 104.0, 1.0),
            _candle(104.0, 105.0, 1.0),
        ],
        bins=10,
        value_area=70.0,
    )

    covered = _covered(profile, profile.value_area_low, profile.value_area_high)
    assert covered >= profile.total_volume * 0.7
    # The 101-102 bar carries half the volume, so it must contain the POC.
    assert 101.0 <= profile.poc < 102.0


def test_single_price_bar_lands_in_one_bin() -> None:
    profile = build(
        [_candle(100.0, 110.0, 10.0), _candle(105.0, 105.0, 5.0)],
        bins=10,
        value_area=70.0,
    )

    assert profile.total_volume == pytest.approx(15.0)
    # 105 is a bin boundary, so the flat bar lands in [105, 106).
    assert profile.bins[5].volume == pytest.approx(6.0)


def test_flat_window_collapses_to_one_bin() -> None:
    profile = build([_candle(100.0, 100.0, 2.0), _candle(100.0, 100.0, 3.0)])

    assert len(profile.bins) == 1
    assert profile.bins[0].price_low == profile.bins[0].price_high == 100.0
    assert profile.bins[0].volume == pytest.approx(5.0)
    assert profile.poc == pytest.approx(100.0)
    assert profile.value_area_low == profile.value_area_high == 100.0


def test_empty_window_has_no_poc_or_value_area() -> None:
    profile = build([])

    assert profile.bins == ()
    assert profile.poc is None
    assert profile.value_area_low is None
    assert profile.value_area_high is None
    assert profile.total_volume == 0.0


def test_zero_volume_window_keeps_bins_but_has_no_poc() -> None:
    profile = build([_candle(100.0, 110.0, 0.0)], bins=10)

    assert len(profile.bins) == 10
    assert profile.poc is None
    assert profile.value_area_low is None
    assert profile.total_volume == 0.0


def test_bin_and_value_area_bounds_are_validated() -> None:
    assert checked_bins(10) == 10
    assert checked_bins(200) == 200
    with pytest.raises(ValidationError):
        checked_bins(9)
    with pytest.raises(ValidationError):
        checked_bins(201)
    assert checked_value_area(50) == 50
    assert checked_value_area(95) == 95
    with pytest.raises(ValidationError):
        checked_value_area(49.9)
    with pytest.raises(ValidationError):
        checked_value_area(95.1)


async def test_service_reads_the_normalized_symbol() -> None:
    repo = FakeReadRepository(candles=[_candle(100.0, 110.0, 4.0)])

    profile = await QueryService(repo).volume_profile(
        TENANT_ID, " btcusdt ", "1m", 0, 1_000, 12, 80.0
    )

    assert profile.total_volume == pytest.approx(4.0)
    assert repo.calls[0][1] == "BTCUSDT"


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms must not be after to_ms"),
        ({"from_ms": -1}, "must not be negative"),
        ({"bins": 5}, "bins must be between"),
        ({"value_area": 99.0}, "value_area must be between"),
    ],
)
async def test_service_rejects_invalid_requests(
    kwargs: dict[str, Any], message: str
) -> None:
    repo = FakeReadRepository(candles=[])
    params = {"interval": "1m", "from_ms": 0, "to_ms": 1_000, "bins": 48, "value_area": 70.0}
    params.update(kwargs)

    with pytest.raises(ValidationError, match=message):
        await QueryService(repo).volume_profile(
            TENANT_ID,
            "BTCUSDT",
            params["interval"],
            params["from_ms"],
            params["to_ms"],
            params["bins"],
            params["value_area"],
        )


async def test_route_returns_the_profile() -> None:
    repo = FakeReadRepository(
        candles=[_candle(100.0, 102.0, 4.0, 2.0), _candle(102.0, 104.0, 6.0, 1.0)]
    )

    response = await _get(
        {"symbol": "btcusdt", "interval": "1m", "bins": 10, "value_area": 70}, repo
    )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert len(body["bins"]) == 10
    assert body["total_volume"] == pytest.approx(10.0)
    assert body["buy_volume"] == pytest.approx(3.0)
    assert body["sell_volume"] == pytest.approx(7.0)
    assert body["poc"] is not None
    assert body["value_area_low"] <= body["poc"] <= body["value_area_high"]


@pytest.mark.parametrize(
    "params",
    [
        {"symbol": "BTCUSDT", "bins": 5},
        {"symbol": "BTCUSDT", "value_area": 100},
        {"symbol": "BTCUSDT", "from_ms": 10, "to_ms": 5},
        {"symbol": "BTCUSDT", "interval": "7m"},
    ],
)
async def test_route_maps_bad_parameters_to_422(params: dict[str, Any]) -> None:
    response = await _get(params, FakeReadRepository(candles=[]))

    assert response.status_code == 422
