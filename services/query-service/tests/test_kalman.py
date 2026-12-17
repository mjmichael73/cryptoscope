"""Tests for the Kalman trend filter."""

from __future__ import annotations

import random
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import kalman
from app.domain.errors import ValidationError
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository, make_candles


def _stdev(values: list[float]) -> float:
    mean = sum(values) / len(values)
    return (sum((value - mean) ** 2 for value in values) / len(values)) ** 0.5


def _mean_abs_diff(values: list[float]) -> float:
    return sum(
        abs(values[index] - values[index - 1]) for index in range(1, len(values))
    ) / (len(values) - 1)


def test_constant_window_is_flat_with_shrinking_bands() -> None:
    report = kalman.build(make_candles([100.0] * 40))

    assert report.trend == "flat"
    assert report.final_slope == pytest.approx(0.0, abs=1e-9)
    assert report.points[-1].sigma < report.points[0].sigma


def test_ramp_recovers_the_slope() -> None:
    report = kalman.build(make_candles([100.0 + index for index in range(100)]))

    assert report.trend == "up"
    assert report.final_slope == pytest.approx(1.0, abs=0.2)
    assert report.final_slope_pct > 0
    assert report.up_bars > report.down_bars


def test_downtrend_is_classified_down() -> None:
    report = kalman.build(make_candles([200.0 - index for index in range(100)]))

    assert report.trend == "down"
    assert report.final_slope < 0


def test_noisy_input_is_smoothed() -> None:
    rng = random.Random(7)
    closes = [100 + rng.gauss(0, 1) for _ in range(80)]

    report = kalman.build(make_candles(closes))
    levels = [point.level for point in report.points]

    assert _mean_abs_diff(levels) < _mean_abs_diff(closes)
    assert _stdev(levels) < _stdev(closes) + 1.0


def test_higher_responsiveness_widens_the_bands() -> None:
    closes = [100 + (index % 7) * 0.3 for index in range(60)]

    tight = kalman.build(make_candles(closes), responsiveness=0.1)
    loose = kalman.build(make_candles(closes), responsiveness=20.0)

    assert loose.points[-1].sigma > tight.points[-1].sigma


def test_classification_counts_cover_every_bar() -> None:
    report = kalman.build(make_candles([100 + index for index in range(30)]))

    assert report.up_bars + report.down_bars + report.flat_bars == report.bars


def test_empty_window_reports_empty() -> None:
    report = kalman.build([])

    assert report.bars == 0
    assert report.points == ()
    assert report.trend == "flat"


def test_responsiveness_is_validated() -> None:
    with pytest.raises(ValidationError, match="responsiveness"):
        kalman.checked_responsiveness(0.0)
    with pytest.raises(ValidationError, match="responsiveness"):
        kalman.checked_responsiveness(100.0)


async def test_service_reads_the_normalized_symbol() -> None:
    repo = FakeReadRepository(candles=make_candles([100.0 + index for index in range(30)]))

    report = await QueryService(repo).kalman_trend(
        TENANT_ID, " btcusdt ", "1h", 0, 10**12, 1.0
    )

    assert repo.calls[0][1] == "BTCUSDT"
    assert report.bars == 30


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms must not be after to_ms"),
        ({"responsiveness": 0.0}, "responsiveness"),
    ],
)
async def test_service_rejects_invalid_requests(
    kwargs: dict[str, Any], message: str
) -> None:
    params: dict[str, Any] = {
        "interval": "1m",
        "from_ms": 0,
        "to_ms": 1_000,
        "responsiveness": 1.0,
    }
    params.update(kwargs)

    with pytest.raises(ValidationError, match=message):
        await QueryService(FakeReadRepository()).kalman_trend(
            TENANT_ID,
            "BTCUSDT",
            params["interval"],
            params["from_ms"],
            params["to_ms"],
            params["responsiveness"],
        )


async def test_route_returns_the_filter() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=make_candles([100.0 + index for index in range(40)]))
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/kalman",
            params={"symbol": "btcusdt", "interval": "1h"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["trend"] == "up"
    assert len(body["points"]) == 40


@pytest.mark.parametrize(
    "params",
    [
        {"responsiveness": 0.0},
        {"interval": "7m"},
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
            "/v1/kalman",
            params={"symbol": "BTCUSDT", **params},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
