from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.routes import router

TENANT = "11111111-1111-1111-1111-111111111111"
HEADERS = {"X-Tenant-Id": TENANT, "X-Internal-Auth": "test-token"}


class FakePaperTrader:
    def __init__(self, view):
        self._view = view

    async def get_portfolio(self, tenant_id: str, portfolio_id: str):
        if self._view and tenant_id == self._view.tenant_id and portfolio_id == self._view.id:
            return self._view
        return None


def _view():
    return SimpleNamespace(
        id="p1",
        tenant_id=TENANT,
        strategy_id="s1",
        symbol="BTCUSDT",
        interval="1h",
        initial_equity=10000.0,
        cash=9000.0,
        position_size=1.0,
        status="active",
        mark_price=100.0,
        equity=10100.0,
        unrealized_pnl=100.0,
        realized_pnl=0.0,
        stop_loss_pct=None,
        take_profit_pct=None,
        trailing_stop_pct=None,
        fee_bps=5.0,
        slippage_bps=1.0,
        open_position=SimpleNamespace(
            id="pos1", size=1.0, entry_price=99.0, entry_time_ms=1000,
            exit_price=None, exit_time_ms=None, pnl=None, status="open",
        ),
        fills=[
            SimpleNamespace(side="buy", price=99.0, size=1.0, notional=99.0,
                            reason="entry", fill_time_ms=1000, fee=0.05, raw_price=98.9),
        ],
    )


@pytest.fixture
async def client():
    app = FastAPI()
    app.include_router(router)
    app.state.paper_trader = FakePaperTrader(_view())
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


async def test_export_paper_portfolio_json(client: AsyncClient) -> None:
    resp = await client.get("/v1/paper-portfolios/p1/export?format=json", headers=HEADERS)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
    body = resp.json()
    assert body["summary"]["id"] == "p1"
    assert body["summary"]["symbol"] == "BTCUSDT"
    assert body["positions"][0]["id"] == "pos1"
    assert body["fills"][0]["side"] == "buy"


async def test_export_paper_portfolio_csv(client: AsyncClient) -> None:
    resp = await client.get("/v1/paper-portfolios/p1/export?format=csv", headers=HEADERS)
    assert resp.status_code == 200
    assert "text/csv" in resp.headers["content-type"]
    text = resp.text
    assert "portfolio_id" not in text or "p1" in text
    assert "BTCUSDT" in text
    assert "pos1" in text
    assert "buy" in text


async def test_export_paper_portfolio_not_found(client: AsyncClient) -> None:
    resp = await client.get("/v1/paper-portfolios/nope/export?format=json", headers=HEADERS)
    assert resp.status_code == 404
