# API gateway

Go HTTP edge for client REST and SSE. It validates Keycloak JWTs outside dev mode, resolves/forwards tenant identity, rate-limits `/v1/*`, translates query requests to gRPC, and proxies command/alert HTTP routes.

SSE clients exchange their bearer token for a short-lived stream token at `POST /v1/candles/stream-token` and pass it to `GET /v1/candles/stream?token=...`. A token is bound to one tenant, one interval, and up to 20 symbols (`symbols=BTCUSDT,ETHUSDT`; the single-series `symbol` parameter still works) and is signed with `STREAM_TOKEN_SECRET` (shared by all replicas; required in production) for `STREAM_TOKEN_TTL_SECONDS` (default 60). One connection then carries the whole set: the hub polls each distinct series once per tick, reads two intervals back so a just-closed bar is included, delivers each closed bar once, and delivers a series only to clients that subscribed to it. A request may narrow the token's set but never add a symbol the token did not sign.

Local HTTP defaults to port 8080. Configuration is in `internal/config/config.go`; route wiring is in `internal/gateway/gateway.go`. The gateway's `/healthz` is a process check, not a full dependency readiness check.

The candle export route serializes CSV (default) or JSON itself from the gRPC read; see [the API reference](../../docs/api.md#market-data). Run `make test-gateway` when validation is requested.
