"""Tests for the GARCH(1,1) volatility forecast."""

from __future__ import annotations

import math
import random
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import garch
from app.domain.errors import ValidationError
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository, make_candles


def _garch_closes(
    seed: int = 11,
    n: int = 400,
    alpha: float = 0.1,
    beta: float = 0.8,
) -> list[float]:
    """Simulate a GARCH(1,1) price path from seeded returns."""
    rng = random.Random(seed)
    omega = 1e-6
    variance = omega / (1 - alpha - beta)
    closes = [100.0]
    for _ in range(n):
        value = rng.gauss(0, math.sqrt(variance))
        closes.append(closes[-1] * math.exp(value))
        variance = omega + alpha * value * value + beta * variance
    return closes


def _spike_closes() -> list[float]:
    """A quiet stretch ending in a violent move, so latest vol is far above it."""
    rng = random.Random(3)
    closes = [100.0]
    for _ in range(240):
        closes.append(closes[-1] * math.exp(rng.gauss(0, 0.0005)))
    for _ in range(6):
        closes.append(closes[-1] * math.exp(0.05))
    return closes


def test_flat_series_has_near_zero_volatility() -> None:
    report = garch.build(make_candles([100.0] * 60), "1h")

    assert report.realized_vol == pytest.approx(0.0, abs=1e-3)
    assert report.latest_vol == pytest.approx(0.0, abs=1e-3)
    assert all(step == pytest.approx(0.0, abs=1e-3) for step in report.forecast)


def test_synthetic_clustering_recovers_persistence() -> None:
    report = garch.build(make_candles(_garch_closes()), "1h")

    assert 0 < report.persistence < 1
    assert report.persistence > 0.3
    assert report.alpha >= 0
    assert report.beta >= 0
    assert report.long_run_vol > 0
    assert report.log_likelihood < 0


def test_forecast_mean_reverts_toward_the_long_run() -> None:
    report = garch.build(make_candles(_spike_closes()), "1h", horizon=30)

    assert len(report.forecast) == 30
    assert report.latest_vol > report.long_run_vol
    assert report.forecast[0] > report.forecast[-1]
    assert abs(report.forecast[-1] - report.long_run_vol) < abs(
        report.forecast[0] - report.long_run_vol
    )


def test_volatility_scales_with_the_interval() -> None:
    closes = _garch_closes()

    hourly = garch.build(make_candles(closes), "1h")
    daily = garch.build(make_candles(closes), "1d")

    # 24 hourly bars per day: the same returns annualize sqrt(24) larger.
    assert hourly.realized_vol / daily.realized_vol == pytest.approx(
        math.sqrt(24), rel=1e-6
    )


def test_fit_is_deterministic() -> None:
    closes = _garch_closes()

    assert garch.build(make_candles(closes), "1h") == garch.build(
        make_candles(closes), "1h"
    )


def test_short_window_is_rejected() -> None:
    with pytest.raises(ValidationError, match="returns"):
        garch.build(make_candles([100.0 + index for index in range(10)]), "1h")


def test_horizon_is_validated() -> None:
    with pytest.raises(ValidationError, match="horizon"):
        garch.checked_horizon(0)
    with pytest.raises(ValidationError, match="horizon"):
        garch.checked_horizon(1000)


async def test_service_reads_the_normalized_symbol() -> None:
    repo = FakeReadRepository(candles=make_candles(_garch_closes(n=120)))

    report = await QueryService(repo).garch_forecast(
        TENANT_ID, " btcusdt ", "1h", 0, 10**12, 5
    )

    assert repo.calls[0][1] == "BTCUSDT"
    assert len(report.forecast) == 5


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms must not be after to_ms"),
        ({"horizon": 0}, "horizon"),
    ],
)
async def test_service_rejects_invalid_requests(
    kwargs: dict[str, Any], message: str
) -> None:
    params: dict[str, Any] = {
        "interval": "1m",
        "from_ms": 0,
        "to_ms": 1_000,
        "horizon": 5,
    }
    params.update(kwargs)

    with pytest.raises(ValidationError, match=message):
        await QueryService(FakeReadRepository()).garch_forecast(
            TENANT_ID,
            "BTCUSDT",
            params["interval"],
            params["from_ms"],
            params["to_ms"],
            params["horizon"],
        )


async def test_route_returns_the_forecast() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=make_candles(_garch_closes(n=120)))
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/garch",
            params={"symbol": "btcusdt", "interval": "1h", "horizon": 5},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["horizon"] == 5
    assert len(body["forecast"]) == 5


@pytest.mark.parametrize(
    "params",
    [
        {"horizon": 0},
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
            "/v1/garch",
            params={"symbol": "BTCUSDT", **params},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
