# Supported production topologies and secret delivery

This document records the two production deployment paths the repository supports, what each one actually deploys, which infrastructure you must supply, and how every credential reaches a container on each path.

The details below come from the checked-in configuration, not from a live environment: `docker-compose.prod.yml`, `deploy/k8s/**`, the Makefile deploy targets, and the service configuration loaders. The Kubernetes overlays were rendered with `kubectl kustomize` on **November 27, 2026** to confirm names, environment variables, and resource counts. **Neither path has been deployed to a real cluster for this document**, and no runtime behavior here should be read as verified.

## Supported topologies at a glance

| | Docker Swarm | Kubernetes |
| --- | --- | --- |
| Manifest | `docker-compose.prod.yml` | `deploy/k8s/base` + `overlays/{staging,production}` |
| Deploy command | `make swarm-deploy` | `make k8s-deploy K8S_OVERLAY=overlays/production` |
| Data tier | External, managed, reached over the overlay network | Assumed in-cluster pods in the same namespace |
| Kafka | Wired for managed `SASL_SSL` (SCRAM-SHA-512) | Wired for in-cluster plaintext `kafka:9092` |
| Credential mechanism | Swarm secrets mounted as files at `/run/secrets/*`, read through `<VAR>_FILE` | One `Opaque` Secret consumed as plain environment variables through `secretKeyRef` |
| Autoscaling | None; static replica counts | CPU HPAs for gateway, query-service, command-service |
| Starter/migration | `alembic upgrade head` inside every command-service replica | `alembic upgrade head` initContainer in every command-service pod |
| Assessment | Closest to the documented production rules, still missing TLS termination, health checks, and a production Keycloak config | A template only; see [gaps](#gaps-to-close-before-exposure) — as checked in it cannot run against managed Kafka or the managed data tier it targets |

Both paths deploy the same application tier and leave the stateful tier to you. If you need managed, network-separated Kafka and databases today, Swarm is the path whose wiring matches that shape; the Kubernetes manifests need the edits listed under [gaps](#gaps-to-close-before-exposure) first.

## What the repository deploys, and what you supply

| Component | In the repository | You supply |
| --- | --- | --- |
| `ingest-service`, `stream-processor`, `query-service`, `command-service`, `alert-service`, `api-gateway`, `frontend` | Images built by `make k8s-build` / `docker compose build` | A registry, `imagePullSecrets` (Kubernetes images are referenced as `cryptoscope/*:latest` with no pull secret), and image tags |
| Kafka, PostgreSQL, ClickHouse, MongoDB, Redis | Nothing | Provisioned instances, TLS, credentials, topic creation, and retention |
| Keycloak | Local realm and demo user under `deploy/keycloak/` | A production realm, realm roles (`admin` for backfill), signing keys, and HTTPS endpoints |
| Prometheus, Grafana, Jaeger, OpenTelemetry collector | Configs under `deploy/` (Prometheus scrape config, dashboards, collector, Loki, Fluent Bit) | Pods/services on Kubernetes (only Fluent Bit and Loki are in the base), storage, and exposure |
| Ingress, TLS certificates, DNS | An nginx `Ingress` for `api.cryptoscope.example.com` and `app.cryptoscope.example.com` with no `tls` block | `tls` blocks, a certificate issuer, DNS records, and an nginx ingress controller |
| Secrets | Swarm: external secret names; Kubernetes: a committed placeholder `Secret` | Real values, and an external secret workflow |

## Service ports and exposure

| Service | Ports | Swarm exposure | Kubernetes exposure |
| --- | --- | --- | --- |
| `frontend` | 80 | Published | `Service` + Ingress `app.cryptoscope.example.com` |
| `api-gateway` | 8080 HTTP, 9101 metrics | Published | `Service` + Ingress `api.cryptoscope.example.com` under `/api` |
| `query-service` | 8001 HTTP, 9001 gRPC | Internal only | ClusterIP only |
| `command-service` | 8002 HTTP | Internal only | ClusterIP only |
| `alert-service` | 8003 HTTP | Internal only | ClusterIP only |
| `ingest-service` | 9100 metrics and `/healthz` | Internal only | ClusterIP only |
| `stream-processor` | 9100 metrics and `/healthz` | Internal only | ClusterIP only |
| `keycloak` | 8080 | `expose`d, **not published** | Not deployed |
| `prometheus`, `grafana`, `jaeger` | 9090, 3000, 16686 | Published | Not deployed |

Internal service ports are never published on either path. Tenant headers are trusted only from the gateway, and that trust rests on the shared internal token described below; do not expose `8001`–`8003` or `9001` through an ingress or edge proxy.

## Topology A — Docker Swarm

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

- **No health checks.** The production Compose file defines none, so Swarm cannot restart a wedged container or hold traffic back from a starting one. `restart_policy: any` with a 10-second delay is the only restart mechanism, and Swarm ignores `depends_on`, so cold starts see connection refused until dependencies accept traffic.
- **Migrations run in every replica.** `command-service` starts with `alembic upgrade head && uvicorn ...` while the stack sets `replicas: 2`, even though the inline comment says to keep it at 1 during migration. Either set the replica count to 1 and scale after the migration, or run migrations as a separate one-shot task.
- **The gateway is published without TLS.** Port 8080 is published in `mode: ingress` with no TLS terminator in the stack. Put an HTTPS edge proxy (Traefik, nginx, or a cloud load balancer) in front of ports 8080 and 80, and register its public origins in `CORS_ALLOWED_ORIGINS`.
- **Keycloak runs in development mode.** The stack starts Keycloak with `kc.sh start-dev --import-realm` and publishes no port for it. Browsers must still reach the issuer URL used in `KEYCLOAK_ISSUER` and the frontend's `VITE_OIDC_ISSUER`, so either point those at an externally hosted Keycloak or publish this one behind your TLS edge; `start-dev` is not a production Keycloak configuration.
- **Published ports** are limited to `frontend` 80, `api-gateway` 8080, Jaeger 16686, Prometheus 9090, and Grafana 3000. Restrict the last three at the network edge; they have no authentication in this stack apart from Grafana's admin login.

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

All services run with `CRYPTOSCOPE_ENV=production`, which activates the strict validation described under [how the services validate credentials](#how-the-services-validate-credentials). Note that `alert-service` notification settings (`SMTP_*`, `SLACK_WEBHOOK_URL`, `ALERT_WEBHOOK_URL`, `ALERT_WEBHOOK_AUTH`) and the Grafana admin credentials are still plain environment variables from `.env`, not secrets — keep that file out of source control and prefer injecting them at deploy time.

## Topology B — Kubernetes

Kustomize bases live in `deploy/k8s/base`; `overlays/staging` (namespace `cryptoscope-staging`, prefix `staging-`) and `overlays/production` (namespace `cryptoscope-prod`, prefix `prod-`) both build on it. The rendered production overlay contains 8 Deployments (the seven services plus Loki), 1 DaemonSet (Fluent Bit), 8 Services, 2 Ingresses, 16 NetworkPolicies, 3 HPAs, 1 Secret, and 2 ConfigMaps.

```
Ingress (nginx) ─ /api ─▶ api-gateway ─┬─▶ query-service:9001 (gRPC) / 8001
  api.<domain>                         ├─▶ command-service:8002
  app.<domain> ─▶ frontend:80           └─▶ alert-service:8003
                                              └─▶ query-service:8001 (backfill reads)
```

- **Ingress.** `api.cryptoscope.example.com` maps `/api(/|$)(.*)` to the gateway with `rewrite-target: /$2`, so the gateway receives `/v1/...` paths; `app.cryptoscope.example.com` maps `/` to the frontend. Hostnames are placeholders, no `tls:` block is defined, and the nginx ingress class must exist.
- **Namespaces and prefixes.** Each overlay rewrites the namespace and adds a prefix, which kustomize applies consistently to resources and to the `secretKeyRef` entries that point at the Secret (production renders it as `prod-cryptoscope-secrets`). NetworkPolicies, Roles, and the Fluent Bit `ClusterRole` match the in-namespace `app:` labels, not the prefix.
- **Autoscaling.** The production overlay adds CPU-utilization HPAs for `api-gateway`, `query-service`, and `command-service` and deliberately omits static `replicas` patches for those three. It requires metrics-server. `ingest-service`, `stream-processor`, `alert-service`, and the frontend remain at base replica counts.
- **Probes.** Every service has `/healthz` liveness and readiness probes on its own HTTP or metrics port; the frontend probes `/`. The internal-token middleware leaves `/healthz` open, so probes need no credentials.
- **Network policy.** `network-policies.yaml` applies namespace-wide default deny for both directions. Per-service policies then allow only: the ingress controller to the gateway and Grafana, Prometheus scrapes (`app: prometheus`), the gateway to query/command/alert, alert-service to query-service on 8001, each service to its own data stores, OTLP to the collector, and DNS to CoreDNS. `ingest-service` additionally gets `443` egress to public addresses only.
- **Data store expectations.** The datastore policies select `app: postgres`, `app: clickhouse`, `app: mongo`, `app: redis`, and `app: kafka` pods inside the namespace. **The base deploys none of them**, so this path assumes either you run those pods in this namespace with those labels or you add egress rules for external endpoints — with default deny in place, a managed Kafka or PostgreSQL endpoint is unreachable until you do.
- **Observability.** `fluent-bit.yaml` (DaemonSet) and `loki.yaml` are included; Prometheus, Grafana, Jaeger, and the OpenTelemetry collector are referenced by `OTEL_EXPORTER_OTLP_ENDPOINT: http://otel-collector:4317` and by the observability NetworkPolicies but are **not** part of the rendered output. Deploy those separately, or tracing and scraping stay non-functional.

### Kubernetes secret delivery

All application secrets live in one `Opaque` Secret, `cryptoscope-secrets` in the base (rendered as `prod-cryptoscope-secrets` / `staging-cryptoscope-secrets`), and are consumed as **environment variables** through `secretKeyRef`. `deploy/k8s/base/secrets.yaml` is committed with placeholder `stringData`, and no `ExternalSecret`, `SealedSecret`, or CSI driver is configured: replace it with your secret manager's output before applying, and remove the placeholder values from the applied config.

| Secret key | Environment variable | Consumers |
| --- | --- | --- |
| `POSTGRES_DSN` | `POSTGRES_DSN` | `command-service` (app and initContainer), `alert-service` |
| `REDIS_PASSWORD` | `REDIS_PASSWORD` (`optional: true`) | `api-gateway`, `ingest-service`, `command-service` |
| `MONGO_URI` | `MONGO_URI` | `stream-processor` |
| `CLICKHOUSE_PASSWORD` | `CLICKHOUSE_PASSWORD` | `query-service`, `stream-processor` (username is the plain env var `cryptoscope`) |
| `KEYCLOAK_JWKS_URL`, `KEYCLOAK_ISSUER`, `KEYCLOAK_AUDIENCE` | same names | `api-gateway` |
| `STREAM_TOKEN_SECRET` | `STREAM_TOKEN_SECRET` | `api-gateway` (same value on every replica) |
| `INTERNAL_AUTH_TOKEN` | `INTERNAL_AUTH_TOKEN` | `api-gateway`, `query-service`, `command-service`, `alert-service` (same value everywhere) |

There are **no Kafka credential keys** on this path: every service points at `KAFKA_BROKERS: kafka:9092` with no security protocol, so the manifests describe plaintext in-cluster Kafka.

## How the services validate credentials

The strict production checks are keyed on `CRYPTOSCOPE_ENV=production`. This is the single most important difference between the two paths and a common source of startup failures.

| Runtime | Checked when `CRYPTOSCOPE_ENV=production` |
| --- | --- |
| `api-gateway` | `REDIS_PASSWORD_FILE` set and password non-empty, `REDIS_TLS_ENABLED=true`, HTTPS-only `CORS_ALLOWED_ORIGINS` without wildcards or paths, `STREAM_TOKEN_SECRET` ≥ 16 characters, `INTERNAL_AUTH_TOKEN` ≥ 16 characters, Keycloak JWKS/issuer/audience present and absolute URLs |
| Python services (`query`, `command`, `alert`) | `<VAR>_FILE` required for `POSTGRES_DSN`, `CLICKHOUSE_USER`, `CLICKHOUSE_PASSWORD`, `MONGO_URI`, and `INTERNAL_AUTH_TOKEN` **where the service declares that setting**; `KAFKA_SECURITY_PROTOCOL=SASL_SSL`; `KAFKA_SASL_USERNAME_FILE` and `KAFKA_SASL_PASSWORD_FILE`; `INTERNAL_AUTH_TOKEN` ≥ 16 characters |
| Both | `DEV_MODE=true` is refused unless `CRYPTOSCOPE_ENV` is `development`, `dev`, `local`, or `test` |

Two consequences worth stating explicitly:

1. **Swarm satisfies these rules by construction** — it sets `CRYPTOSCOPE_ENV=production` and mounts every required `_FILE`.
2. **The Kubernetes overlays never set `CRYPTOSCOPE_ENV`** (the only occurrence is `staging` on the gateway in the staging overlay), so the service containers run without the production checks even though they receive real credentials as environment variables. Setting `CRYPTOSCOPE_ENV=production` in Kubernetes today makes every Python pod fail at startup until you convert the Secret to `_FILE` mounts (or volumes) and add SASL_SSL Kafka settings. Decide deliberately: either add that wiring, or keep the environment label out of production and accept that the file-based production validation is bypassed there.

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

These are not credentials but must be correct before traffic arrives, and several are missing on the Kubernetes path today.

| Setting | Where | Swarm | Kubernetes |
| --- | --- | --- | --- |
| `CRYPTOSCOPE_ENV=production` | gateway and Python services | Set on every service | **Not set** — see above |
| `DEV_MODE=false` | gateway | Set | Set in base and production overlay |
| `CORS_ALLOWED_ORIGINS` | gateway | Required from `.env` (HTTPS origins) | **Not set** — the production origin check never runs, and browser writes from a separate origin fail preflight |
| `QUERY_SERVICE_URL` | alert-service backfill | `http://query-service:8001` | `http://query-service:8001` |
| `TENANT_ID` | stream-processor | Required from `.env`; must be the UUID the gateway forwards in the `tenant_id` claim | Secret key `TENANT_ID` (placeholder is the demo tenant; replace it with the deployment's tenant UUID) |
| `KAFKA_TOPIC_TICKS`, `KAFKA_TOPIC_EVENTS`, `KAFKA_TOPIC_ALERTS`, `KAFKA_TOPIC_TICKS_DLQ` | producers/consumers | Defaults, overridable | Defaults |
| `PROMETHEUS_METRICS_PORT` | ingest, processor, gateway | 9100 / 9101 | 9100 / 9101 |

Provision the dead-letter topic (`market.ticks.dlq` by default) with retention long enough to inspect and replay malformed ticks; the processor commits a malformed message only after the copy is durable, so a broker failure stalls that partition instead of dropping data.

## Gaps to close before exposure

Recorded from the checked-in configuration; none of these were exercised against a live cluster.

1. **Kubernetes has no secured Kafka wiring.** Services point at plaintext `kafka:9092` and the Secret carries no SASL or CA keys. Running against the managed Kafka that `docs/production.md` requires means adding `KAFKA_SECURITY_PROTOCOL`, `KAFKA_SASL_MECHANISM`, and `_FILE`-backed SASL settings to the four consumers/producers.
2. **Kubernetes data-store NetworkPolicies target in-namespace pods** while the base deploys no data stores. With default deny in place, external endpoints need explicit `ipBlock` egress rules; the DNS policy permits only CoreDNS, so resolver selection also matters for external hostnames.
3. **Neither path terminates TLS.** The Swarm stack publishes plaintext ports and the Kubernetes Ingress has no `tls` block. Credentials, bearer tokens, and stream tokens in query strings must never cross the network unencrypted.
4. **The Kubernetes production overlay does not enable production validation** (`CRYPTOSCOPE_ENV`, `CORS_ALLOWED_ORIGINS` absent) and ships a committed placeholder Secret with no external secret operator or `imagePullSecrets`.
5. **The Kubernetes observability pods are not deployed** even though services and policies reference `otel-collector`, `prometheus`, `jaeger`, and `grafana`.
6. **`command-service` runs migrations from every replica on both paths.** Use one replica (or a dedicated job) for the migration step, then scale.
7. **The Swarm stack has no health checks and no autoscaling,** and its Keycloak service runs `start-dev` with no published port; browsers cannot reach that issuer until you front it with TLS.
8. **`docs/production.md`'s secret table remains accurate for Swarm only.** Its warning that not all secrets are uniformly file-backed is the same point as gap 4: on Kubernetes every secret arrives as an environment variable.

## Verifying changes to these assets

```sh
kubectl kustomize deploy/k8s/overlays/production   # renders without a cluster
kubectl kustomize deploy/k8s/overlays/staging
docker compose -f docker-compose.prod.yml config    # needs the required .env values
docker compose -f docker-compose.prod.yml config --services
make swarm-secrets                                  # idempotent; reports missing files
```

Rendering proves the manifests are syntactically valid and shows the names and environment variables that will be applied. It does not prove that a cluster accepts them, that probes pass, or that NetworkPolicies admit the intended traffic.

## Related documentation

- [Production deployment notes](production.md) — external dependencies, secret settings, and the operations still to define.
- [Deployment and local setup](DEPLOYMENT.md) — Compose workflow and the production checklist.
- [Security](SECURITY.md) — authentication boundaries and enforcement.
- [Roadmap](roadmap.md) — open operational work, including load tests, SLOs, and restore drills.
