# Security posture and known gaps

This is a code-informed inventory, not a certification or complete security audit. The gateway is designed as the client edge, but service-level authorization and network boundaries still matter.

## Implemented controls

- Outside development mode, the gateway validates RS256 JWT signatures using Keycloak JWKS and checks issuer, audience, expiry, and a required `tenant_id` claim.
- The gateway derives tenant identity from verified JWT claims and forwards tenant headers to downstream services.
- Alert-service routes derive their scope from the gateway-forwarded `X-Tenant-Id` instead of a caller-supplied filter, reject requests without a usable identity with `401`, apply a tenant predicate to every read, update, and delete, and report another tenant's records as `404`.
- The gateway has Redis-backed rate limiting, configured security headers, and explicit origin matching when CORS origins are configured. Its CORS allow headers include `Idempotency-Key`, so browser writes from an allowed origin pass preflight.
- SSE connections are authorized by HMAC-signed stream tokens bound to one tenant, symbol, and interval and expiring after 60 seconds by default. Tenant identity for the stream comes from the token, not caller headers, and the hub only delivers candles for the subscribed series. Non-browser clients may connect with a bearer token instead. The stream route no longer sets a wildcard CORS origin.
- Production configuration has validation for gateway dev bypass, Redis password/TLS, HTTPS CORS origins, and Kafka transport settings in relevant services.
- Compose and Swarm configuration supports secret files/Swarm secrets for selected credentials.

## High-priority gaps

1. **Internal services must not be publicly reachable.** Tenant headers are trusted by downstream APIs. Alert-service authorization only holds if the trusted header comes from the gateway, so network policy and authentication must prevent untrusted direct access to the service port.
2. **Stream tokens travel in query strings.** They are short-lived and series-scoped, but any proxy or access log that records query parameters will capture them. Configure logging to omit query strings and keep the TTL short.

See [roadmap](roadmap.md) for issue details and fixes to track.

## Development-only behavior

`DEV_MODE=true` disables gateway JWT validation. The gateway accepts `X-Tenant-Id` or supplies `demo-tenant`. The frontend's local nginx proxy injects a fixed demo tenant UUID. These values are for the local Compose setup only. The gateway accepts `DEV_MODE=true` only when the environment is explicitly `development`, `dev`, `local`, or `test` (via `CRYPTOSCOPE_ENV`, `APP_ENV`, or `ENVIRONMENT`) and refuses to start otherwise, including when no environment is set. Compose sets `CRYPTOSCOPE_ENV=development`; the Kubernetes staging overlay labels the gateway `staging` and inherits `DEV_MODE=false`, so it requires Keycloak credentials like production.

The repository contains demo credentials and Compose fallback credentials, and `.env.example` lists them for local use. Replace them for any shared deployment.

## Other security considerations

- Ensure all client traffic uses TLS at the edge; gateway HSTS alone does not terminate TLS.
- Scope Redis, Kafka, ClickHouse, MongoDB, and PostgreSQL credentials to the minimum required privileges.
- Keep service ports internal and apply network policies.
- Review data retention, user data deletion, and backups for market ticks and alert history.
- Avoid high-cardinality or sensitive identifiers in metric labels and logs.
- Rotate Keycloak signing keys and service credentials; verify JWKS refresh and outage behavior operationally.

Report security issues privately to the repository owner rather than opening a public issue with exploit details.
