# Security posture and known gaps

This is a code-informed inventory, not a certification or complete security audit. The gateway is designed as the client edge, but service-level authorization and network boundaries still matter.

## Identity and authorization model

- **Client identity.** Outside development mode, `api-gateway` validates RS256 JWT signatures using Keycloak JWKS and checks issuer, audience, expiry, and a required `tenant_id` claim. Tenant identity is derived from that verified claim, never from a request parameter.
- **Service identity.** The gateway forwards tenant headers only together with a shared `INTERNAL_AUTH_TOKEN` (`X-Internal-Auth` for HTTP, gRPC metadata for query-service). Query-service, command-service, and alert-service verify it in constant time and reject anything else with `401`; only `/healthz` stays open for probes. The gateway strips any client-supplied `X-Internal-Auth` header, so a direct caller cannot forge tenant headers.
- **Network boundary.** Kubernetes NetworkPolicies admit query, command, and alert services only from the gateway (plus Prometheus scrapes, and alert-service to query-service for backfill reads). The Compose stack binds internal ports to `127.0.0.1`, and the Swarm stack publishes only the gateway and frontend.

## Implemented controls

- The gateway derives tenant identity from verified JWT claims and forwards tenant headers to downstream services.
- Alert-service routes derive their scope from the gateway-forwarded `X-Tenant-Id` instead of a caller-supplied filter, reject requests without a usable identity with `401`, apply a tenant predicate to every read, update, and delete, and report another tenant's records as `404`. Route tests cover the cross-tenant cases.
- The gateway has Redis-backed rate limiting, configured security headers, and explicit origin matching when CORS origins are configured. Its CORS allow headers include `Idempotency-Key`, so browser writes from an allowed origin pass preflight.
- SSE connections are authorized by HMAC-signed stream tokens bound to one tenant, one interval, and at most 20 symbols, expiring after 60 seconds by default. Tenant identity for the stream comes from the token, not caller headers; a connection may narrow the signed set, but a symbol outside it is rejected with `401`, and the hub only delivers candles for the series a client actually subscribed to. Tokens are versioned, so one minted for the older single-symbol contract fails verification. Non-browser clients may connect with a bearer token instead. The stream route no longer sets a wildcard CORS origin.
- Administrative backfill operations require a Keycloak realm role: the gateway gates them on the `admin` realm role, and the downstream alert-service routes remain reachable only with the shared internal token.
- Production configuration is validated at startup: gateway dev bypass, Redis password/TLS, HTTPS CORS origins, internal auth token length, stream-token secret length, Keycloak settings, and Kafka transport settings in relevant services.
- Compose and Swarm configuration supports secret files/Swarm secrets for selected credentials; the Kubernetes overlays mount one out-of-band Secret as files. See [deployment](deployment.md) for the per-path mapping.
- Share links are capability URLs: the token is the whole authorization for the public read, snapshots are capped at 64 KiB, expiry and revocation are checked on every read, and the public route is rate-limited by the gateway.

## Known gaps

1. **Stream tokens travel in query strings.** They are short-lived and series-scoped, but any proxy or access log that records query parameters will capture them. Configure logging to omit query strings and keep the TTL short.
2. **Python services expose no Prometheus endpoint.** This weakens operational alerting rather than authorization, but it leaves availability SLOs partly unmeasured ([operations](operations.md)).
3. **Production deployment is not verified.** Neither the Swarm stack nor the Kubernetes overlay has run against a live cluster, and secrets/TLS/broker/CIDR values remain operator-supplied ([deployment](deployment.md), [roadmap](roadmap.md)).
4. **Redis-backed rate limiting fails open** when Redis errors or no limiter is supplied, by design; availability over strictness.

## Development-only behavior

`DEV_MODE=true` disables gateway JWT validation. The gateway accepts `X-Tenant-Id` or supplies `demo-tenant`. The frontend's local nginx proxy injects a fixed demo tenant UUID. These values are for the local Compose setup only. The gateway accepts `DEV_MODE=true` only when the environment is explicitly `development`, `dev`, `local`, or `test` (via `CRYPTOSCOPE_ENV`, `APP_ENV`, or `ENVIRONMENT`) and refuses to start otherwise, including when no environment is set. Compose sets `CRYPTOSCOPE_ENV=development`; the Kubernetes staging overlay labels the gateway `staging` and inherits `DEV_MODE=false`, so it requires Keycloak credentials like production.

The repository contains demo credentials and Compose fallback credentials, and `.env.example` lists them for local use. Replace them for any shared deployment.

## Other security considerations

- Ensure all client traffic uses TLS at the edge; gateway HSTS alone does not terminate TLS.
- Scope Redis, Kafka, ClickHouse, MongoDB, and PostgreSQL credentials to the minimum required privileges.
- Keep service ports internal and apply network policies. Rotate `INTERNAL_AUTH_TOKEN` together on the gateway and the services; a mismatch fails closed with `401` rather than falling back to unauthenticated access.
- Review data retention, user data deletion, and backups for market ticks and alert history.
- Avoid high-cardinality or sensitive identifiers in metric labels and logs.
- Rotate Keycloak signing keys and service credentials; verify JWKS refresh and outage behavior operationally.
- Share-link tokens are HMAC-signed with `SHARE_TOKEN_SECRET` (falling back to `INTERNAL_AUTH_TOKEN` when unset); set a dedicated secret in production so rotating one does not rotate the other, and note that rotating it invalidates every outstanding link. Treat a share link as a credential and revoke it when it should stop working.

Report security issues privately to the repository owner rather than opening a public issue with exploit details.
