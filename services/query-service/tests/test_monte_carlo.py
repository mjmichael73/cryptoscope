"""Tests for the Monte Carlo projection cone."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import monte_carlo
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


def _history() -> list[Candle]:
    return _series([100 + ((index * 7) % 11) - 5 for index in range(40)])


def test_same_seed_reproduces_the_cone() -> None:
    first = monte_carlo.build(_history(), horizon=20, paths=200, seed=3)
    second = monte_carlo.build(_history(), horizon=20, paths=200, seed=3)

    assert first.steps == second.steps
    assert first.terminal == second.terminal


def test_different_seed_draws_different_paths() -> None:
    first = monte_carlo.build(_history(), horizon=20, paths=200, seed=3)
    second = monte_carlo.build(_history(), horizon=20, paths=200, seed=4)

    assert first.steps != second.steps


def test_bands_are_ordered_at_every_step() -> None:
    report = monte_carlo.build(_history(), horizon=30, paths=300)

    for step in report.steps:
        assert step.p5 <= step.p25 <= step.p50 <= step.p75 <= step.p95


def test_the_cone_widens_with_the_horizon() -> None:
    report = monte_carlo.build(_history(), horizon=30, paths=300)

    first_width = report.steps[0].p95 - report.steps[0].p5
    last_width = report.steps[-1].p95 - report.steps[-1].p5
    assert last_width > first_width


def test_terminal_matches_the_last_step() -> None:
    report = monte_carlo.build(_history(), horizon=10, paths=200)

    assert report.terminal is not None
    last = report.steps[-1]
    assert report.terminal.p5 == last.p5
    assert report.terminal.p50 == last.p50
    assert report.terminal.p95 == last.p95


def test_probabilities_are_consistent() -> None:
    report = monte_carlo.build(_history(), horizon=20, paths=500)

    assert report.terminal is not None
    assert 0 <= report.terminal.prob_gain_5_pct <= report.terminal.prob_gain_pct <= 100
    assert 0 <= report.terminal.prob_loss_5_pct <= 100
    assert (
        report.terminal.prob_gain_5_pct + report.terminal.prob_loss_5_pct <= 100
    )
    assert report.terminal.median_max_drawdown_pct >= 0


def test_flat_history_stays_flat() -> None:
    report = monte_carlo.build(_series([100.0] * 30), horizon=5, paths=100)

    assert report.terminal is not None
    for step in report.steps:
        assert step.p5 == pytest.approx(100.0)
        assert step.p95 == pytest.approx(100.0)
    assert report.terminal.prob_gain_pct == 0
    assert report.terminal.prob_loss_5_pct == 0
    assert report.terminal.median_max_drawdown_pct == 0


def test_short_history_is_empty_rather_than_guessed() -> None:
    report = monte_carlo.build(_series([100, 101, 102, 103]), horizon=5)

    assert report.steps == ()
    assert report.terminal is None
    assert report.returns_sampled == 3


def test_zero_closes_are_skipped() -> None:
    report = monte_carlo.build(_series([100.0, 0.0, *[100 + i for i in range(12)]]))

    assert report.returns_sampled == 11


def test_parameters_are_validated() -> None:
    with pytest.raises(ValidationError, match="paths"):
        monte_carlo.checked_paths(10)
    with pytest.raises(ValidationError, match="paths"):
        monte_carlo.checked_paths(5000)
    with pytest.raises(ValidationError, match="horizon"):
        monte_carlo.checked_horizon(0)
    with pytest.raises(ValidationError, match="horizon"):
        monte_carlo.checked_horizon(500)


async def test_service_reads_the_normalized_symbol() -> None:
    repo = FakeReadRepository(candles=_history())

    report = await QueryService(repo).monte_carlo(
        TENANT_ID, " btcusdt ", "1h", 0, 10**12, 10, 100, 1
    )

    assert repo.calls[0][1] == "BTCUSDT"
    assert len(report.steps) == 10


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms must not be after to_ms"),
        ({"paths": 10}, "paths"),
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
        "horizon": monte_carlo.DEFAULT_HORIZON,
        "paths": monte_carlo.DEFAULT_PATHS,
    }
    params.update(kwargs)

    with pytest.raises(ValidationError, match=message):
        await QueryService(FakeReadRepository()).monte_carlo(
            TENANT_ID,
            "BTCUSDT",
            params["interval"],
            params["from_ms"],
            params["to_ms"],
            params["horizon"],
            params["paths"],
            1,
        )


async def test_route_returns_the_cone() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository(candles=_history()))
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/monte-carlo",
            params={"symbol": "btcusdt", "interval": "1h", "horizon": 5, "paths": 100},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["horizon"] == 5
    assert body["paths"] == 100
    assert len(body["steps"]) == 5
    assert body["terminal"]["p50"] == body["steps"][-1]["p50"]


@pytest.mark.parametrize(
    "params", [{"paths": 10}, {"horizon": 0}, {"from_ms": 5, "to_ms": 1}]
)
async def test_route_rejects_invalid_parameters(params: dict[str, Any]) -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/monte-carlo",
            params={"symbol": "BTCUSDT", **params},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
