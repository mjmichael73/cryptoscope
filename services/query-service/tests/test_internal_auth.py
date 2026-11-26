"""The query service only answers callers that present the gateway's token."""

from __future__ import annotations

import grpc
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.grpc_auth import InternalAuthInterceptor
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository, make_candles

TOKEN = "shared-internal-token"


def _app() -> FastAPI:
    app = create_app(Settings(internal_auth_token=TOKEN))
    app.state.query_service = QueryService(
        FakeReadRepository(candles=make_candles([100.0]), symbols=["BTCUSDT"])
    )
    return app


async def _get(app: FastAPI, path: str, headers: dict[str, str] | None = None):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers=headers or {}
    ) as client:
        return await client.get(path, params={"symbol": "BTCUSDT"})


async def test_http_api_rejects_requests_without_the_internal_token() -> None:
    resp = await _get(_app(), "/v1/candles", {"X-Tenant-Id": TENANT_ID})
    assert resp.status_code == 401
    assert resp.json()["error"] == "invalid internal service token"


async def test_http_api_accepts_a_gateway_request() -> None:
    resp = await _get(
        _app(), "/v1/candles", {"X-Tenant-Id": TENANT_ID, "X-Internal-Auth": TOKEN}
    )
    assert resp.status_code == 200
    assert len(resp.json()) == 1


async def test_healthz_stays_public() -> None:
    resp = await _get(_app(), "/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


class FakeContext:
    def __init__(self) -> None:
        self.code: grpc.StatusCode | None = None

    async def abort(self, code, details):
        self.code = code
        raise RuntimeError(details)


def _details(**metadata) -> object:
    from types import SimpleNamespace

    return SimpleNamespace(invocation_metadata=tuple(metadata.items()))


async def test_grpc_interceptor_rejects_missing_token() -> None:
    intercepted = InternalAuthInterceptor(TOKEN)

    async def continuation(details):
        raise AssertionError("unauthenticated calls must not reach the servicer")

    handler = await intercepted.intercept_service(continuation, _details())
    context = FakeContext()
    with pytest.raises(RuntimeError):
        await handler.unary_unary(None, context)
    assert context.code is grpc.StatusCode.UNAUTHENTICATED


async def test_grpc_interceptor_rejects_wrong_token() -> None:
    intercepted = InternalAuthInterceptor(TOKEN)

    async def continuation(details):
        raise AssertionError("unauthenticated calls must not reach the servicer")

    handler = await intercepted.intercept_service(
        continuation, _details(**{"x-internal-auth": "forged"})
    )
    with pytest.raises(RuntimeError):
        await handler.unary_unary(None, FakeContext())


async def test_grpc_interceptor_passes_authenticated_calls() -> None:
    intercepted = InternalAuthInterceptor(TOKEN)
    sentinel = object()

    async def continuation(details):
        return sentinel

    result = await intercepted.intercept_service(
        continuation, _details(**{"x-internal-auth": TOKEN})
    )
    assert result is sentinel
