"""Tests for the lead-lag detector."""

from __future__ import annotations

import math
import random
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import lead_lag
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


def _returns(n: int = 120, seed: int = 9) -> list[float]:
    rng = random.Random(seed)
    return [rng.gauss(0, 0.01) for _ in range(n)]


def _closes_from(returns: list[float]) -> list[float]:
    closes = [100.0]
    for value in returns:
        closes.append(closes[-1] * math.exp(value))
    return closes


def _shift(returns: list[float], lag: int) -> list[float]:
    """Return a series that repeats ``returns`` ``lag`` bars later."""
    return [0.0] * lag + returns[: len(returns) - lag]


def test_leg_a_leading_is_recovered():
    returns = _returns()

    report = lead_lag.build(
        _series(_closes_from(returns)),
        _series(_closes_from(_shift(returns, 3))),
    )

    assert report.best_lag == 3
    assert report.direction == "symbol leads"
    assert report.best_corr == pytest.approx(1.0, abs=0.05)


def test_leg_b_leading_is_recovered():
    returns = _returns()

    report = lead_lag.build(
        _series(_closes_from(_shift(returns, 2))),
        _series(_closes_from(returns)),
    )

    assert report.best_lag == -2
    assert report.direction == "symbol_b leads"


def test_identical_series_peak_synchronously():
    closes = _closes_from(_returns())

    report = lead_lag.build(_series(closes), _series(closes))

    assert report.best_lag == 0
    assert report.direction == "synchronous"
    assert report.zero_lag_corr == pytest.approx(1.0)


def test_independent_noise_is_weak():
    rng = random.Random(4)
    left = _closes_from([rng.gauss(0, 0.01) for _ in range(150)])
    right = _closes_from([rng.gauss(0, 0.01) for _ in range(150)])

    report = lead_lag.build(_series(left), _series(right))

    assert abs(report.best_corr) < 0.5


def test_unaligned_timestamps_are_skipped():
    left = _series([100.0 + index for index in range(60)], start_ms=0)
    right = _series([100.0 + index for index in range(60)], start_ms=5 * 60_000)

    report = lead_lag.build(left, right)

    assert report.returns == 54
    assert report.skipped == 10


def test_short_overlap_is_rejected():
    with pytest.raises(ValidationError, match="aligned"):
        lead_lag.build(_series([100.0] * 10), _series([100.0] * 10))


def test_max_lag_is_validated():
    with pytest.raises(ValidationError, match="max_lag"):
        lead_lag.checked_max_lag(0)
    with pytest.raises(ValidationError, match="max_lag"):
        lead_lag.checked_max_lag(51)


def test_profile_covers_every_evaluable_lag():
    returns = _returns()

    report = lead_lag.build(
        _series(_closes_from(returns)),
        _series(_closes_from(returns)),
        max_lag=5,
    )

    assert [row.lag for row in report.profile] == list(range(-5, 6))
    assert all(row.pairs > 0 for row in report.profile)


async def test_service_reads_both_symbols() -> None:
    returns = _returns()
    repo = FakeReadRepository(candles=_series(_closes_from(returns)))

    report = await QueryService(repo).lead_lag(
        TENANT_ID, "btcusdt", " ethusdt ", "1h", 0, 10**12, 5
    )

    assert [call[1] for call in repo.calls] == ["BTCUSDT", "ETHUSDT"]
    assert report.best_lag == 0


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms must not be after to_ms"),
        ({"symbol_b": "btcusdt"}, "symbol_b must differ"),
        ({"symbol_b": "  "}, "symbol_b is required"),
        ({"max_lag": 0}, "max_lag"),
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
        "max_lag": 5,
    }
    params.update(kwargs)

    with pytest.raises(ValidationError, match=message):
        await QueryService(FakeReadRepository()).lead_lag(
            TENANT_ID,
            "BTCUSDT",
            params["symbol_b"],
            params["interval"],
            params["from_ms"],
            params["to_ms"],
            params["max_lag"],
        )


async def test_route_returns_the_profile() -> None:
    returns = _returns()
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=_series(_closes_from(returns)))
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/lead-lag",
            params={
                "symbol": "btcusdt",
                "symbol_b": "ethusdt",
                "interval": "1h",
                "max_lag": 5,
            },
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["symbol_b"] == "ETHUSDT"
    assert len(body["profile"]) == 11


@pytest.mark.parametrize(
    "params",
    [
        {"symbol_b": "BTCUSDT"},
        {"interval": "7m"},
        {"from_ms": 10, "to_ms": 5},
        {"max_lag": 0},
    ],
)
async def test_route_rejects_invalid_parameters(params: dict[str, Any]) -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/lead-lag",
            params={"symbol": "BTCUSDT", "symbol_b": "ETHUSDT", **params},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
