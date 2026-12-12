# Deployment and local setup

## Local Docker Compose

Docker Compose v2 is required. The Compose stack is self-contained: it defines its own PostgreSQL service on the Compose-managed `cryptoscope-network`, so a clean checkout needs no external network or database. Copy `.env.example` to `.env`; it carries the local data-store credentials, so adjust only values that differ for your machine. Inspect `docker-compose.yml` before exposing ports or sharing the environment.

Market Data chart analysis is optional. Configure the server-side LLM provider
in `.env` using the [LLM chart analysis guide](guides/llm-chart-analysis.md).
Keep real provider keys out of source control and use mounted secrets in
production deployments.

```sh
make up       # apply PostgreSQL migrations, then build and start the complete stack
make ps
make logs
make seed     # create the demo watchlist and alert rule
make down     # stop services and remove Compose-managed volumes
```

`make up` starts the bundled PostgreSQL, then runs the migrations (`python -m app.migrate`, advisory-locked) in a one-off command-service container before starting the stack, so the schema is current before application services start. The command-service also applies migrations under the same lock when it starts directly through Docker Compose.

`make up-all` starts backend and observability containers, then runs the Vite frontend on the host at port 5173. That command requires Node/npm. The frontend container serves the UI on host port 5173; the gateway is on 8080 and local Keycloak on 8081.

`make up` enables the `dev` Compose profile, which starts Keycloak alongside the frontend. It uses realm `cryptoscope`, client `cryptoscope-frontend`, user `demo@cryptoscope.local`, and `KEYCLOAK_DEMO_PASSWORD` (default `demo-password`). Keycloak and gateway dev defaults are for local use only. `make seed` calls the gateway and assumes the stack is running in its local dev configuration.

The frontend uses the authorization-code flow with PKCE and requests `openid profile email`. The realm template lets Keycloak create its built-in client scopes, assigns tenant/audience mappers directly to the frontend client, and supplies a complete demo user profile. Both frontend proxies preserve the browser's host and port for `/auth/` requests. Tokens are kept in the tab's `sessionStorage`; the local gateway still bypasses JWT validation while `DEV_MODE=true`. See [OIDC troubleshooting](TROUBLESHOOTING.md#oidcjwt-failures) when updating an already imported local realm.

## Local service endpoints

| Component | Port | Notes |
| --- | ---: | --- |
| Frontend | 5173 | Vite or frontend container |
| API gateway | 8080 | Public local HTTP/SSE edge |
| Keycloak | 8081 | Started by `make up` via the `dev` profile |
| Query-service | 8001 / 9001 | HTTP / gRPC; internal use, bound to `127.0.0.1` |
| Command-service | 8002 | Internal HTTP, bound to `127.0.0.1` |
| Alert-service | 8003 | Internal HTTP, bound to `127.0.0.1` |
| PostgreSQL | 5432 (loopback) | Bundled Compose service on `cryptoscope-network`; override with `POSTGRES_DSN` in `.env` to use an external instance |
| ClickHouse | 8123 / 9000 | HTTP / native protocol |
| MongoDB | 27017 | Raw tick archive |
| Redis | 6380 | Host port mapped to container port 6379 |
| Kafka | 9092 | Local broker |
| Prometheus / Grafana | 9090 / 3000 | Metrics and dashboards |

Check the Compose file for exact published ports and credentials before relying on this table in a modified environment.

## Compose files

- `docker-compose.yml`: local application stack, data stores, Keycloak, and local observability services.
- `docker-compose.tests.yml`: isolated test and lint runners using source bind mounts.
- `docker-compose.prod.yml`: Docker Swarm application/observability stack using external data services and Swarm secrets. It does not provision the external Postgres, Kafka, Redis, ClickHouse, or MongoDB clusters.

## Kubernetes

Kustomize assets are under `deploy/k8s/base` with `staging` and `production` overlays. Build/apply through `make k8s-build`, `make k8s-deploy K8S_OVERLAY=overlays/staging`, or `make k8s-deploy K8S_OVERLAY=overlays/production`. These manifests are deployment templates, not a turnkey cluster: supply the required secrets, data stores, ingress/TLS, image registry, DNS, and metrics-server for HPAs. See [production topologies and secret delivery](production-topology.md#topology-b-kubernetes) for the rendered inventory and the edits required before applying the production overlay against managed Kafka and external data stores. The staging overlay labels the gateway with `CRYPTOSCOPE_ENV=staging` and inherits the base `DEV_MODE=false`, so staging requires Keycloak credentials and refuses to start with the auth bypass enabled.

## Production configuration checklist

- Set `CRYPTOSCOPE_ENV=production` and `DEV_MODE=false` where supported. The gateway accepts `DEV_MODE=true` only when the environment is explicitly development (`development`, `dev`, `local`, or `test`).
- Configure Keycloak JWKS URL, issuer, and audience on the gateway.
- Set explicit HTTPS `CORS_ALLOWED_ORIGINS` on the gateway. The CORS allow headers include `Idempotency-Key`, so browser writes from those origins pass preflight.
- Provide Kafka SASL_SSL credentials and CA trust as mounted files for Kafka clients.
- Provide PostgreSQL, MongoDB, ClickHouse, and Redis endpoints and credentials. Components use `_FILE` settings selectively; inspect `docs/production.md` and each service config because not every secret is uniformly file-backed.
- Set the same `INTERNAL_AUTH_TOKEN` (mounted as `INTERNAL_AUTH_TOKEN_FILE` in production) on the gateway and on query-service, command-service, and alert-service. The services reject requests that do not carry it, so resolve it before the gateway starts.
- Set `QUERY_SERVICE_URL` for alert-service (default `http://query-service:8001`). Its backfill worker calls query-service's HTTP API with the shared internal token; allow alert-service → query-service on port 8001. The Kubernetes NetworkPolicy and Compose stack already include this path, and `make migrate` creates the `price_history` and `backfill_jobs` tables via migrations `0006` and `0007`.
- Configure durable storage, retention, backups, restore procedures, alerting, and restricted network access for internal service ports.
- Review the remaining items in [the roadmap](roadmap.md) - production deployment to a real cluster, the outage drill, and observability-state backups - before multi-tenant exposure.
- Provision `KAFKA_TOPIC_TICKS_DLQ` (default `market.ticks.dlq`) alongside the tick and event topics, with enough retention to inspect and replay malformed ticks.
- Note that Coinbase supplies USD quotes: a requested `BTCUSDT` is ingested as the `BTCUSD` series, so USD and USDT candles are deliberately separate and not converted.

- Compare a rendered overlay against the documented inventory before applying: [production topologies and secret delivery](production-topology.md) records what each path deploys, every secret's delivery mechanism, and the remaining operator-supplied values (Kafka broker endpoints, datastore `ipBlock` CIDRs, TLS certificates, the out-of-band Secret and pull secret, and a default StorageClass).

Full environment variables and limitations are listed in [production deployment](production.md). Authentication and known gaps are covered in [security](SECURITY.md).
