"""Tests for the permutation entropy gauge."""

from __future__ import annotations

import math
import random

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import entropy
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


def test_monotone_ramp_is_perfectly_predictable() -> None:
    report = entropy.build(_candles([float(index) for index in range(100)]))

    assert report.normalized == pytest.approx(0.0)
    assert report.predictability == pytest.approx(1.0)
    assert report.dominant_pattern == "012"
    assert report.dominant_share == pytest.approx(1.0)
    assert report.effective_patterns == pytest.approx(1.0)


def test_alternating_zigzag_uses_two_patterns() -> None:
    closes = [1.0, 2.0] * 60

    report = entropy.build(_candles(closes))

    assert len(report.distribution) == 2
    assert report.normalized == pytest.approx(math.log(2) / math.log(6))
    assert report.ties > 0  # the repeated values are ties by construction


def test_shuffled_noise_is_near_maximal_entropy() -> None:
    rng = random.Random(5)
    closes = [rng.gauss(0, 1) for _ in range(400)]

    report = entropy.build(_candles(closes))

    assert report.normalized > 0.95
    assert report.predictability < 0.05
    assert report.effective_patterns > 5


def test_flat_window_counts_every_tie() -> None:
    report = entropy.build(_candles([100.0] * 50))

    assert report.ties == report.windows
    assert report.normalized == pytest.approx(0.0)
    assert report.dominant_pattern == "012"


def test_shares_sum_to_one() -> None:
    rng = random.Random(9)
    report = entropy.build(_candles([rng.gauss(0, 1) for _ in range(100)]))

    assert sum(row.share for row in report.distribution) == pytest.approx(1.0)
    assert sum(row.count for row in report.distribution) == report.windows


def test_short_window_is_rejected() -> None:
    with pytest.raises(ValidationError, match="at least 30"):
        entropy.build(_candles([float(index) for index in range(10)]))


def test_order_below_two_is_rejected() -> None:
    with pytest.raises(ValidationError, match="order"):
        entropy.build(_candles([1.0, 2.0, 3.0] * 20), order=1)


def test_non_finite_closes_are_skipped() -> None:
    closes = [float(index) for index in range(100)]
    candles = _candles(closes)
    candles.insert(5, Candle(300_000, 0, 0, 0, math.inf, 1.0))

    report = entropy.build(candles)

    assert report.skipped == 1
    assert report.windows == 98


async def test_service_reads_candles_for_the_tenant() -> None:
    repo = FakeReadRepository(candles=_candles([float(index) for index in range(100)]))

    report = await QueryService(repo).permutation_entropy(
        TENANT_ID, " btcusdt ", "1h", 0, 2**63 - 1
    )

    assert repo.calls == [(TENANT_ID, "BTCUSDT", "1h", 0, 2**63 - 1)]
    assert report.dominant_pattern == "012"


async def test_service_rejects_an_inverted_window() -> None:
    with pytest.raises(ValidationError, match="from_ms"):
        await QueryService(FakeReadRepository()).permutation_entropy(
            TENANT_ID, "BTCUSDT", "1m", 10, 5
        )


async def test_route_returns_the_gauge() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=_candles([float(index) for index in range(100)]))
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/entropy",
            params={"symbol": "btcusdt", "interval": "1h"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["normalized"] == pytest.approx(0.0)
    assert body["dominant_pattern"] == "012"
    assert body["distribution"][0]["share"] == pytest.approx(1.0)


async def test_route_rejects_a_short_window() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=_candles([1.0, 2.0, 3.0] * 3))
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/entropy",
            params={"symbol": "BTCUSDT"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
