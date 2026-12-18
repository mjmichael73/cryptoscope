# Security posture and known gaps

This is a code-informed inventory, not a certification or complete security audit. The gateway is designed as the client edge, but service-level authorization and network boundaries still matter.

## Implemented controls

- Outside development mode, the gateway validates RS256 JWT signatures using Keycloak JWKS and checks issuer, audience, expiry, and a required `tenant_id` claim.
- The gateway derives tenant identity from verified JWT claims and forwards tenant headers to downstream services.
- Alert-service routes derive their scope from the gateway-forwarded `X-Tenant-Id` instead of a caller-supplied filter, reject requests without a usable identity with `401`, apply a tenant predicate to every read, update, and delete, and report another tenant's records as `404`.
- The gateway has Redis-backed rate limiting, configured security headers, and explicit origin matching when CORS origins are configured. Its CORS allow headers include `Idempotency-Key`, so browser writes from an allowed origin pass preflight.
- SSE connections are authorized by HMAC-signed stream tokens bound to one tenant, one interval, and at most 20 symbols and expiring after 60 seconds by default. Tenant identity for the stream comes from the token, not caller headers; a connection may narrow the signed set but a symbol outside it is rejected with `401`, and the hub only delivers candles for the series a client actually subscribed to. Tokens are versioned, so one minted for the older single-symbol contract fails verification. Non-browser clients may connect with a bearer token instead. The stream route no longer sets a wildcard CORS origin.
- Internal service calls are authenticated. The gateway sends a shared `INTERNAL_AUTH_TOKEN` on every request it proxies to query-service (HTTP and gRPC), command-service, and alert-service; each service verifies it in constant time and rejects anything else with `401`, leaving only `/healthz` open for probes. The gateway strips any client-supplied `X-Internal-Auth` header, so a direct caller cannot forge tenant headers. Production requires a mounted `INTERNAL_AUTH_TOKEN_FILE` of at least 16 characters.
- Service exposure is restricted at the network layer too: the Kubernetes NetworkPolicies admit the query, command, and alert services only from the gateway (plus Prometheus scrapes, and alert-service to query-service for backfill reads), and the Compose stack binds their published ports to `127.0.0.1`.
- Administrative operations require a Keycloak realm role. `POST/GET /v1/admin/price-history/backfill` is gated on the `admin` realm role by the gateway, and the downstream alert-service routes remain reachable only with the shared internal token. `DEV_MODE=true` disables both checks, which is why it is restricted to a development environment.
- Production configuration has validation for gateway dev bypass, Redis password/TLS, HTTPS CORS origins, internal auth token, and Kafka transport settings in relevant services.
- Compose and Swarm configuration supports secret files/Swarm secrets for selected credentials.

## High-priority gaps

1. **Stream tokens travel in query strings.** They are short-lived and series-scoped, but any proxy or access log that records query parameters will capture them. Configure logging to omit query strings and keep the TTL short.

See the [archived roadmap history](archive/roadmap-history.md) for issue details and the fixes that landed.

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
- Share links are capability URLs: anyone with the token can read the captured snapshot, so treat a link as a credential and revoke it when it should stop working. Tokens are HMAC-signed with `SHARE_TOKEN_SECRET` (falling back to `INTERNAL_AUTH_TOKEN` when unset); set a dedicated secret in production so rotating one does not rotate the other, and note that rotating it invalidates every outstanding link. Expiry and revocation are checked on each read, snapshots are capped at 64 KiB, and the public route is rate-limited by the gateway and requires the shared internal token between gateway and command-service like any other proxied route.

Report security issues privately to the repository owner rather than opening a public issue with exploit details.
