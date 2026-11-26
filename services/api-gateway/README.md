# API gateway

Go HTTP edge for client REST and SSE. It validates Keycloak JWTs outside dev mode, resolves/forwards tenant identity, rate-limits `/v1/*`, translates query requests to gRPC, and proxies command/alert HTTP routes.

SSE clients exchange their bearer token for a short-lived stream token at `POST /v1/candles/stream-token` and pass it to `GET /v1/candles/stream?token=...`. A token is bound to one tenant, symbol, and interval and is signed with `STREAM_TOKEN_SECRET` (shared by all replicas; required in production) for `STREAM_TOKEN_TTL_SECONDS` (default 60). The hub polls each active series once per tick and delivers candles only to its subscribers.

Local HTTP defaults to port 8080. Configuration is in `internal/config/config.go`; route wiring is in `internal/gateway/gateway.go`. The gateway's `/healthz` is a process check, not a full dependency readiness check.

The known candle-export JSON/CSV gap is documented in [the API reference](../../docs/API.md) and [roadmap](../../docs/roadmap.md). Run `make test-gateway` when validation is requested.
