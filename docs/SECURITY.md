# Security posture and known gaps

This is a code-informed inventory, not a certification or complete security audit. The gateway is designed as the client edge, but service-level authorization and network boundaries still matter.

## Implemented controls

- Outside development mode, the gateway validates RS256 JWT signatures using Keycloak JWKS and checks issuer, audience, expiry, and a required `tenant_id` claim.
- The gateway derives tenant identity from verified JWT claims and forwards tenant headers to downstream services.
- Alert-service routes derive their scope from the gateway-forwarded `X-Tenant-Id` instead of a caller-supplied filter, reject requests without a usable identity with `401`, apply a tenant predicate to every read, update, and delete, and report another tenant's records as `404`.
- The gateway has Redis-backed rate limiting, configured security headers, and explicit origin matching when CORS origins are configured. Its CORS allow headers include `Idempotency-Key`, so browser writes from an allowed origin pass preflight.
- Production configuration has validation for gateway dev bypass, Redis password/TLS, HTTPS CORS origins, and Kafka transport settings in relevant services.
- Compose and Swarm configuration supports secret files/Swarm secrets for selected credentials.

## High-priority gaps

1. **SSE is not usable with the frontend's production auth flow.** Browser `EventSource` does not send the stored Bearer token. The handler also queries an empty tenant and a hardcoded symbol, rather than the authenticated tenant and selected series.
2. **Internal services must not be publicly reachable.** Tenant headers are trusted by downstream APIs. Alert-service authorization only holds if the trusted header comes from the gateway, so network policy and authentication must prevent untrusted direct access to the service port.

See [roadmap](roadmap.md) for issue details and fixes to track.

## Development-only behavior

`DEV_MODE=true` disables gateway JWT validation. The gateway accepts `X-Tenant-Id` or supplies `demo-tenant`. The frontend's local nginx proxy injects a fixed demo tenant UUID. These values are for the local Compose setup only. The Kubernetes staging overlay enables `DEV_MODE=true`; keep it private and change it before sharing or exposing the environment.

The repository contains demo credentials and Compose fallback credentials. Replace them for any shared deployment. The current checkout has no `.env.example`; do not assume one exists.

## Other security considerations

- Ensure all client traffic uses TLS at the edge; gateway HSTS alone does not terminate TLS.
- Scope Redis, Kafka, ClickHouse, MongoDB, and PostgreSQL credentials to the minimum required privileges.
- Keep service ports internal and apply network policies.
- Review data retention, user data deletion, and backups for market ticks and alert history.
- Avoid high-cardinality or sensitive identifiers in metric labels and logs.
- Rotate Keycloak signing keys and service credentials; verify JWKS refresh and outage behavior operationally.

Report security issues privately to the repository owner rather than opening a public issue with exploit details.
