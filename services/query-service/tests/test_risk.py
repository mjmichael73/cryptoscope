"""Tests for the risk and drawdown report."""

from __future__ import annotations

import math
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import risk
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _series(closes: list[float]) -> list[Candle]:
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


def _app(repo: FakeReadRepository) -> Any:
    app = create_app(Settings())
    app.state.query_service = QueryService(repo)
    return app


async def _get(params: dict[str, Any], repo: FakeReadRepository) -> Any:
    async with AsyncClient(
        transport=ASGITransport(app=_app(repo)), base_url="http://test"
    ) as client:
        return await client.get(
            "/v1/risk", params=params, headers={"X-Tenant-Id": TENANT_ID}
        )


def test_flat_series_has_no_dispersion_or_drawdown() -> None:
    report = risk.build(_series([100, 100, 100]), "1h")

    assert report.total_return_pct == 0
    assert report.annualized_volatility_pct == 0
    assert report.sharpe is None
    assert report.sortino is None
    assert report.max_drawdown_pct == 0
    assert report.current_drawdown_pct == 0
    assert report.var_95_pct == 0
    assert report.drawdowns == ()


def test_monotonic_decline_is_a_full_open_drawdown() -> None:
    report = risk.build(_series([100, 90, 80]), "1h")

    assert report.max_drawdown_pct == pytest.approx(20.0)
    assert report.current_drawdown_pct == pytest.approx(20.0)
    assert len(report.drawdowns) == 1
    episode = report.drawdowns[0]
    assert episode.peak_ms == 0
    assert episode.trough_ms == 120_000
    assert episode.recovery_ms is None


def test_recovery_closes_the_episode() -> None:
    report = risk.build(_series([100, 80, 120]), "1h")

    assert report.max_drawdown_pct == pytest.approx(20.0)
    assert report.current_drawdown_pct == 0
    assert report.drawdowns[0].recovery_ms == 120_000


def test_only_the_largest_drawdowns_are_kept() -> None:
    report = risk.build(
        _series([100, 90, 100, 80, 100, 95, 100, 99, 100]), "1h"
    )

    assert [round(episode.drawdown_pct, 2) for episode in report.drawdowns] == [
        20.0,
        10.0,
        5.0,
    ]


def test_annualization_depends_on_the_interval() -> None:
    closes = [100, 101, 99, 102, 98, 103]

    minute = risk.build(_series(closes), "1m")
    daily = risk.build(_series(closes), "1d")

    ratio = math.sqrt(risk.BARS_PER_YEAR["1m"] / risk.BARS_PER_YEAR["1d"])
    assert minute.annualized_volatility_pct == pytest.approx(
        daily.annualized_volatility_pct * ratio
    )
    assert minute.sharpe == pytest.approx(daily.sharpe * ratio)


def test_tail_loss_and_win_rate_from_known_returns() -> None:
    # Returns: -10%, -5%, 0%, +5%, +10%.
    closes = [100, 90, 85.5, 85.5, 89.775, 98.7525]
    report = risk.build(_series(closes), "1h")

    # The 5th percentile interpolates to -9%, and only -10% is in the tail.
    assert report.var_95_pct == pytest.approx(9.0, rel=1e-6)
    assert report.expected_shortfall_95_pct == pytest.approx(10.0, rel=1e-6)
    assert report.win_rate_pct == pytest.approx(40.0)
    assert report.best_bar_pct == pytest.approx(10.0, rel=1e-6)
    assert report.worst_bar_pct == pytest.approx(-10.0, rel=1e-6)


def test_single_candle_reports_no_returns() -> None:
    report = risk.build(_series([100]), "1h")

    assert report.bars == 1
    assert report.total_return_pct == 0
    assert report.annualized_volatility_pct is None
    assert report.sharpe is None
    assert report.var_95_pct is None
    assert report.drawdowns == ()


def test_empty_window_is_all_none() -> None:
    report = risk.build([], "1h")

    assert report.bars == 0
    assert report.first_close is None
    assert report.total_return_pct is None
    assert report.max_drawdown_pct == 0


def test_unsupported_interval_is_rejected() -> None:
    with pytest.raises(ValidationError, match="unsupported interval"):
        risk.build([], "7m")


async def test_service_reads_the_normalized_symbol() -> None:
    repo = FakeReadRepository(candles=_series([100, 101]))

    await QueryService(repo).get_risk(TENANT_ID, " btcusdt ", "1h", 0, 120_000)

    assert repo.calls[0][1] == "BTCUSDT"


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms must not be after to_ms"),
        ({"from_ms": -1}, "must not be negative"),
    ],
)
async def test_service_rejects_invalid_requests(
    kwargs: dict[str, Any], message: str
) -> None:
    params: dict[str, Any] = {"interval": "1m", "from_ms": 0, "to_ms": 1_000}
    params.update(kwargs)

    with pytest.raises(ValidationError, match=message):
        await QueryService(FakeReadRepository()).get_risk(
            TENANT_ID,
            "BTCUSDT",
            params["interval"],
            params["from_ms"],
            params["to_ms"],
        )


async def test_route_returns_the_report() -> None:
    repo = FakeReadRepository(candles=_series([100, 80, 120]))

    response = await _get({"symbol": "btcusdt", "interval": "1h"}, repo)

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["bars"] == 3
    assert body["total_return_pct"] == pytest.approx(20.0)
    assert body["max_drawdown_pct"] == pytest.approx(20.0)
    assert body["drawdowns"][0]["recovery_ms"] == 120_000


@pytest.mark.parametrize(
    "params",
    [
        {"symbol": "BTCUSDT", "from_ms": 10, "to_ms": 5},
        {"symbol": "BTCUSDT", "from_ms": -1},
        {"symbol": "BTCUSDT", "interval": "7m"},
    ],
)
async def test_route_maps_bad_parameters_to_422(params: dict[str, Any]) -> None:
    response = await _get(params, FakeReadRepository(candles=[]))

    assert response.status_code == 422
