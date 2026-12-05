# Production deployment notes

This document describes the checked-in deployment options and the external infrastructure they expect. Compose/Kubernetes assets have not been validated against a live production cluster in this documentation review.

For the deployed resource inventory of each path, what the repository provides versus what you supply, and the per-secret delivery mechanism on Swarm and Kubernetes, see [supported production topologies and secret delivery](production-topology.md). That page also records the configuration gaps that block a Kubernetes deployment as checked in.

## Deployment choices

`docker-compose.prod.yml` is written for Docker Swarm. It deploys application and observability containers, mounts Swarm secrets, and expects Kafka, Redis, PostgreSQL, MongoDB, and ClickHouse endpoints to be supplied externally. Use `make swarm-secrets` after preparing the expected files under `./secrets/`, then `make swarm-deploy`. Swarm ignores Compose `depends_on`; configure restart behavior and operational checks accordingly.

Kubernetes Kustomize manifests are under `deploy/k8s/`. The production overlay includes HPAs for gateway, query-service, and command-service; it requires metrics-server. It sets `CRYPTOSCOPE_ENV=production` with SASL_SSL Kafka wiring and HTTPS CORS, deploys the observability stack, and mounts an out-of-band `cryptoscope-secrets` Secret as files. The data services, TLS certificates, secret operator, registry pull secret, managed Kafka endpoints, and StorageClass are still supplied by you (see [production topologies](production-topology.md#gaps-to-close-before-exposure)). The staging overlay requires Keycloak authentication like production; it sets `CRYPTOSCOPE_ENV=staging` on every service and inherits `DEV_MODE=false`, and the gateway refuses to start with `DEV_MODE=true` outside an explicitly development environment.

## External dependencies

Provision supported versions, persistence, TLS, backups, and network policy for:

- Kafka with topic creation/retention and SASL_SSL credentials for production.
- Redis with TLS and AUTH for gateway rate limiting and ingest dedupe.
- PostgreSQL for tenant, watchlist, alert-rule, and trigger records.
- ClickHouse for candle writes and queries.
- MongoDB for raw tick archival.
- Keycloak (or a compatible issuer) with a signing key set and matching issuer/audience claims.
- Prometheus/Grafana/Loki/trace storage or managed equivalents.

No production SLO, capacity target, or restore objective is established in the repository. Set these before launch and exercise recovery procedures.

## Secret settings in service code

Supported file-backed settings include:

| Service | Secret variables |
| --- | --- |
| `api-gateway`, `ingest-service` | `REDIS_PASSWORD_FILE` |
| `api-gateway` | `STREAM_TOKEN_SECRET` (or `STREAM_TOKEN_SECRET_FILE`); at least 16 characters, shared by every gateway replica |
| `api-gateway`, `query-service`, `command-service`, `alert-service` | `INTERNAL_AUTH_TOKEN` (or `INTERNAL_AUTH_TOKEN_FILE`); at least 16 characters, the same value on every service and replica |
| Kafka clients | `KAFKA_SASL_USERNAME_FILE`, `KAFKA_SASL_PASSWORD_FILE`, optional `KAFKA_TLS_CA_FILE` |
| `command-service`, `alert-service` | `POSTGRES_DSN_FILE` |
| `stream-processor` | `MONGO_URI_FILE`, `CLICKHOUSE_USER_FILE`, `CLICKHOUSE_PASSWORD_FILE` |
| `query-service` | `CLICKHOUSE_USER_FILE`, `CLICKHOUSE_PASSWORD_FILE` |

Exact production validation differs by service. Set `CRYPTOSCOPE_ENV=production` as required, provide mounted files with restrictive permissions, and confirm the corresponding config loader before deploying. The Swarm YAML also references external secret names; create them using the Makefile workflow and its required filenames. On Kubernetes both overlays mount the out-of-band `cryptoscope-secrets` Secret at `/etc/cryptoscope/secrets` and point the `<VAR>_FILE` variables at it, and the production overlay sets `CRYPTOSCOPE_ENV=production`, so the same file-backed validation runs there; create the Secret (template: `deploy/k8s/base/secrets.example.yaml`) and the `cryptoscope-registry` pull secret before applying. See [secret delivery on each path](production-topology.md#kubernetes-secret-delivery) for the per-path mapping.

## Gateway identity and network boundary

Configure `DEV_MODE=false`, `KEYCLOAK_JWKS_URL`, `KEYCLOAK_ISSUER`, `KEYCLOAK_AUDIENCE`, and explicit HTTPS `CORS_ALLOWED_ORIGINS`. Production gateway validation rejects dev bypass and malformed/missing CORS origins. JWT tenant identity is forwarded as headers to internal services.

The stream processor writes every candle and `candle_updated` event under its `TENANT_ID`. That value must be the UUID the gateway forwards in the `tenant_id` claim; the processor rejects a non-UUID value at startup. A different value produces candles no client can read and makes alert-service price-history writes fail against the UUID tenant column.

Those tenant headers are an authorization input, so the services only trust them when the request carries the shared internal token. Set the same `INTERNAL_AUTH_TOKEN` on the gateway and on query-service, command-service, and alert-service; production validation requires a mounted `INTERNAL_AUTH_TOKEN_FILE` of at least 16 characters in each of them, and the gateway refuses to start in production without its own copy. The gateway sends the token on proxied HTTP requests (`X-Internal-Auth`) and as gRPC metadata, and strips any client-supplied header of the same name. Keep the service ports off untrusted networks as well: the Kubernetes NetworkPolicies admit only the gateway (plus alert-service's backfill reads of query-service), their Compose ports bind to loopback, and the Swarm stack publishes only the gateway and frontend. Rotating the token requires restarting the gateway and every service together; a mismatch fails closed.

SSE uses short-lived stream tokens: the browser exchanges its bearer token at `POST /v1/candles/stream-token` and connects with `?token=...`, bound to one tenant, one interval, and up to 20 symbols for 60 seconds by default. Set `STREAM_TOKEN_SECRET` (or mount `STREAM_TOKEN_SECRET_FILE`) to the same value on every gateway replica; production validation rejects a missing or short value, and distributed tokens fail to verify if replicas use different secrets. The token is carried in the stream query string, so edge and access logs must not record query parameters. See [roadmap](roadmap.md) and [security](SECURITY.md).

Alert-service routes scope every read and mutation to the tenant the gateway forwards; that header is only trusted together with the internal token described above. Admin backfill jobs additionally require the `admin` realm role at the gateway and run in an alert-service worker that reads candles from query-service over `QUERY_SERVICE_URL` (default `http://query-service:8001`) with the same internal token. The Kubernetes NetworkPolicy admits alert-service on query-service port 8001; the Swarm stack uses the shared overlay network. Two alert-service replicas claim jobs with `FOR UPDATE SKIP LOCKED`, so a job runs once; a running job whose worker disappears is failed after a 15-minute lease.

## Scaling and data integrity

Scale Kafka consumers with partition counts and consumer replicas in mind. The repository's production overlay does not autoscale ingest, stream-processor, or alert-service. The gateway and query/command services have CPU-based HPAs. Validate ClickHouse merge behavior and queries at expected volume, Kafka replay and retention, MongoDB retention, Postgres backup/restore, and Redis persistence/failover.

Ingestion claims its dedupe key before Kafka publish and confirms it only after the broker accepts the tick; a failed publish releases the claim so the next poll retries. Completed keys are retained for 24 hours. Coinbase only trades USD pairs, so an `INGEST_SYMBOLS` entry like `BTCUSDT` is fetched as `BTC-USD` and published as `BTCUSD`; USD and USDT candles are separate series and are not converted, so subscribe to the series whose quote you actually need.

## Operations still to define

- SLOs, error budgets, paging thresholds, and ownership.
- Backups and restore tests for every stateful dependency.
- Kafka lag, ingestion freshness, failed source polls, dead-letter volume on `market.ticks.dlq`, and SSE connection observability. Set retention on the dead-letter topic long enough to investigate and replay failures; the processor only commits a malformed message after the copy is durable, so a broker outage stalls that partition rather than losing data.
- Runbooks for key rotation, credential rotation, database recovery, broker outage, replay, and capacity incidents.
- Load and fault-injection baselines.
