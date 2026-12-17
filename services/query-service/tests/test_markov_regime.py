"""Tests for the Markov regime transition matrix."""

from __future__ import annotations

import math

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import markov_regime
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _from_returns(returns_bps: list[float]) -> list[Candle]:
    """Candles whose bar returns are exactly the requested basis points."""
    close = 100.0
    candles = [
        Candle(0, close, close, close, close, 1.0),
    ]
    for index, value in enumerate(returns_bps, start=1):
        close *= math.exp(value / 10_000)
        candles.append(
            Candle(index * 60_000, close, close, close, close, 1.0)
        )
    return candles


def _runs() -> list[float]:
    return [100.0] * 30 + [-100.0] * 30


def test_long_runs_concentrate_the_diagonal() -> None:
    report = markov_regime.build(_from_returns(_runs()))

    by_state = {row.state: row for row in report.states}
    assert by_state["up"].persistence == pytest.approx(29 / 30)
    assert by_state["up"].expected_duration == pytest.approx(30)
    # The window ends in the down regime, so it was never seen leaving it.
    assert by_state["down"].persistence == pytest.approx(1.0)
    assert by_state["down"].expected_duration is None
    assert report.switching_rate == pytest.approx(1 / 59)
    assert report.current_state == "down"
    assert report.next_state == "down"


def test_choppy_series_switches_every_bar() -> None:
    returns = [100.0 if index % 2 == 0 else -100.0 for index in range(60)]

    report = markov_regime.build(_from_returns(returns))

    by_state = {row.state: row for row in report.states}
    assert by_state["up"].persistence == pytest.approx(0.0)
    assert by_state["down"].persistence == pytest.approx(0.0)
    assert report.switching_rate == pytest.approx(1.0)


def test_unobserved_state_gets_no_weight() -> None:
    report = markov_regime.build(_from_returns(_runs()))

    flat = next(row for row in report.states if row.state == "flat")
    assert flat.observations == 0
    assert flat.stationary == 0.0
    assert flat.expected_duration is None


def test_stationary_distribution_sums_to_one() -> None:
    report = markov_regime.build(_from_returns(_runs()))

    assert sum(row.stationary for row in report.states) == pytest.approx(1.0)


def test_flat_window_stays_flat() -> None:
    report = markov_regime.build(_from_returns([0.0] * 40))

    flat = next(row for row in report.states if row.state == "flat")
    assert flat.observations == 40
    assert flat.persistence == pytest.approx(1.0)
    assert flat.stationary == pytest.approx(1.0)
    assert report.threshold_bps == 0.0


def test_counts_matrix_holds_every_transition() -> None:
    report = markov_regime.build(_from_returns(_runs()))

    assert sum(sum(row) for row in report.counts) == report.returns - 1


def test_short_window_is_rejected() -> None:
    with pytest.raises(ValidationError, match="at least 30"):
        markov_regime.build(_from_returns([100.0] * 10))


async def test_service_reads_candles_for_the_tenant() -> None:
    repo = FakeReadRepository(candles=_from_returns(_runs()))

    report = await QueryService(repo).markov_regime(
        TENANT_ID, " btcusdt ", "1h", 0, 2**63 - 1
    )

    assert repo.calls == [(TENANT_ID, "BTCUSDT", "1h", 0, 2**63 - 1)]
    assert report.current_state == "down"


async def test_service_rejects_an_inverted_window() -> None:
    with pytest.raises(ValidationError, match="from_ms"):
        await QueryService(FakeReadRepository()).markov_regime(
            TENANT_ID, "BTCUSDT", "1m", 10, 5
        )


async def test_route_returns_the_chain() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=_from_returns(_runs()))
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/markov-regime",
            params={"symbol": "btcusdt", "interval": "1h"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["current_state"] == "down"
    assert [row["state"] for row in body["states"]] == ["down", "flat", "up"]
    assert len(body["counts"]) == 3


async def test_route_rejects_a_short_window() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=_from_returns([100.0] * 10))
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/markov-regime",
            params={"symbol": "BTCUSDT"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
