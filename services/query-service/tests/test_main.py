"""App factory and lifespan wiring."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app import main as main_module
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings


class FakePool:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class FakeGrpcServer:
    def __init__(self):
        self.stops: list[int] = []

    async def stop(self, grace):
        self.stops.append(grace)


async def test_healthz_is_open_even_with_a_token():
    app = create_app(Settings(internal_auth_token="token"))

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.get("/healthz")

    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_lifespan_wires_the_service_and_shuts_down(monkeypatch):
    pool = FakePool()
    server = FakeGrpcServer()
    monkeypatch.setattr(main_module, "ClickHousePool", lambda config: pool)
    monkeypatch.setattr(main_module, "setup_tracing", lambda *args, **kwargs: None)

    async def fake_serve_grpc(service, port, token=""):
        assert isinstance(service, QueryService)
        return server

    monkeypatch.setattr(main_module, "serve_grpc", fake_serve_grpc)
    app = create_app(Settings())

    async with app.router.lifespan_context(app):
        assert isinstance(app.state.query_service, QueryService)

    assert server.stops == [5]
    assert pool.closed


async def test_lifespan_closes_the_pool_when_grpc_fails_to_start(monkeypatch):
    pool = FakePool()
    monkeypatch.setattr(main_module, "ClickHousePool", lambda config: pool)
    monkeypatch.setattr(main_module, "setup_tracing", lambda *args, **kwargs: None)

    async def failing_serve_grpc(*args, **kwargs):
        raise RuntimeError("grpc unavailable")

    monkeypatch.setattr(main_module, "serve_grpc", failing_serve_grpc)
    app = create_app(Settings())

    with pytest.raises(RuntimeError):
        async with app.router.lifespan_context(app):
            pass

    assert pool.closed
