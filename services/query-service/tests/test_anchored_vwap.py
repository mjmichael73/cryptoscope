"""Tests for anchored VWAP and its deviation bands."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import anchored_vwap
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _candle(
    index: int,
    price: float,
    volume: float = 1.0,
    high: float | None = None,
    low: float | None = None,
) -> Candle:
    return Candle(
        open_time_ms=index * 60_000,
        open=price,
        high=price if high is None else high,
        low=price if low is None else low,
        close=price,
        volume=volume,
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
            "/v1/anchored-vwap", params=params, headers={"X-Tenant-Id": TENANT_ID}
        )


def test_constant_price_collapses_the_bands() -> None:
    series = anchored_vwap.build([_candle(i, 100.0) for i in range(5)], bands=2)

    for point in series.points:
        assert point.vwap == pytest.approx(100.0)
        assert point.upper == pytest.approx((100.0, 100.0))
        assert point.lower == pytest.approx((100.0, 100.0))


def test_vwap_is_volume_weighted() -> None:
    series = anchored_vwap.build(
        [_candle(0, 10.0, volume=1), _candle(1, 20.0, volume=3)]
    )

    assert series.points[-1].vwap == pytest.approx(17.5)
    assert series.points[-1].cumulative_volume == pytest.approx(4.0)


def test_bands_widen_with_dispersion() -> None:
    tight = anchored_vwap.build([_candle(0, 100.0), _candle(1, 101.0)], bands=2)
    wide = anchored_vwap.build([_candle(0, 100.0), _candle(1, 200.0)], bands=2)

    assert wide.points[-1].upper[1] - wide.points[-1].vwap > (
        tight.points[-1].upper[1] - tight.points[-1].vwap
    )
    point = wide.points[-1]
    assert point.upper[0] < point.upper[1]
    assert point.lower[1] < point.lower[0]
    # Symmetric around the mean.
    assert point.upper[1] - point.vwap == pytest.approx(point.vwap - point.lower[1])


def test_zero_volume_falls_back_to_an_unweighted_mean() -> None:
    series = anchored_vwap.build(
        [_candle(0, 10.0, volume=0), _candle(1, 20.0, volume=0)]
    )

    assert series.points[0].vwap == pytest.approx(10.0)
    assert series.points[1].vwap == pytest.approx(15.0)
    assert series.points[1].cumulative_volume == 0.0


def test_anchor_skips_earlier_bars() -> None:
    candles = [_candle(i, float(i + 1)) for i in range(5)]

    series = anchored_vwap.build(candles, anchor_ms=2 * 60_000)

    assert series.anchor_ms == 2 * 60_000
    assert [point.open_time_ms for point in series.points] == [
        2 * 60_000,
        3 * 60_000,
        4 * 60_000,
    ]


def test_anchor_past_the_last_bar_is_empty() -> None:
    series = anchored_vwap.build([_candle(0, 1.0)], anchor_ms=99_999)

    assert series.points == ()
    assert series.anchor_ms == 99_999


def test_typical_price_uses_the_full_range() -> None:
    # (high + low + close) / 3 = (110 + 90 + 100) / 3 = 100.
    series = anchored_vwap.build([_candle(0, 100.0, high=110, low=90)])

    assert series.points[0].vwap == pytest.approx(100.0)


def test_empty_window_has_no_points() -> None:
    series = anchored_vwap.build([])

    assert series.points == ()
    assert series.anchor_ms == 0


@pytest.mark.parametrize("bands", [0, 4])
def test_band_bounds_are_validated(bands: int) -> None:
    with pytest.raises(ValidationError):
        anchored_vwap.checked_bands(bands)


async def test_service_reads_the_normalized_symbol() -> None:
    repo = FakeReadRepository(candles=[_candle(0, 100.0)])

    await QueryService(repo).get_anchored_vwap(
        TENANT_ID, " btcusdt ", "1h", 0, 1_000
    )

    assert repo.calls[0][1] == "BTCUSDT"


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms must not be after to_ms"),
        ({"from_ms": -1}, "must not be negative"),
        ({"anchor_ms": 500, "from_ms": 1_000, "to_ms": 2_000}, "inside the requested window"),
        ({"bands": 0}, "bands must be between"),
        ({"bands": 4}, "bands must be between"),
    ],
)
async def test_service_rejects_invalid_requests(
    kwargs: dict[str, Any], message: str
) -> None:
    params: dict[str, Any] = {
        "interval": "1m",
        "from_ms": 0,
        "to_ms": 1_000,
        "anchor_ms": None,
        "bands": 2,
    }
    params.update(kwargs)

    with pytest.raises(ValidationError, match=message):
        await QueryService(FakeReadRepository()).get_anchored_vwap(
            TENANT_ID,
            "BTCUSDT",
            params["interval"],
            params["from_ms"],
            params["to_ms"],
            params["anchor_ms"],
            params["bands"],
        )


async def test_route_returns_the_series() -> None:
    repo = FakeReadRepository(candles=[_candle(0, 10.0, volume=1), _candle(1, 20.0, volume=3)])

    response = await _get({"symbol": "btcusdt", "interval": "1h", "bands": 1}, repo)

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["anchor_ms"] == 0
    assert body["bands"] == 1
    last = body["points"][-1]
    assert last["vwap"] == pytest.approx(17.5)
    assert last["upper"][0] > last["vwap"]
    assert last["lower"][0] < last["vwap"]
    assert last["upper"][0] - last["vwap"] == pytest.approx(last["vwap"] - last["lower"][0])
    assert last["cumulative_volume"] == pytest.approx(4.0)


@pytest.mark.parametrize(
    "params",
    [
        {"symbol": "BTCUSDT", "bands": 0},
        {"symbol": "BTCUSDT", "bands": 4},
        {"symbol": "BTCUSDT", "from_ms": 10, "to_ms": 5},
        {"symbol": "BTCUSDT", "from_ms": 0, "to_ms": 100, "anchor_ms": 200},
        {"symbol": "BTCUSDT", "interval": "7m"},
    ],
)
async def test_route_maps_bad_parameters_to_422(params: dict[str, Any]) -> None:
    response = await _get(params, FakeReadRepository(candles=[]))

    assert response.status_code == 422
