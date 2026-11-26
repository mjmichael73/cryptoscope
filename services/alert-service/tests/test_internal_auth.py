"""The alert API only answers callers that present the gateway's token."""

from __future__ import annotations

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.main import create_app
from app.settings import Settings
from tests.conftest import FakeSession

TOKEN = "shared-internal-token"
TENANT = "11111111-1111-1111-1111-111111111111"


def _app() -> FastAPI:
    app = create_app(Settings(internal_auth_token=TOKEN))
    app.state.session_factory = FakeSession
    return app


async def _get(app: FastAPI, path: str, headers: dict[str, str] | None = None):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers=headers or {}
    ) as client:
        return await client.get(path)


async def test_api_rejects_requests_without_the_internal_token() -> None:
    resp = await _get(_app(), "/v1/alert-rules", {"X-Tenant-Id": TENANT})
    assert resp.status_code == 401
    assert resp.json()["error"] == "invalid internal service token"


async def test_api_rejects_a_forged_internal_token() -> None:
    resp = await _get(
        _app(),
        "/v1/alert-rules",
        {"X-Tenant-Id": TENANT, "X-Internal-Auth": "forged"},
    )
    assert resp.status_code == 401


async def test_api_accepts_a_gateway_request() -> None:
    resp = await _get(
        _app(), "/v1/alert-rules", {"X-Internal-Auth": TOKEN}
    )
    # The middleware let the request through; the route then rejects the
    # request for lacking a tenant identity.
    assert resp.status_code == 401
    assert resp.json()["detail"] == "missing or invalid tenant identity"


async def test_healthz_stays_public() -> None:
    resp = await _get(_app(), "/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
