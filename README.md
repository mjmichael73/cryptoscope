# Cryptoscope

Cryptoscope is a multi-tenant cryptocurrency market analytics application. Go services poll Binance and Coinbase public REST APIs, publish normalized price ticks to Kafka, and aggregate them into candles. The API gateway exposes market queries, watchlists, alert rules, trigger history, and server-sent candle updates to a React client.

## System map

| Component | Stack | Responsibility |
| --- | --- | --- |
| `ingest-service` | Go | Poll Binance and Coinbase, or subscribe to their trade streams when enabled, and publish deduplicated ticks labelled by their actual quote currency |
| `stream-processor` | Go | Consume ticks, archive raw data in MongoDB, write candles to ClickHouse, publish candle events, and dead-letter unparseable payloads |
| `query-service` | Python/FastAPI + gRPC | Read candles, indicators, symbol coverage, and exports from ClickHouse |
| `command-service` | Python/FastAPI | Own watchlists and alert-rule writes in PostgreSQL; publish domain events |
| `alert-service` | Python/FastAPI | Evaluate candle events against rules, persist triggers, run backfills and backtests, and route notifications to tenant-owned channels |
| `api-gateway` | Go | HTTP edge, JWT authentication, tenant propagation, rate limiting, backend proxying, and SSE |
| `frontend` | React, TypeScript, Vite | Dashboard, market views, watchlists, alert management, and trigger history |

Kafka topics default to `market.ticks.raw`, `domain.events`, and `alerts.triggers`. PostgreSQL stores command and alert records, ClickHouse stores candles, MongoDB archives raw ticks, and Redis backs rate limiting and ingestion deduplication.

## Run locally

Docker Compose is the supported development environment, and Docker Compose v2 is required. The Compose file expects the external Docker network `shared-services-network` and the shared PostgreSQL instance reachable on it, so the stack is not self-contained on a clean machine. Copy `.env.example` to `.env` before the commands below; it already contains the shared PostgreSQL DSN and the local data-store credentials. The `shared-services-network` and shared PostgreSQL service must exist; see [local setup](docs/DEPLOYMENT.md#local-docker-compose).

Then run:

```sh
make up                 # apply PostgreSQL migrations, then start the full stack
make ps
make logs
make seed               # seed the demo watchlist and alert rule
make down               # stop the stack and remove Compose-managed volumes
```

The UI is served at `http://localhost:5173`, the API gateway at `http://localhost:8080`, Keycloak at `http://localhost:8081`, Grafana at `http://localhost:3000`, and Prometheus at `http://localhost:9090`. `make up` enables the `dev` Compose profile so Keycloak is available for local OIDC login. The realm includes `demo@cryptoscope.local`; its default password is `demo-password`. Change local credentials before sharing the environment.

`make up` applies command-service Alembic migrations before starting the stack. The command-service also runs migrations on its own startup when launched directly through Docker Compose.

`make up-all` starts backend containers and then runs the Vite development server on the host; it requires Node.js/npm in addition to Docker. The gateway and the query, command, and alert services share `INTERNAL_AUTH_TOKEN` from `.env`; the gateway presents it on every proxied request so a caller that bypasses the gateway is rejected. `make seed` requires a running gateway and uses the local dev tenant headers. For API calls, the development gateway accepts `X-Tenant-Id` while `DEV_MODE=true`; Compose pairs that with `CRYPTOSCOPE_ENV=development`, since the bypass is rejected under any other environment label.

## Useful commands

```sh
make test              # Go, Python, and frontend suites
make lint              # Go, Python, and frontend checks
make proto             # regenerate Go and Python protobuf bindings
make migrate           # apply command-service Alembic migrations
make frontend          # production frontend build
```

The Makefile and [development guide](docs/guides/development.md) are the authoritative command references. Test and lint commands run in Docker Compose containers. They were not run as part of this documentation review.

## Documentation

- [Architecture](docs/architecture.md) and [ADRs](docs/adr/README.md)
- [API reference](docs/API.md) and [usage examples](docs/guides/usage.md)
- [Deployment](docs/DEPLOYMENT.md), [production notes](docs/production.md), [production topologies and secret delivery](docs/production-topology.md), and [security](docs/SECURITY.md)
- [Development](docs/guides/development.md), [testing](docs/testing.md), and [contributing](docs/CONTRIBUTING.md)
- [Operations and service levels](docs/operations.md), [performance testing](docs/performance.md), and [trade semantics](docs/trade-semantics.md)
- [Runbooks](docs/runbooks/incident-response.md): incident response, [backup and restore](docs/runbooks/backup-restore.md), [outage drills](docs/runbooks/outage-drills.md)
- [Roadmap and review findings](docs/roadmap.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md) and [changelog](docs/CHANGELOG.md)

## Known review findings

The confirmed P1 and P2 findings from the November 15, 2026 review are resolved and tracked in [the roadmap](docs/roadmap.md): alert-service tenant scope and SSE tenant/series binding are enforced with cross-tenant tests, ingestion dedupe no longer suppresses failed publishes, the CORS preflight allows `Idempotency-Key`, `/v1/candles/export` honors CSV and JSON, the internal services authenticate the gateway with a shared token, and Coinbase USD quotes are published as their own `BTCUSD`-style series instead of being labeled with USDT symbols. Malformed ticks are copied to `market.ticks.dlq` before their source offset is committed. Ingestion reports per-symbol misses and exports fetch-coverage metrics, so partial and empty provider polls are visible instead of looking like healthy batches. Alert-service rolling closes are persisted to PostgreSQL and restored on startup, and administrators can queue backfill jobs from the Admin page that a background worker runs while the UI polls their status. Alert rules can be backtested: the Alert Rules page queues a replay over stored candles, a worker records trigger counts, forward returns, worst adverse move, and quiet periods, and the response states that evaluation is close-based. HP-3 is complete: opt-in WebSocket trade streams, durable Redis trade cursors, `buy_volume` on the candle contract, large-print trade markers served by `GET /v1/large-prints`, and a [trade-semantics](docs/trade-semantics.md) comparison of the two venues, which also corrected an inverted Coinbase taker side. Production-operations tooling now exists (load-test harness, Prometheus rules, SLIs/SLOs, runbooks, backup/restore scripts), but no latency baseline, restore drill, or outage drill has been run, so those roadmap items remain open. Alert rules can be backtested, can combine conditions over up to five symbols in an AND/OR/NOT tree, and can route notifications to tenant-owned channels with encrypted secrets, quiet hours, and a daily digest; the Market Data page reads every indicator in one batched request.

## Repository layout

`proto/` contains service contracts; `services/` contains the six deployable application services and command-service Alembic migrations; `libs/` contains shared Go and Python packages; `frontend/` contains the SPA; `deploy/` contains Keycloak, observability, and Kubernetes manifests; root-level `docker-compose*.yml` files define Compose stacks; and `docs/` contains operational, API, contributor, and architecture documentation.

The project is licensed under the [MIT License](LICENSE).
