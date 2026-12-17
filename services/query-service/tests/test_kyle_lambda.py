"""Tests for the Kyle's lambda price-impact estimate."""

from __future__ import annotations

import math
import random

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import kyle_lambda
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _flows(seed: int, count: int) -> list[float]:
    rng = random.Random(seed)
    return [rng.uniform(-1, 1) for _ in range(count)]


def _candle(close: float, volume: float, buy: float, ts_ms: int = 0) -> Candle:
    return Candle(
        open_time_ms=ts_ms,
        open=close,
        high=close,
        low=close,
        close=close,
        volume=volume,
        buy_volume=buy,
    )


def _flow_candles(
    flows: list[float],
    beta: float,
    noise: float = 0.0,
    seed: int = 7,
    volume: float = 100.0,
) -> list[Candle]:
    """A price path whose returns are ``beta * flow`` plus seeded noise."""
    rng = random.Random(seed)
    close = 100.0
    candles = [
        _candle(close, volume, (flows[0] + 1) / 2 * volume, ts_ms=0)
    ]
    for index, flow in enumerate(flows[1:], start=1):
        ret_bps = beta * flow + (rng.gauss(0, noise) if noise else 0.0)
        close = close * math.exp(ret_bps / 10_000)
        candles.append(
            _candle(
                close,
                volume,
                (flow + 1) / 2 * volume,
                ts_ms=index * 60_000,
            )
        )
    return candles


def test_recovers_a_known_lambda() -> None:
    flows = _flows(3, 120)

    report = kyle_lambda.build(_flow_candles(flows, beta=5.0))

    assert report.lambda_bps == pytest.approx(5.0, abs=1e-6)
    assert report.r_squared == pytest.approx(1.0)
    assert report.impact_label == "flow-driven"
    assert report.t_stat > 0
    assert report.returns == len(flows) - 1


def test_uncorrelated_flow_reads_as_noise() -> None:
    flows = _flows(5, 300)

    report = kyle_lambda.build(_flow_candles(flows, beta=1.0, noise=150.0))

    assert abs(report.lambda_bps) < 1.0
    assert report.r_squared < kyle_lambda.MIXED_BAND
    assert report.impact_label == "noise-dominated"


def test_one_sigma_impact_scales_with_flow_dispersion() -> None:
    flows = _flows(9, 120)

    report = kyle_lambda.build(_flow_candles(flows, beta=2.0))

    mean_flow = sum(p.flow for p in report.points) / report.returns
    variance = sum((p.flow - mean_flow) ** 2 for p in report.points) / report.returns
    assert report.impact_1sigma_bps == pytest.approx(
        report.lambda_bps * variance**0.5
    )


def test_zero_flow_variance_is_rejected() -> None:
    candles = [
        _candle(100.0 + index, 100.0, 50.0, ts_ms=index * 60_000)
        for index in range(40)
    ]

    with pytest.raises(ValidationError, match="variance"):
        kyle_lambda.build(candles)


def test_short_window_is_rejected() -> None:
    flows = [0.5] * 10

    with pytest.raises(ValidationError, match="at least 30"):
        kyle_lambda.build(_flow_candles(flows, beta=1.0))


def test_zero_volume_bars_are_skipped() -> None:
    flows = _flows(11, 60)
    candles = _flow_candles(flows, beta=3.0)
    candles.insert(10, _candle(candles[9].close, 0.0, 0.0, ts_ms=9 * 60_000))

    report = kyle_lambda.build(candles)

    assert report.skipped == 1
    assert report.returns == len(flows) - 1


def test_legacy_rows_read_as_all_sell() -> None:
    candles = [
        _candle(100.0 + index, 10.0 + index % 7, 0.0, ts_ms=index * 60_000)
        for index in range(40)
    ]

    report = kyle_lambda.build(candles)

    assert report.buy_share == 0.0


async def test_service_reads_candles_for_the_tenant() -> None:
    flows = _flows(13, 60)
    repo = FakeReadRepository(candles=_flow_candles(flows, beta=2.0))

    report = await QueryService(repo).kyle_lambda(
        TENANT_ID, " btcusdt ", "1h", 0, 2**63 - 1
    )

    assert repo.calls == [(TENANT_ID, "BTCUSDT", "1h", 0, 2**63 - 1)]
    assert report.lambda_bps == pytest.approx(2.0, abs=1e-6)


async def test_service_rejects_an_inverted_window() -> None:
    with pytest.raises(ValidationError, match="from_ms"):
        await QueryService(FakeReadRepository()).kyle_lambda(
            TENANT_ID, "BTCUSDT", "1m", 10, 5
        )


async def test_route_returns_the_estimate() -> None:
    flows = _flows(17, 60)
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=_flow_candles(flows, beta=4.0))
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/kyle-lambda",
            params={"symbol": "btcusdt", "interval": "1h"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["lambda_bps"] == pytest.approx(4.0, abs=1e-6)
    assert body["impact_label"] == "flow-driven"
    assert len(body["points"]) == len(flows) - 1


async def test_route_rejects_a_short_window() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=_flow_candles([0.5] * 10, beta=1.0))
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/kyle-lambda",
            params={"symbol": "BTCUSDT"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
