"""Funding carry simulator: projection math and the route."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Self

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.routes import router
from app.domain.funding_carry import project
from app.domain.derivatives import annualized_funding_pct

TENANT = "11111111-1111-1111-1111-111111111111"


def _sample(rate: float) -> SimpleNamespace:
    return SimpleNamespace(symbol="BTCUSDT", funding_rate=rate)


def test_short_perp_projects_carry_and_break_even() -> None:
    samples = [_sample(0.0001), _sample(0.0002), _sample(0.0003)]
    report = project("btcusdt", samples, hours=24, notional=10_000.0, position="short_perp")
    mean = 0.0002
    assert report.symbol == "BTCUSDT"
    assert report.periods == 3.0
    assert report.mean_rate == pytest.approx(mean)
    assert report.latest_rate == pytest.approx(0.0003)
    assert report.projected_carry == pytest.approx(10_000 * mean * 3)
    assert report.annualized_funding_pct == pytest.approx(annualized_funding_pct(mean))
    assert report.break_even_move_pct == pytest.approx(mean * 3 * 100)
    assert report.consistency_pct == pytest.approx(100.0)
    assert report.samples_used == 3


def test_long_perp_flips_sign_and_consistency() -> None:
    samples = [_sample(0.0001), _sample(-0.0002)]
    report = project("BTCUSDT", samples, hours=8, notional=1_000.0, position="long_perp")
    assert report.latest_rate == pytest.approx(0.0002)
    assert report.mean_rate == pytest.approx(0.00005)
    assert report.projected_carry == pytest.approx(0.05)
    assert report.consistency_pct == pytest.approx(50.0)


def test_validation() -> None:
    with pytest.raises(ValueError):
        project("BTCUSDT", [], hours=24)
    with pytest.raises(ValueError):
        project("BTCUSDT", [_sample(0.0001)], hours=721)
    with pytest.raises(ValueError):
        project("BTCUSDT", [_sample(0.0001)], notional=0)
    with pytest.raises(ValueError):
        project("BTCUSDT", [_sample(0.0001)], position="spot")


class StubSession:
    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        pass


def _app(monkeypatch: pytest.MonkeyPatch, rows: list[Any]) -> FastAPI:
    application = FastAPI()
    application.include_router(router)
    application.state.session_factory = lambda: StubSession()

    async def fake_list_samples(session: Any, symbol: str, limit: int, since_ms: int | None = None) -> list[Any]:
        assert since_ms is None
        return rows

    monkeypatch.setattr("app.infra.derivatives_store.list_samples", fake_list_samples)
    return application


async def test_route_returns_projected_carry(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _app(monkeypatch, [_sample(0.0001), _sample(0.0003)])
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get(
            "/v1/funding-carry",
            params={"symbol": "btcusdt", "hours": 24, "notional": 10_000},
            headers={"X-Tenant-Id": TENANT},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["samples_used"] == 2
    assert body["projected_carry"] == pytest.approx(10_000 * 0.0002 * 3)


async def test_route_requires_tenant_and_validates_position(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _app(monkeypatch, [_sample(0.0001)])
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        missing = await client.get("/v1/funding-carry", params={"symbol": "BTCUSDT"})
        assert missing.status_code == 401
        bad = await client.get(
            "/v1/funding-carry",
            params={"symbol": "BTCUSDT", "position": "spot"},
            headers={"X-Tenant-Id": TENANT},
        )
        assert bad.status_code == 422
