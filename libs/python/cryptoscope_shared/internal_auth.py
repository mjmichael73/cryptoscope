"""Service-to-service authentication for the internal service surfaces.

The gateway is the only client edge: it authenticates the caller, resolves the
tenant, and forwards the tenant identity as headers. Downstream services trust
those headers, so a caller that reaches a service port directly could forge
them. To prevent that, the gateway also sends a shared internal token with every
proxied request and each service rejects requests that do not carry it.

The token is optional here so single-machine development keeps working; the
settings layer refuses to start a production service without one. Health
endpoints stay unauthenticated so orchestrator probes do not need the secret.

The middleware is a plain ASGI callable so it has no dependency beyond the
standard library and can be tested without Starlette.
"""

from __future__ import annotations

import hmac
import json
from typing import Any

# Header name as sent on the wire. ASGI exposes header names lower-cased.
INTERNAL_AUTH_HEADER = "X-Internal-Auth"
_HEADER_NAME = INTERNAL_AUTH_HEADER.lower().encode("ascii")

# Probes and load balancers call these without service credentials.
_PUBLIC_PATH_PREFIXES = ("/healthz",)


def token_matches(configured: str, presented: str) -> bool:
    """Compare two tokens in constant time.

    An empty configured token disables the check; callers that require it
    (production settings validation) reject the empty value before startup.
    """
    if not configured:
        return True
    return hmac.compare_digest(configured.encode("utf-8"), presented.encode("utf-8"))


def is_public_path(path: str) -> bool:
    """Return True for endpoints that are served without the internal token."""
    return path == "/healthz" or path.startswith("/healthz/")


class InternalAuthMiddleware:
    """Reject requests that do not carry the shared service token."""

    def __init__(self, app: Any, token: str) -> None:
        self.app = app
        self.token = token

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or not self.token:
            await self.app(scope, receive, send)
            return
        if is_public_path(scope.get("path", "")):
            await self.app(scope, receive, send)
            return

        presented = _presented_token(scope)
        if not token_matches(self.token, presented):
            body = json.dumps({"error": "invalid internal service token"}).encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode("ascii")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return

        await self.app(scope, receive, send)


def _presented_token(scope: dict[str, Any]) -> str:
    for name, value in scope.get("headers") or ():
        if name.lower() == _HEADER_NAME:
            return value.decode("latin-1")
    return ""
