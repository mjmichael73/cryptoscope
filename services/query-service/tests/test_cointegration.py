"""Tests for the cointegration pairs scan."""

from __future__ import annotations

import random
from dataclasses import replace
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import cointegration
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _series(closes: list[float], start_ms: int = 0, step_ms: int = 60_000) -> list[Candle]:
    return [
        Candle(
            open_time_ms=start_ms + index * step_ms,
            open=close,
            high=close,
            low=close,
            close=close,
            volume=1.0,
        )
        for index, close in enumerate(closes)
    ]


def _ou_leg(n: int = 200, seed: int = 5) -> list[float]:
    rng = random.Random(seed)
    values = [100.0]
    for _ in range(n - 1):
        values.append(100 + 0.9 * (values[-1] - 100) + rng.gauss(0, 0.5))
    return values


def _cointegrated_pair(seed: int = 5) -> tuple[list[Candle], list[Candle]]:
    rng = random.Random(seed + 1)
    leg_a = _ou_leg(seed=seed)
    leg_b = [2 * value + 5 + rng.gauss(0, 0.05) for value in leg_a]
    return _series(leg_a), _series(leg_b)


def _independent_walks(n: int = 300, seed: int = 1) -> tuple[list[Candle], list[Candle]]:
    rng = random.Random(seed)
    a, b = [100.0], [100.0]
    for _ in range(n - 1):
        a.append(a[-1] + rng.gauss(0, 1))
        b.append(b[-1] + rng.gauss(0, 1))
    return _series(a), _series(b)


def test_cointegrated_pair_is_detected() -> None:
    leg_a, leg_b = _cointegrated_pair()

    report = cointegration.build(leg_a, leg_b)

    # b = 2a + 5, so regressing a on b gives a hedge near one half.
    assert report.hedge_ratio == pytest.approx(0.5, abs=0.05)
    assert report.stationary
    assert report.adf_stat < report.adf_critical_5
    assert report.half_life is not None
    assert 0 < report.half_life < 50


def test_independent_walks_are_not_cointegrated() -> None:
    leg_a, leg_b = _independent_walks()

    report = cointegration.build(leg_a, leg_b)

    assert not report.stationary
    assert report.adf_stat > report.adf_critical_5


def test_signal_follows_the_latest_spread() -> None:
    leg_a, leg_b = _cointegrated_pair()

    rich = cointegration.build(
        leg_a[:-1] + [replace(leg_a[-1], close=leg_a[-1].close + 50)], leg_b
    )
    cheap = cointegration.build(
        leg_a[:-1] + [replace(leg_a[-1], close=leg_a[-1].close - 50)], leg_b
    )

    assert rich.z_score > 0
    assert rich.signal == "short-spread"
    assert cheap.z_score < 0
    assert cheap.signal == "long-spread"


def test_neutral_inside_the_band() -> None:
    leg_a, leg_b = _cointegrated_pair()

    report = cointegration.build(leg_a, leg_b)

    assert -cointegration.Z_ENTRY < report.z_score < cointegration.Z_ENTRY
    assert report.signal == "neutral"


def test_alignment_skips_unaligned_timestamps() -> None:
    leg_a = _series([100.0 + index for index in range(40)], start_ms=0)
    leg_b = _series([50.0 + index for index in range(40)], start_ms=5 * 60_000)

    report = cointegration.build(leg_a, leg_b)

    assert report.bars == 35
    assert report.skipped == 10


def test_too_few_aligned_bars_is_rejected() -> None:
    with pytest.raises(ValidationError, match="aligned"):
        cointegration.build(_series([100.0] * 5), _series([100.0] * 5))


async def test_service_reads_both_symbols() -> None:
    leg_a, _leg_b = _cointegrated_pair()
    repo = FakeReadRepository(candles=leg_a)

    report = await QueryService(repo).cointegration_scan(
        TENANT_ID, "btcusdt", " ethusdt ", "1h", 0, 10**12
    )

    assert [call[1] for call in repo.calls] == ["BTCUSDT", "ETHUSDT"]
    assert report.bars == len(leg_a)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms must not be after to_ms"),
        ({"symbol_b": "btcusdt"}, "symbol_b must differ"),
        ({"symbol_b": "  "}, "symbol_b is required"),
    ],
)
async def test_service_rejects_invalid_requests(
    kwargs: dict[str, Any], message: str
) -> None:
    params: dict[str, Any] = {
        "symbol_b": "ETHUSDT",
        "interval": "1m",
        "from_ms": 0,
        "to_ms": 1_000,
    }
    params.update(kwargs)

    with pytest.raises(ValidationError, match=message):
        await QueryService(FakeReadRepository()).cointegration_scan(
            TENANT_ID,
            "BTCUSDT",
            params["symbol_b"],
            params["interval"],
            params["from_ms"],
            params["to_ms"],
        )


async def test_route_returns_the_scan() -> None:
    leg_a, _ = _cointegrated_pair()
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository(candles=leg_a))
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/cointegration",
            params={"symbol": "btcusdt", "symbol_b": "ethusdt", "interval": "1h"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["symbol_b"] == "ETHUSDT"
    assert "hedge_ratio" in body


@pytest.mark.parametrize(
    "params",
    [
        {"symbol_b": "BTCUSDT"},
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
            "/v1/cointegration",
            params={"symbol": "BTCUSDT", "symbol_b": "ETHUSDT", **params},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
