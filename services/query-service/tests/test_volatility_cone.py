"""Tests for the volatility cone."""

from __future__ import annotations

import math
import random
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import volatility_cone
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


def _from_returns(returns: list[float]) -> list[Candle]:
    closes = [100.0]
    for value in returns:
        closes.append(closes[-1] * math.exp(value))
    return _series(closes)


def _walk(length: int = 400, seed: int = 7) -> list[Candle]:
    rng = random.Random(seed)
    return _from_returns([rng.gauss(0, 0.01) for _ in range(length - 1)])


def test_constant_returns_report_zero_volatility() -> None:
    report = volatility_cone.build(_series([100.0] * 60), "1h")

    assert len(report.rows) == len(volatility_cone.DEFAULT_HORIZONS)
    for row in report.rows:
        assert row.current_vol_pct == 0
        assert row.min_vol_pct == 0
        assert row.max_vol_pct == 0
        assert row.expected_move_pct == 0


def test_expected_move_widens_with_the_horizon() -> None:
    report = volatility_cone.build(_walk(), "1h", (5, 10, 20, 40))

    moves = [row.expected_move_pct for row in report.rows]
    assert all(move is not None for move in moves)
    assert moves == sorted(moves)
    assert moves[-1] > moves[0]


def test_percentile_reads_100_at_the_historical_maximum() -> None:
    returns = [0.0] * 99 + [0.1]
    report = volatility_cone.build(_from_returns(returns), "1h", (10,))

    row = report.rows[0]
    assert row.percentile == 100
    assert row.label == "extreme"
    assert row.current_vol_pct == row.max_vol_pct


def test_percentile_reads_0_at_the_historical_minimum() -> None:
    returns = [0.1] + [0.0] * 99
    report = volatility_cone.build(_from_returns(returns), "1h", (10,))

    row = report.rows[0]
    assert row.percentile == 0
    assert row.label == "calm"
    assert row.current_vol_pct == row.min_vol_pct


def test_short_history_reports_insufficient() -> None:
    report = volatility_cone.build(_walk(length=20), "1h", (40,))

    row = report.rows[0]
    assert row.samples == 0
    assert row.current_vol_pct is None
    assert row.percentile is None
    assert row.expected_move_pct is None
    assert row.label == "insufficient"


def test_rows_keep_the_requested_order() -> None:
    report = volatility_cone.build(_walk(), "1h", (20, 5))

    assert [row.horizon for row in report.rows] == [20, 5]
    assert report.horizons == (20, 5)


def test_horizons_are_validated() -> None:
    with pytest.raises(ValidationError, match="at least one"):
        volatility_cone.checked_horizons([])
    with pytest.raises(ValidationError, match="between"):
        volatility_cone.checked_horizons([1])
    with pytest.raises(ValidationError, match="between"):
        volatility_cone.checked_horizons([300])
    with pytest.raises(ValidationError, match="at most"):
        volatility_cone.checked_horizons([5, 10, 20, 40, 60, 80, 100])


def test_duplicate_horizons_collapse() -> None:
    assert volatility_cone.checked_horizons([5, 5, 10]) == (5, 10)


async def test_service_reads_the_normalized_symbol() -> None:
    repo = FakeReadRepository(candles=_walk())

    report = await QueryService(repo).volatility_cone(
        TENANT_ID, " btcusdt ", "1h", 0, 10**12, [5, 20]
    )

    assert repo.calls[0][1] == "BTCUSDT"
    assert [row.horizon for row in report.rows] == [5, 20]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms must not be after to_ms"),
        ({"horizons": [1]}, "between"),
    ],
)
async def test_service_rejects_invalid_requests(
    kwargs: dict[str, Any], message: str
) -> None:
    params: dict[str, Any] = {
        "interval": "1m",
        "from_ms": 0,
        "to_ms": 1_000,
        "horizons": [5, 20],
    }
    params.update(kwargs)

    with pytest.raises(ValidationError, match=message):
        await QueryService(FakeReadRepository()).volatility_cone(
            TENANT_ID,
            "BTCUSDT",
            params["interval"],
            params["from_ms"],
            params["to_ms"],
            params["horizons"],
        )


async def test_route_returns_the_cone() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository(candles=_walk()))
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/volatility-cone",
            params={"symbol": "btcusdt", "interval": "1h", "horizons": "5,20"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert [row["horizon"] for row in body["rows"]] == [5, 20]
    assert body["rows"][0]["percentile"] is not None


@pytest.mark.parametrize(
    "params",
    [
        {"horizons": "1"},
        {"horizons": "5,nope"},
        {"horizons": ""},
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
            "/v1/volatility-cone",
            params={"symbol": "BTCUSDT", **params},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
