"""Tests for the Fibonacci swing map."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import fibonacci
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _series(prices: list[float], span: float = 0.0) -> list[Candle]:
    """One candle per price; ``span`` widens high/low symmetrically."""
    return [
        Candle(
            open_time_ms=index * 1000,
            open=price,
            high=price + span,
            low=price - span,
            close=price,
            volume=1.0,
        )
        for index, price in enumerate(prices)
    ]


def _level(report: fibonacci.FibMap, ratio: float) -> fibonacci.Level:
    return next(level for level in report.levels if level.ratio == ratio)


def test_up_leg_ladder_and_zone() -> None:
    # Low pivot at 8, high pivot at 14, close at 11 = the 50% retracement.
    report = fibonacci.build(_series([10, 8, 9, 14, 11]), lookback=1)

    assert report.leg is not None
    assert report.leg.direction == "up"
    assert report.leg.low == 8
    assert report.leg.high == 14
    assert report.retracement_pct == pytest.approx(50.0)
    assert report.current_zone == "38.2% – 50%"
    assert _level(report, 0.5).price == pytest.approx(11.0)
    assert _level(report, 0.618).price == pytest.approx(14 - 0.618 * 6)
    assert _level(report, 1.272).price == pytest.approx(14 + 0.272 * 6)
    assert _level(report, 1.272).kind == "extension"
    assert report.nearest_level is not None
    assert report.nearest_level.ratio == 0.5
    assert report.distance_pct == pytest.approx(0.0)


def test_down_leg_is_the_mirror() -> None:
    # High pivot at 12, low pivot at 6, close at 9 = the 50% retracement.
    report = fibonacci.build(_series([10, 12, 11, 6, 9]), lookback=1)

    assert report.leg is not None
    assert report.leg.direction == "down"
    assert report.retracement_pct == pytest.approx(50.0)
    assert _level(report, 0.5).price == pytest.approx(9.0)
    assert _level(report, 0.618).price == pytest.approx(6 + 0.618 * 6)
    assert _level(report, 1.618).price == pytest.approx(6 - 0.618 * 6)


def test_newest_alternating_pair_wins() -> None:
    # Pivots: low 8, high 14, low 7. The newest pair is high 14 -> low 7.
    report = fibonacci.build(_series([10, 8, 9, 14, 11, 7, 8]), lookback=1)

    assert report.leg is not None
    assert report.leg.direction == "down"
    assert report.leg.origin_ms == 3000
    assert report.leg.end_ms == 5000
    assert report.leg.high == 14
    assert report.leg.low == 7


def test_close_beyond_the_swing_reports_extension() -> None:
    # Down leg 13 -> 6, then price breaks lower without a newer pivot high.
    report = fibonacci.build(_series([10, 11, 13, 12, 6, 8, 7, 5]), lookback=2)

    assert report.retracement_pct is not None
    assert report.retracement_pct < 0
    assert report.current_zone == "beyond swing"
    assert report.nearest_level is not None
    assert report.nearest_level.ratio == 1.272


def test_close_beyond_the_origin() -> None:
    report = fibonacci.build(_series([10, 8, 9, 14, 5]), lookback=1)

    assert report.retracement_pct is not None
    assert report.retracement_pct > 100
    assert report.current_zone == "beyond origin"


def test_monotonic_series_has_no_leg() -> None:
    report = fibonacci.build(_series([1, 2, 3, 4, 5]), lookback=1)

    assert report.leg is None
    assert report.levels == ()
    assert report.current_zone is None
    assert report.nearest_level is None


def test_flat_series_has_no_leg() -> None:
    report = fibonacci.build(_series([10, 10, 10, 10]), lookback=1)

    assert report.leg is None


def test_empty_series() -> None:
    report = fibonacci.build([])

    assert report.bars == 0
    assert report.leg is None
    assert report.close == 0


def test_lookback_is_validated() -> None:
    with pytest.raises(ValidationError, match="lookback"):
        fibonacci.checked_lookback(0)
    with pytest.raises(ValidationError, match="lookback"):
        fibonacci.checked_lookback(51)


async def test_service_reads_the_normalized_symbol() -> None:
    repo = FakeReadRepository(candles=_series([10, 8, 9, 14, 11]))

    report = await QueryService(repo).fibonacci_map(
        TENANT_ID, " btcusdt ", "1h", 0, 10**12, 1
    )

    assert repo.calls[0][1] == "BTCUSDT"
    assert report.leg is not None


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms must not be after to_ms"),
        ({"lookback": 0}, "lookback"),
    ],
)
async def test_service_rejects_invalid_requests(
    kwargs: dict[str, Any], message: str
) -> None:
    params: dict[str, Any] = {
        "interval": "1m",
        "from_ms": 0,
        "to_ms": 1_000,
        "lookback": fibonacci.DEFAULT_LOOKBACK,
    }
    params.update(kwargs)

    with pytest.raises(ValidationError, match=message):
        await QueryService(FakeReadRepository()).fibonacci_map(
            TENANT_ID,
            "BTCUSDT",
            params["interval"],
            params["from_ms"],
            params["to_ms"],
            params["lookback"],
        )


async def test_route_returns_the_ladder() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=_series([10, 8, 9, 14, 11]))
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/fibonacci",
            params={"symbol": "btcusdt", "interval": "1h", "lookback": 1},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["leg"]["direction"] == "up"
    assert body["current_zone"] == "38.2% – 50%"
    assert len(body["levels"]) == 7


@pytest.mark.parametrize("params", [{"lookback": 0}, {"lookback": 51}, {"from_ms": 5, "to_ms": 1}])
async def test_route_rejects_invalid_parameters(params: dict[str, Any]) -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/fibonacci",
            params={"symbol": "BTCUSDT", **params},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
