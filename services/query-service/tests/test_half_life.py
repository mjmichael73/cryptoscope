"""Tests for the mean-reversion half-life fit."""

from __future__ import annotations

import math
import random

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import half_life
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _candles(closes: list[float]) -> list[Candle]:
    return [
        Candle(
            open_time_ms=index * 60_000,
            open=close,
            high=close,
            low=close,
            close=close,
            volume=1.0,
        )
        for index, close in enumerate(closes)
    ]


def _ou_closes(
    theta: float = 0.1,
    mu: float = 100.0,
    sigma: float = 0.1,
    n: int = 3000,
    seed: int = 3,
) -> list[float]:
    """An OU path around ``mu`` with the given per-bar pull and noise."""
    rng = random.Random(seed)
    x = math.log(mu)
    target = math.log(mu)
    closes = []
    for _ in range(n):
        x = x + theta * (target - x) + rng.gauss(0, sigma)
        closes.append(math.exp(x))
    return closes


def test_recovers_the_half_life_of_a_synthetic_ou_path() -> None:
    report = half_life.build(_candles(_ou_closes(theta=0.1)))

    expected = math.log(2) / -math.log(1 - 0.1)
    assert report.phi == pytest.approx(0.9, abs=0.01)
    assert report.half_life == pytest.approx(expected, rel=0.1)
    assert report.label == "mean_reverting"
    assert report.band_lower < report.long_run_price < report.band_upper


def test_random_walk_has_no_meaningful_half_life() -> None:
    rng = random.Random(7)
    closes = [100.0]
    for _ in range(999):
        closes.append(closes[-1] * math.exp(rng.gauss(0, 0.01)))

    report = half_life.build(_candles(closes))

    assert report.phi == pytest.approx(1.0, abs=0.02)
    assert report.label == "random_walk"


def test_explosive_series_reads_as_trending() -> None:
    rng = random.Random(11)
    x = 4.0
    closes = []
    for _ in range(100):
        x = 1.03 * x + rng.gauss(0, 0.002)
        closes.append(math.exp(x))

    report = half_life.build(_candles(closes))

    assert report.phi > 1.0
    assert report.half_life is None
    assert report.label == "trending"


def test_latest_price_above_the_mean_has_a_positive_z() -> None:
    closes = _ou_closes() + [200.0]

    report = half_life.build(_candles(closes))

    assert report.z_score > 0
    assert report.points[-1].z_score > 0


def test_short_window_is_rejected() -> None:
    with pytest.raises(ValidationError, match="at least 30"):
        half_life.build(_candles([100.0 + index for index in range(10)]))


def test_flat_prices_are_rejected() -> None:
    with pytest.raises(ValidationError, match="variance"):
        half_life.build(_candles([100.0] * 40))


def test_non_positive_closes_are_skipped() -> None:
    candles = _candles(_ou_closes(n=200))
    candles.insert(5, Candle(300_000, 0.0, 0.0, 0.0, 0.0, 1.0))

    report = half_life.build(candles)

    assert report.skipped == 1
    assert report.prices == 200


async def test_service_reads_candles_for_the_tenant() -> None:
    repo = FakeReadRepository(candles=_candles(_ou_closes(n=300)))

    report = await QueryService(repo).half_life(
        TENANT_ID, " btcusdt ", "1h", 0, 2**63 - 1
    )

    assert repo.calls == [(TENANT_ID, "BTCUSDT", "1h", 0, 2**63 - 1)]
    assert report.label == "mean_reverting"


async def test_service_rejects_an_inverted_window() -> None:
    with pytest.raises(ValidationError, match="from_ms"):
        await QueryService(FakeReadRepository()).half_life(
            TENANT_ID, "BTCUSDT", "1m", 10, 5
        )


async def test_route_returns_the_fit() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=_candles(_ou_closes(n=300)))
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/half-life",
            params={"symbol": "btcusdt", "interval": "1h"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["label"] == "mean_reverting"
    assert body["half_life"] is not None
    assert len(body["points"]) == body["prices"]


async def test_route_rejects_a_short_window() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=_candles([100.0 + index for index in range(10)]))
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/half-life",
            params={"symbol": "BTCUSDT"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
