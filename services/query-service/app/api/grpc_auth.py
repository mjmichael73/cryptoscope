"""gRPC authentication for the query service.

The gateway is the only gRPC client, and it presents the shared internal token
as call metadata. The interceptor rejects any call that does not carry it, so
reaching the gRPC port directly does not grant read access.
"""

from __future__ import annotations

import grpc
from cryptoscope_shared.internal_auth import INTERNAL_AUTH_HEADER, token_matches


class InternalAuthInterceptor(grpc.aio.ServerInterceptor):
    """Reject unary and streaming calls without the shared internal token."""

    def __init__(self, token: str) -> None:
        self._token = token

    async def intercept_service(self, continuation, handler_call_details):
        metadata = dict(handler_call_details.invocation_metadata or ())
        presented = metadata.get(INTERNAL_AUTH_HEADER.lower(), "")
        if token_matches(self._token, presented):
            return await continuation(handler_call_details)
        return _unauthenticated_handler()


def _unauthenticated_handler() -> grpc.RpcMethodHandler:
    async def abort(request, context):
        await context.abort(
            grpc.StatusCode.UNAUTHENTICATED, "invalid internal service token"
        )

    return grpc.unary_unary_rpc_method_handler(abort)
