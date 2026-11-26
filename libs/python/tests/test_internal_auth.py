"""Tests for the shared service-to-service token check."""

from __future__ import annotations

from typing import Any

import pytest

from cryptoscope_shared.internal_auth import (
    INTERNAL_AUTH_HEADER,
    InternalAuthMiddleware,
    is_public_path,
    token_matches,
)

TOKEN = "shared-internal-token"


async def _ok_app(scope: Any, receive: Any, send: Any) -> None:
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


async def _call(
    middleware: InternalAuthMiddleware, *, path: str = "/v1/candles", headers: list | None = None
) -> tuple[int, bytes]:
    messages: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        messages.append(message)

    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "headers": headers or [],
    }
    await middleware(scope, receive, send)
    start = next(m for m in messages if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return start["status"], body


def test_token_matches_requires_an_exact_match() -> None:
    assert token_matches(TOKEN, TOKEN)
    assert not token_matches(TOKEN, "wrong")
    assert not token_matches(TOKEN, "")
    # An unconfigured token disables the check for local development.
    assert token_matches("", "")


def test_health_endpoints_are_public() -> None:
    assert is_public_path("/healthz")
    assert is_public_path("/healthz/alert-service")
    assert not is_public_path("/v1/alert-rules")


@pytest.mark.asyncio
async def test_middleware_allows_the_shared_token() -> None:
    middleware = InternalAuthMiddleware(_ok_app, TOKEN)
    status, body = await _call(
        middleware,
        headers=[(INTERNAL_AUTH_HEADER.lower().encode(), TOKEN.encode())],
    )
    assert status == 200
    assert body == b"ok"


@pytest.mark.asyncio
async def test_middleware_rejects_a_missing_token() -> None:
    middleware = InternalAuthMiddleware(_ok_app, TOKEN)
    status, body = await _call(middleware)
    assert status == 401
    assert b"invalid internal service token" in body


@pytest.mark.asyncio
async def test_middleware_rejects_a_wrong_token() -> None:
    middleware = InternalAuthMiddleware(_ok_app, TOKEN)
    status, _ = await _call(
        middleware,
        headers=[(INTERNAL_AUTH_HEADER.lower().encode(), b"forged-token")],
    )
    assert status == 401


@pytest.mark.asyncio
async def test_middleware_leaves_health_checks_open() -> None:
    middleware = InternalAuthMiddleware(_ok_app, TOKEN)
    status, body = await _call(middleware, path="/healthz")
    assert status == 200
    assert body == b"ok"


@pytest.mark.asyncio
async def test_middleware_is_inert_without_a_configured_token() -> None:
    middleware = InternalAuthMiddleware(_ok_app, "")
    status, _ = await _call(middleware)
    assert status == 200
