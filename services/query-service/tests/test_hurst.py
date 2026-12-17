"""Tests for the Hurst persistence gauge."""

from __future__ import annotations

import math
import random
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import hurst
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _series(closes: list[float]) -> list[Candle]:
    return [
        Candle(
            open_time_ms=index * 1000,
            open=close,
            high=close,
            low=close,
            close=close,
            volume=1.0,
        )
        for index, close in enumerate(closes)
    ]


def _walk(length: int = 512, seed: int = 7) -> list[Candle]:
    rng = random.Random(seed)
    price = 100.0
    closes = [price]
    for _ in range(length - 1):
        price *= math.exp(rng.gauss(0, 0.01))
        closes.append(price)
    return _series(closes)


def test_random_walk_lands_near_half() -> None:
    report = hurst.build(_walk())

    assert report.hurst is not None
    assert 0.35 <= report.hurst <= 0.65
    assert report.classification in {"random", "trending", "mean-reverting"}
    assert report.r_squared is not None


def test_trending_series_reads_persistent() -> None:
    # Momentum: each return partly repeats the last one, so increments
    # reinforce each other the way a persistent market does.
    rng = random.Random(11)
    momentum = 0.0
    closes = [100.0]
    for _ in range(511):
        momentum = 0.5 * momentum + rng.gauss(0, 0.005)
        closes.append(closes[-1] * math.exp(momentum))

    report = hurst.build(_series(closes))

    assert report.hurst is not None
    assert report.hurst > 0.55
    assert report.classification == "trending"


def test_alternating_series_reads_mean_reverting() -> None:
    closes = [100.0]
    for index in range(511):
        closes.append(closes[-1] * (1.01 if index % 2 == 0 else 1 / 1.01))

    report = hurst.build(_series(closes))

    assert report.hurst is not None
    assert report.hurst < 0.45
    assert report.classification == "mean-reverting"


def test_flat_series_has_no_estimate() -> None:
    report = hurst.build(_series([100.0] * 200))

    assert report.hurst is None
    assert report.r_squared is None
    assert report.classification == "insufficient"
    assert report.points == ()


def test_short_window_has_no_estimate() -> None:
    report = hurst.build(_series([100.0 + index for index in range(10)]))

    assert report.hurst is None
    assert report.classification == "insufficient"
    assert report.bars == 10


def test_points_span_both_lag_bounds() -> None:
    report = hurst.build(_walk(), min_lag=8, max_lag=64)

    lags = [point.lag for point in report.points]
    assert lags[0] == 8
    assert lags[-1] == 64
    assert lags == sorted(set(lags))
    assert all(point.chunks >= hurst.MIN_CHUNKS for point in report.points)
    assert all(point.mean_rs > 0 for point in report.points)


def test_lags_are_validated() -> None:
    with pytest.raises(ValidationError, match="lags must be between"):
        hurst.checked_lags(2, 64)
    with pytest.raises(ValidationError, match="lags must be between"):
        hurst.checked_lags(8, 2000)
    with pytest.raises(ValidationError, match="at least twice"):
        hurst.checked_lags(32, 40)


async def test_service_reads_the_normalized_symbol() -> None:
    repo = FakeReadRepository(candles=_walk())

    report = await QueryService(repo).hurst_gauge(
        TENANT_ID, " btcusdt ", "1h", 0, 10**12, 8, 64
    )

    assert repo.calls[0][1] == "BTCUSDT"
    assert report.hurst is not None


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms must not be after to_ms"),
        ({"min_lag": 2}, "lags must be between"),
        ({"max_lag": 12}, "at least twice"),
    ],
)
async def test_service_rejects_invalid_requests(
    kwargs: dict[str, Any], message: str
) -> None:
    params: dict[str, Any] = {
        "interval": "1m",
        "from_ms": 0,
        "to_ms": 1_000_000,
        "min_lag": 8,
        "max_lag": 64,
    }
    params.update(kwargs)

    with pytest.raises(ValidationError, match=message):
        await QueryService(FakeReadRepository()).hurst_gauge(
            TENANT_ID,
            "BTCUSDT",
            params["interval"],
            params["from_ms"],
            params["to_ms"],
            params["min_lag"],
            params["max_lag"],
        )


async def test_route_returns_the_gauge() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository(candles=_walk()))
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/hurst",
            params={"symbol": "btcusdt", "interval": "1h", "min_lag": 8, "max_lag": 64},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["classification"] in {"random", "trending", "mean-reverting"}
    assert body["points"][0]["lag"] == 8
    assert body["points"][-1]["lag"] == 64


@pytest.mark.parametrize(
    "params",
    [
        {"min_lag": 2},
        {"max_lag": 5000},
        {"min_lag": 32, "max_lag": 40},
        {"from_ms": 10, "to_ms": 5},
    ],
)
async def test_route_rejects_invalid_parameters(params: dict[str, Any]) -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/hurst",
            params={"symbol": "BTCUSDT", **params},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
