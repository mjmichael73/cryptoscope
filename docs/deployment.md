# Deployment

This page covers running Cryptoscope locally and the two supported production paths. The production details come from checked-in configuration, not from a live environment: neither path has been deployed to a real cluster, so no runtime behavior here is verified.

## Local Docker Compose

Docker Compose v2 is required. There are two local stacks, sharing one `.env`:

| Stack | Command | File | PostgreSQL |
| --- | --- | --- | --- |
| Default | `make up` | `docker-compose.yml` | **External**: the shared PostgreSQL from `~/projects/shared-services` on the external `shared-services-network`. `POSTGRES_DSN` must be set in `.env`. |
| Self-contained | `make up-local` | `docker-compose.local.yml` | **Bundled**: a `postgres` service on the Compose-managed `cryptoscope-network`. Leave `POSTGRES_DSN` unset; the DSN is built from `POSTGRES_USER`/`POSTGRES_PASSWORD`/`POSTGRES_DB`. |

`docker-compose.yml` intentionally stays on the shared-services topology; for a clean checkout with no external prerequisites, use `docker-compose.local.yml`. Copy `.env.example` to `.env` first, then adjust: uncomment and set `POSTGRES_DSN` for `make up`, or leave it commented for `make up-local`.

```sh
make up        # apply PostgreSQL migrations, start the stack, seed demo data
make ps
make logs
make seed      # re-seed the demo watchlist and alert rule (idempotent keys)
make down      # stop the stack and remove Compose volumes
```

`make up` and `make up-local` both run command-service migrations (`python -m app.migrate`, advisory-locked) in a one-off container before starting the stack, so the schema is current before application services start, and both finish by running `scripts/bootstrap.sh`, which waits for the gateway and seeds the demo watchlist and alert rule. When starting services directly with Docker Compose, command-service also applies migrations under the same lock during its own startup.

`make up-all` starts backend and observability containers, then runs the Vite frontend on the host at port 5173 (requires Node/npm). It does not start Keycloak; use `make up` first if you need OIDC login. Alternatively, `make frontend-dev` starts Vite when the backend is already running.

`make up`/`make up-local` enable the `dev` Compose profile, which starts Keycloak alongside the frontend container. Keycloak uses realm `cryptoscope`, client `cryptoscope-frontend`, user `demo@cryptoscope.local`, and `KEYCLOAK_DEMO_PASSWORD` (default `demo-password`). Keycloak and gateway dev defaults are for local use only, and `make seed` assumes the stack is running in its local dev configuration.

The frontend uses the authorization-code flow with PKCE and requests `openid profile email`. The realm template lets Keycloak create its built-in client scopes, assigns tenant/audience mappers directly to the frontend client, and supplies a complete demo user profile. Both frontend proxies preserve the browser's host and port for `/auth/` requests. Tokens are kept in the tab's `sessionStorage`; the local gateway still bypasses JWT validation while `DEV_MODE=true`.

Market Data chart analysis is optional. Configure the server-side LLM provider in `.env` using the [LLM providers guide](llm-providers.md). Keep real provider keys out of source control and use mounted secrets in production.

## Local service endpoints

| Component | Port | Notes |
| --- | --- | ---: |
| Frontend | 5173 | Vite or frontend container |
| API gateway | 8080 | Public local HTTP/SSE edge |
| Keycloak | 8081 | Started by `make up` via the `dev` profile |
| Query-service | 8001 / 9001 | HTTP / gRPC; internal use, bound to `127.0.0.1` |
| Command-service | 8002 | Internal HTTP, bound to `127.0.0.1` |
| Alert-service | 8003 | Internal HTTP, bound to `127.0.0.1` |
| PostgreSQL | 5432 (loopback) | Bundled only in `docker-compose.local.yml`; the default stack uses the shared instance (override with `POSTGRES_DSN` in `.env`) |
| ClickHouse | 8123 / 9000 | HTTP / native protocol |
| MongoDB | 27017 | Raw tick archive |
| Redis | 6380 | Host port mapped to container port 6379 |
| Kafka | 9092 | Local broker |
| Prometheus / Grafana | 9090 / 3000 | Metrics and dashboards |

Check the Compose file for exact published ports and credentials before relying on this table in a modified environment. Internal service ports are bound to loopback on purpose.

## Compose files

- `docker-compose.yml`: local application stack on the shared-services topology (external PostgreSQL and network), plus Keycloak and observability services.
- `docker-compose.local.yml`: the same stack, self-contained with a bundled PostgreSQL on its own network.
- `docker-compose.tests.yml`: isolated test and lint runners using source bind mounts.
- `docker-compose.prod.yml`: Docker Swarm application/observability stack using external data services and Swarm secrets. It does not provision the external Postgres, Kafka, Redis, ClickHouse, or MongoDB clusters.

## Production paths

Two production paths are supported. Both deploy the application tier and leave the stateful tier to you.

| | Docker Swarm | Kubernetes |
| --- | --- | --- |
| Manifest | `docker-compose.prod.yml` | `deploy/k8s/base` + `overlays/{staging,production}` |
| Deploy command | `make swarm-deploy` | `make k8s-deploy K8S_OVERLAY=overlays/production` |
| Data tier | External, managed, reached over the overlay network | In-namespace pods **or** managed endpoints (service egress `ipBlock` rules; replace the placeholder CIDRs) |
| Kafka | Wired for managed `SASL_SSL` (SCRAM-SHA-512) | Production overlay wired for `SASL_SSL`; base `KAFKA_BROKERS` still names in-cluster `kafka:9092` — patch it to your managed endpoints |
| Credential mechanism | Swarm secrets mounted as files at `/run/secrets/*`, read through `<VAR>_FILE` | One `Opaque` Secret created out-of-band (template: `deploy/k8s/base/secrets.example.yaml`), mounted as files at `/etc/cryptoscope/secrets`, read through `<VAR>_FILE` |
| Autoscaling | None; static replica counts | CPU HPAs for gateway, query-service, command-service |
| Starter/migration | `python -m app.migrate` inside every command-service replica | `python -m app.migrate` initContainer in every command-service pod |
| Assessment | Closest to the documented production rules; TLS termination is still yours to add at the edge | Production validation and SASL wiring are in place; you must still create the Secret and TLS/registry secrets, point `KAFKA_BROKERS` at SASL_SSL endpoints, and replace the `ipBlock` placeholders |

Migrations on both paths run through `app.migrate`, which holds a PostgreSQL advisory lock, so replicas can boot together without applying the same migration concurrently.

### Service ports and exposure

| Service | Ports | Swarm exposure | Kubernetes exposure |
| --- | --- | --- | --- |
| `frontend` | 80 | Published | `Service` + Ingress `app.cryptoscope.example.com` |
| `api-gateway` | 8080 HTTP, 9101 metrics | Published | `Service` + Ingress `api.cryptoscope.example.com` under `/api` |
| `query-service` | 8001 HTTP, 9001 gRPC | Internal only | ClusterIP only |
| `command-service` | 8002 HTTP | Internal only | ClusterIP only |
| `alert-service` | 8003 HTTP | Internal only | ClusterIP only |
| `ingest-service` | 9100 metrics and `/healthz` | Internal only | ClusterIP only |
| `stream-processor` | 9100 metrics and `/healthz` | Internal only | ClusterIP only |
| `keycloak` | 8080 | Published on `8081` (terminate TLS in front) | Not deployed — external IdP assumed |
| `prometheus`, `grafana`, `jaeger` | 9090, 3000, 16686 | Published | ClusterIP (Grafana also reachable via its NetworkPolicy ingress path) |

Internal service ports are never published on either path. Tenant headers are trusted only from the gateway, and that trust rests on the shared internal token described below; do not expose `8001`–`8003` or `9001` through an ingress or edge proxy.

### Docker Swarm

`docker-compose.prod.yml` deploys the application tier, Keycloak, and observability onto a Swarm overlay network named `cryptoscope-prod`, with the stateful tier reachable on that network but managed elsewhere.

```
Internet ──▶ edge/TLS proxy (yours) ──▶ frontend:80 ──▶ api-gateway:8080
                                                │
              ┌─────────────────────────────────┼──────────────────────────────┐
              ▼                                 ▼                              ▼
      query-service:8001/9001          command-service:8002          alert-service:8003
              │                                 │                              │
     ClickHouse (external)            PostgreSQL + Kafka (external)     PostgreSQL, Kafka,
                                                                        query-service:8001
```

Replica counts are static: `api-gateway` 3, `query-service` 3, `alert-service` 2, `command-service` 2, `frontend` 2, and 1 each for `ingest-service`, `stream-processor`, Keycloak, and the observability services, with Fluent Bit as a `mode: global` service per node. There is no autoscaler; use `docker service scale cryptoscope_api-gateway=N`.

Operational characteristics to plan around:

- **Health checks are defined.** Every application service has a Compose `healthcheck`: the Python services probe `/healthz` with `urllib`, the Go services use their binary's `-healthcheck` mode (`libs/go/healthcheck`) because their distroless images have no shell or curl, the frontend probes with `wget`, and Keycloak probes `/auth/health/ready`. Swarm itself only honors these for `docker service` health display/restart decisions you configure; `restart_policy: any` with a 10-second delay remains the restart mechanism, and Swarm ignores `depends_on`, so cold starts see connection refused until dependencies accept traffic.
- **Migrations run in every replica, serialized.** `command-service` starts with `python -m app.migrate && uvicorn ...` at `replicas: 2`; the entrypoint holds a PostgreSQL advisory lock, so concurrent boots queue instead of racing DDL.
- **The gateway is published without TLS.** Port 8080 is published in `mode: ingress` with no TLS terminator in the stack. Put an HTTPS edge proxy (Traefik, nginx, or a cloud load balancer) in front of ports 8080 and 80, and register its public origins in `CORS_ALLOWED_ORIGINS`.
- **Keycloak runs in production mode behind your TLS edge.** The stack starts Keycloak with `kc.sh start --import-realm`, sets `KC_HOSTNAME` from the environment (default `auth.example.com` — set the real hostname), allows the plaintext hop from the terminating front (`KC_HTTP_ENABLED=true`), and publishes `8081:8080` through the routing mesh. Set `KEYCLOAK_ISSUER`/`VITE_OIDC_ISSUER` to the matching HTTPS issuer. Its embedded database is single-instance (the service is pinned at 1 replica); externalize with `KC_DB_URL_*` for anything durable.
- **Published ports** are limited to `frontend` 80, `api-gateway` 8080, Jaeger 16686, Prometheus 9090, and Grafana 3000. Restrict the last three at the network edge; they have no authentication in this stack apart from Grafana's admin login.

### Kubernetes

Kustomize bases live in `deploy/k8s/base`; `overlays/staging` (namespace `cryptoscope-staging`, prefix `staging-`) and `overlays/production` (namespace `cryptoscope-prod`, prefix `prod-`) both build on it. The rendered production overlay contains 12 Deployments (the seven services plus Loki, Prometheus, Grafana, the OpenTelemetry collector, and Jaeger), 1 DaemonSet (Fluent Bit), 12 Services, 2 Ingresses, 16 NetworkPolicies, 3 HPAs, 3 PVCs (Loki, Prometheus, Grafana), 7 ConfigMaps (Loki's plus the generated observability configs), and **no Secret** — `cryptoscope-secrets` is created out-of-band, so pods stay `Pending` until it and the registry pull secret exist.

```
Ingress (nginx) ─ /api ─▶ api-gateway ─┬─▶ query-service:9001 (gRPC) / 8001
  api.<domain>                         ├─▶ command-service:8002
  app.<domain> ─▶ frontend:80           └─▶ alert-service:8003
                                              └─▶ query-service:8001 (backfill reads)
```

- **Ingress.** `api.cryptoscope.example.com` maps `/api(/|$)(.*)` to the gateway with `rewrite-target: /$2`, so the gateway receives `/v1/...` paths; `app.cryptoscope.example.com` maps `/` to the frontend. Both Ingresses carry a `tls:` block naming an out-of-band certificate Secret (`cryptoscope-tls` / `cryptoscope-frontend-tls`); create them with cert-manager or `kubectl create secret tls` before applying, or the controller will serve no certificate. Hostnames are placeholders, and the nginx ingress class must exist.
- **Namespaces and prefixes.** Each overlay rewrites the namespace and adds a prefix, which kustomize applies consistently to resources and to Secret references (`secretName` volumes, `secretKeyRef`), so the out-of-band Secret in the production namespace must be named `prod-cryptoscope-secrets`. NetworkPolicies, Roles, and the Fluent Bit `ClusterRole` match the in-namespace `app:` labels, not the prefix.
- **Autoscaling.** The production overlay adds CPU-utilization HPAs for `api-gateway`, `query-service`, and `command-service` and deliberately omits static `replicas` patches for those three. It requires metrics-server. `ingest-service`, `stream-processor`, `alert-service`, and the frontend remain at base replica counts.
- **Probes.** Every service has `/healthz` liveness and readiness probes on its own HTTP or metrics port; the frontend probes `/`. The internal-token middleware leaves `/healthz` open, so probes need no credentials.
- **Network policy.** `network-policies.yaml` applies namespace-wide default deny for both directions. Per-service policies then allow only: the ingress controller to the gateway and Grafana, Prometheus scrapes (`app: prometheus`), the gateway to query/command/alert, alert-service to query-service on 8001, each service to its own data stores, OTLP to the collector, and DNS to CoreDNS. `ingest-service` additionally gets `443` egress to public addresses only.
- **Data store expectations.** The datastore policies select `app: postgres`, `app: clickhouse`, `app: mongo`, `app: redis`, and `app: kafka` pods inside the namespace. **The base deploys none of them**, so either run those pods in this namespace with those labels, or use the managed-endpoint egress each service policy carries: an `ipBlock: 10.0.0.0/8` rule on the relevant datastore ports. That CIDR is a placeholder for private addressing — replace it with your providers' endpoint CIDRs (and note the Kafka rules still target in-namespace `app: kafka` pods on 9092; managed Kafka also needs the `KAFKA_BROKERS` patch described above). DNS egress to CoreDNS is allowed namespace-wide.
- **Observability.** The base deploys the full stack: Fluent Bit (DaemonSet), Loki, Prometheus (with the alert rules from `deploy/prometheus/alerts.yaml`), Grafana (provisioned datasources and dashboards), the OpenTelemetry collector, and Jaeger all-in-one. Configuration is generated from copies under `deploy/k8s/base/config/` because Kustomize cannot read files above the base (a drift-guard test, `tests/test_k8s_config_copies.py`, keeps the copies identical to the Compose originals). Prometheus and Grafana persist on PVCs using the cluster-default StorageClass; Jaeger storage is in-memory — spans vanish on restart.

## Secrets

### Swarm secret delivery

`make swarm-secrets` creates each external secret from `./secrets/<name>.txt` if it does not already exist; `secrets/` is git-ignored. `docker stack deploy` cannot read file-based secrets, which is why every secret below is declared `external: true` and created ahead of the deploy.

| Secret (file `secrets/<name>.txt`) | Mounted at | Read by | Setting |
| --- | --- | --- | --- |
| `postgres_dsn` | `/run/secrets/postgres_dsn` | `command-service`, `alert-service` | `POSTGRES_DSN_FILE` |
| `redis_password` | `/run/secrets/redis_password` | `api-gateway`, `ingest-service` | `REDIS_PASSWORD_FILE` |
| `mongo_uri` | `/run/secrets/mongo_uri` | `stream-processor` | `MONGO_URI_FILE` |
| `clickhouse_user` | `/run/secrets/clickhouse_user` | `query-service`, `stream-processor` | `CLICKHOUSE_USER_FILE` |
| `clickhouse_password` | `/run/secrets/clickhouse_password` | `query-service`, `stream-processor` | `CLICKHOUSE_PASSWORD_FILE` |
| `kafka_sasl_username` | `/run/secrets/kafka_sasl_username` | ingest, processor, command, alert | `KAFKA_SASL_USERNAME_FILE` |
| `kafka_sasl_password` | `/run/secrets/kafka_sasl_password` | ingest, processor, command, alert | `KAFKA_SASL_PASSWORD_FILE` |
| `kafka_ca` | `/run/secrets/kafka_ca` | ingest, processor, command, alert | `KAFKA_TLS_CA_FILE` |
| `stream_token_secret` | `/run/secrets/stream_token_secret` | `api-gateway` | `STREAM_TOKEN_SECRET_FILE` |
| `internal_auth_token` | `/run/secrets/internal_auth_token` | `api-gateway`, `query-service`, `command-service`, `alert-service` | `INTERNAL_AUTH_TOKEN_FILE` |

All services run with `CRYPTOSCOPE_ENV=production`, which activates the strict validation described below. Note that `alert-service` notification settings (`SMTP_*`, `SLACK_WEBHOOK_URL`, `ALERT_WEBHOOK_URL`, `ALERT_WEBHOOK_AUTH`) and the Grafana admin credentials are still plain environment variables from `.env`, not secrets — keep that file out of source control and prefer injecting them at deploy time.

### Kubernetes secret delivery

All application secrets live in one `Opaque` Secret, `cryptoscope-secrets` (rendered name `prod-cryptoscope-secrets` / `staging-cryptoscope-secrets` per overlay). **No Secret is committed**: `deploy/k8s/base/secrets.example.yaml` is a template with placeholder values and every key the services need; create the real Secret from it out-of-band (or generate it with External Secrets/Sealed Secrets/a cloud operator — none is shipped). Every application pod mounts the Secret as files at `/etc/cryptoscope/secrets` and points the matching `<VAR>_FILE` env var at the file — the same file-backed mechanism the production validation requires. The gateway additionally reads Keycloak settings, `STREAM_TOKEN_SECRET`, and `INTERNAL_AUTH_TOKEN` as plain env vars via `secretKeyRef`.

| Secret key | Delivery | Consumers |
| --- | --- | --- |
| `POSTGRES_DSN` | `POSTGRES_DSN_FILE` | `command-service` (app and migrate initContainer), `alert-service` |
| `CLICKHOUSE_USER`, `CLICKHOUSE_PASSWORD` | `*_FILE` | `query-service`, `stream-processor` |
| `MONGO_URI` | `MONGO_URI_FILE` | `stream-processor` |
| `REDIS_PASSWORD` | `REDIS_PASSWORD_FILE` (ingest always; gateway via production overlay) | `api-gateway`, `ingest-service`, `command-service` (env) |
| `KAFKA_SASL_USERNAME`, `KAFKA_SASL_PASSWORD` | `*_FILE` | ingest, stream-processor, command, alert, query (validation only) |
| `INTERNAL_AUTH_TOKEN` | `INTERNAL_AUTH_TOKEN_FILE` (gateway also env) | gateway, query, command, alert (same value everywhere) |
| `TENANT_ID` | plain env via `secretKeyRef` | `stream-processor` |
| `KEYCLOAK_JWKS_URL`, `KEYCLOAK_ISSUER`, `KEYCLOAK_AUDIENCE`, `STREAM_TOKEN_SECRET` | plain env via `secretKeyRef` | `api-gateway` |
| `GRAFANA_ADMIN_USER`, `GRAFANA_ADMIN_PASSWORD` | plain env via `secretKeyRef` | `grafana` |

Optional `KAFKA_TLS_CA` (PEM bundle) mounts alongside when present; only set `KAFKA_TLS_CA_FILE` when the key holds a real bundle, since an empty file is rejected at startup. Pods also reference a `cryptoscope-registry` `imagePullSecrets` entry (prefixed per overlay): create that pull secret in the target namespace before applying.

## How the services validate credentials

The strict production checks are keyed on `CRYPTOSCOPE_ENV=production`. This is the single most important difference between the two paths and a common source of startup failures.

| Runtime | Checked when `CRYPTOSCOPE_ENV=production` |
| --- | --- |
| `api-gateway` | `REDIS_PASSWORD_FILE` set and password non-empty, `REDIS_TLS_ENABLED=true`, HTTPS-only `CORS_ALLOWED_ORIGINS` without wildcards or paths, `STREAM_TOKEN_SECRET` ≥ 16 characters, `INTERNAL_AUTH_TOKEN` ≥ 16 characters, Keycloak JWKS/issuer/audience present and absolute URLs |
| Python services (`query`, `command`, `alert`) | `<VAR>_FILE` required for `POSTGRES_DSN`, `CLICKHOUSE_USER`, `CLICKHOUSE_PASSWORD`, `MONGO_URI`, and `INTERNAL_AUTH_TOKEN` **where the service declares that setting**; `KAFKA_SECURITY_PROTOCOL=SASL_SSL`; `KAFKA_SASL_USERNAME_FILE` and `KAFKA_SASL_PASSWORD_FILE`; `INTERNAL_AUTH_TOKEN` ≥ 16 characters |
| Both | `DEV_MODE=true` is refused unless `CRYPTOSCOPE_ENV` is `development`, `dev`, `local`, or `test` |

Two consequences worth stating explicitly:

1. **Swarm satisfies these rules by construction** — it sets `CRYPTOSCOPE_ENV=production` and mounts every required `_FILE`.
2. **The Kubernetes production overlay now satisfies them too** — it patches `CRYPTOSCOPE_ENV=production` (plus `KAFKA_SECURITY_PROTOCOL=SASL_SSL`, Redis TLS, and `CORS_ALLOWED_ORIGINS`) onto every service, and the base mounts the Secret as `_FILE`s. The staging overlay sets `CRYPTOSCOPE_ENV=staging` on every service instead, which keeps the production-only checks off while still requiring Keycloak auth at the gateway. The remaining operator duties are the values no manifest can supply: create `cryptoscope-secrets` with real credentials, point `KAFKA_BROKERS` at SASL_SSL endpoints, and replace the placeholder CORS origin and `ipBlock` CIDRs.

Supported file-backed settings in service code:

| Service | Secret variables |
| --- | --- |
| `api-gateway`, `ingest-service` | `REDIS_PASSWORD_FILE` |
| `api-gateway` | `STREAM_TOKEN_SECRET` (or `STREAM_TOKEN_SECRET_FILE`); at least 16 characters, shared by every gateway replica |
| `api-gateway`, `query-service`, `command-service`, `alert-service` | `INTERNAL_AUTH_TOKEN` (or `INTERNAL_AUTH_TOKEN_FILE`); at least 16 characters, the same value on every service and replica |
| Kafka clients | `KAFKA_SASL_USERNAME_FILE`, `KAFKA_SASL_PASSWORD_FILE`, optional `KAFKA_TLS_CA_FILE` |
| `command-service`, `alert-service` | `POSTGRES_DSN_FILE` |
| `stream-processor` | `MONGO_URI_FILE`, `CLICKHOUSE_USER_FILE`, `CLICKHOUSE_PASSWORD_FILE` |
| `query-service` | `CLICKHOUSE_USER_FILE`, `CLICKHOUSE_PASSWORD_FILE` |

## Secret rotation

| Secret | Rotation effect |
| --- | --- |
| `INTERNAL_AUTH_TOKEN` | A mismatch fails closed with `401` on every proxied request. Update the gateway and all three downstream services together, then restart them. |
| `STREAM_TOKEN_SECRET` | Gateway replicas must share the value. Rotating it invalidates outstanding stream tokens; connected clients reconnect through the frontend's mint-on-reconnect path. Requires a gateway restart. |
| `REDIS_PASSWORD` | Shared by the gateway (rate limiting), ingest dedupe, and command-service idempotency. Rotate with the Redis instance and restart those services. |
| `POSTGRES_DSN`, `CLICKHOUSE_*`, `MONGO_URI` | Restart the consuming services; in-flight migrations and consumers resume on the new connection. |
| Kafka SASL username/password/CA | Restart ingest, stream-processor, command-service, and alert-service. A broker outage during rotation stalls consumption rather than losing data, since dead-letter publishing gates the commit. |
| Keycloak signing keys | Non-secret settings, but new signing keys are picked up through the JWKS URL; keep issuer and audience stable or every token is rejected. |

## Required non-secret configuration

These are not credentials but must be correct before traffic arrives, and several are placeholders on the Kubernetes path today.

| Setting | Where | Swarm | Kubernetes |
| --- | --- | --- | --- |
| `CRYPTOSCOPE_ENV=production` | all services | Set on every service | Set by the production overlay on every service; `staging` in the staging overlay |
| `DEV_MODE=false` | gateway | Set | Set in base and production overlay |
| `CORS_ALLOWED_ORIGINS` | gateway | Required from `.env` (HTTPS origins) | Set by the production overlay to a placeholder HTTPS origin — replace with yours |
| `KAFKA_BROKERS` | Kafka consumers/producers | Required from `.env` (SASL_SSL endpoints) | Base names in-cluster `kafka:9092`; patch to your SASL_SSL endpoints for managed Kafka |
| `QUERY_SERVICE_URL` | alert-service backfill | `http://query-service:8001` | `http://query-service:8001` |
| `TENANT_ID` | stream-processor | Required from `.env`; must be the UUID the gateway forwards in the `tenant_id` claim | Secret key `TENANT_ID` (placeholder is the demo tenant; replace it with the deployment's tenant UUID) |
| `KAFKA_TOPIC_TICKS`, `KAFKA_TOPIC_EVENTS`, `KAFKA_TOPIC_ALERTS`, `KAFKA_TOPIC_TICKS_DLQ` | producers/consumers | Defaults, overridable | Defaults |
| `PROMETHEUS_METRICS_PORT` | ingest, processor, gateway | 9100 / 9101 | 9100 / 9101 |

Provision the dead-letter topic (`market.ticks.dlq` by default) with retention long enough to inspect and replay malformed ticks; the processor commits a malformed message only after the copy is durable, so a broker failure stalls that partition instead of dropping data.

## Production checklist

- Set `CRYPTOSCOPE_ENV=production` and `DEV_MODE=false` where supported. The gateway accepts `DEV_MODE=true` only when the environment is explicitly development (`development`, `dev`, `local`, or `test`).
- Configure Keycloak JWKS URL, issuer, and audience on the gateway.
- Set explicit HTTPS `CORS_ALLOWED_ORIGINS` on the gateway. The CORS allow headers include `Idempotency-Key`, so browser writes from those origins pass preflight.
- Provide Kafka SASL_SSL credentials and CA trust as mounted files for Kafka clients.
- Provide PostgreSQL, MongoDB, ClickHouse, and Redis endpoints and credentials. Components use `_FILE` settings selectively; inspect the table above and each service config because not every secret is uniformly file-backed.
- Set the same `INTERNAL_AUTH_TOKEN` (mounted as `INTERNAL_AUTH_TOKEN_FILE` in production) on the gateway and on query-service, command-service, and alert-service. The services reject requests that do not carry it, so resolve it before the gateway starts.
- Set `QUERY_SERVICE_URL` for alert-service (default `http://query-service:8001`). Its backfill worker calls query-service's HTTP API with the shared internal token; allow alert-service → query-service on port 8001. The Kubernetes NetworkPolicy and Compose stack already include this path, and `make migrate` creates the `price_history` and `backfill_jobs` tables via migrations `0006` and `0007`.
- Configure durable storage, retention, backups, restore procedures, alerting, and restricted network access for internal service ports. See [operations](operations.md).
- Provision `KAFKA_TOPIC_TICKS_DLQ` (default `market.ticks.dlq`) alongside the tick and event topics, with enough retention to inspect and replay malformed ticks.
- Note that Coinbase supplies USD quotes: a requested `BTCUSDT` is ingested as the `BTCUSD` series, so USD and USDT candles are deliberately separate and not converted.
- Review the remaining items in [the roadmap](roadmap.md) - production deployment to a real cluster, the outage drill, and observability-state backups - before multi-tenant exposure.
- Compare a rendered overlay against the documented inventory before applying: this page records what each path deploys, every secret's delivery mechanism, and the remaining operator-supplied values (Kafka broker endpoints, datastore `ipBlock` CIDRs, TLS certificates, the out-of-band Secret and pull Secret, and a default StorageClass).

## Gaps to close before exposure

Recorded from the checked-in configuration; none of these were exercised against a live cluster.

1. **Kubernetes broker endpoints are still yours to patch.** The production overlay sets `SASL_SSL` and the Secret carries (template) SASL keys, but `KAFKA_BROKERS` in the base still names in-cluster `kafka:9092`. Point it at your managed SASL_SSL endpoints (and add escaping/`KAFKA_TLS_CA` if your broker uses a private CA) before applying the production overlay to managed Kafka.
2. **Managed data-store `ipBlock` CIDRs are placeholders.** Service policies allow egress to `10.0.0.0/8` on datastore ports; replace with your providers' CIDRs. In-namespace datastores (pods labeled `app: postgres|clickhouse|mongo|redis|kafka`) work as before.
3. **TLS certificates are out-of-band.** The Kubernetes Ingresses name cert Secrets you must create; the Swarm stack still publishes plaintext ports and needs an HTTPS edge proxy (Traefik/nginx/load balancer) in front. Credentials, bearer tokens, and stream tokens in query strings must never cross the network unencrypted.
4. **Create the secrets before applying.** No placeholder Secret is committed: pods mount `cryptoscope-secrets` (prefixed per overlay) and reference a `cryptoscope-registry` pull secret, so both must exist in the target namespace or pods stay `Pending`.
5. **Observability state is thin.** Prometheus and Grafana persist on PVCs bound through the cluster-default StorageClass (confirm one exists and allows dynamic provisioning); Jaeger is all-in-one with in-memory storage, and observability state is still excluded from the backup scripts.
6. **Migrations are serialized, not eliminated.** `app.migrate`'s advisory lock makes per-replica boot safe on both paths; it requires PostgreSQL reachability at boot (already true) and adds no dedicated migration Job.
7. **Swarm has health checks but no autoscaling.** Every service defines a healthcheck and Keycloak runs in production mode on a published port behind your TLS edge; replica counts remain static (`docker service scale`).
8. **This page's secret tables remain a Swarm↔Kubernetes mapping to re-check per change.** Both paths are file-backed for the validated secrets, but the gateway still receives Keycloak/stream-token settings as env vars on both paths; keep them out of plain environment files.

## External dependencies

Provision supported versions, persistence, TLS, backups, and network policy for:

- Kafka with topic creation/retention and SASL_SSL credentials for production.
- Redis with TLS and AUTH for gateway rate limiting and ingest dedupe.
- PostgreSQL for tenant, watchlist, alert-rule, and trigger records.
- ClickHouse for candle writes and queries.
- MongoDB for raw tick archival.
- Keycloak (or a compatible issuer) with a signing key set and matching issuer/audience claims.
- Prometheus/Grafana/Loki/trace storage or managed equivalents.

No production SLO, capacity target, or restore objective is established in the repository. Set these before launch and exercise recovery procedures ([operations](operations.md)).

## Verifying changes to these assets

```sh
kubectl kustomize deploy/k8s/overlays/production   # renders without a cluster
kubectl kustomize deploy/k8s/overlays/staging
docker compose -f docker-compose.prod.yml config    # needs the required .env values
docker compose -f docker-compose.prod.yml config --services
make swarm-secrets                                  # idempotent; reports missing files
```

Rendering proves the manifests are syntactically valid and shows the names and environment variables that will be applied. It does not prove that a cluster accepts them, that probes pass, or that NetworkPolicies admit the intended traffic.
