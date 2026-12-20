# Cryptoscope

Cryptoscope is a multi-tenant cryptocurrency market analytics application. Go services read Binance and Coinbase public market data (WebSocket trade streams by default, with REST polling as the opt-out), publish normalized price ticks to Kafka, and aggregate them into candles. The API gateway exposes market queries, watchlists, alert rules, trigger history, and server-sent candle updates to a React client.

## System map

| Component | Stack | Responsibility |
| --- | --- | --- |
| `ingest-service` | Go | Poll Binance and Coinbase, or subscribe to their trade streams when enabled, publish deduplicated ticks labelled by their actual quote currency, and capture order-book depth and forced orders on their own topics |
| `stream-processor` | Go | Consume ticks, depth, and liquidations, archive raw data in MongoDB, write candles/snapshots/liquidations to ClickHouse, publish candle events, and dead-letter unparseable payloads |
| `query-service` | Python/FastAPI + gRPC | Read candles, indicators, analytics studies, depth, liquidations, symbol coverage, and exports from ClickHouse (and the raw-tick archive for footprint reads) |
| `command-service` | Python/FastAPI | Own watchlists, alert rules, workspaces, notes, shares, strategies, portfolios, copilot state, and chart analyses in PostgreSQL; publish domain events |
| `alert-service` | Python/FastAPI | Evaluate candle events against rules, persist triggers, run backfills, backtests, and walk-forward optimizations, apply paper trading, poll derivatives, dispatch notifications and digests |
| `api-gateway` | Go | HTTP edge, JWT authentication, tenant propagation, rate limiting, backend proxying, and SSE |
| `frontend` | React, TypeScript, Vite | Dashboard, market views, screener, radar, replay, strategy lab, portfolio, copilot, watchlists, alert management, and trigger history |

Kafka topics default to `market.ticks.raw`, `market.depth.raw`, `market.liquidations.raw`, `domain.events`, and `alerts.triggers`. PostgreSQL stores command and alert records, ClickHouse stores candles, depth snapshots, liquidations, and large prints, MongoDB archives raw ticks, and Redis backs rate limiting, ingestion deduplication, and trade cursors.

## Run locally

Docker Compose v2 is required. Copy `.env.example` to `.env` first, then choose a stack:

```sh
# Self-contained: bundles PostgreSQL on a Compose-managed network.
make up-local

# Or, if you already run the shared PostgreSQL from ~/projects/shared-services
# (and its shared-services-network): set POSTGRES_DSN in .env, then
make up
```

Both targets apply PostgreSQL migrations, start the stack, and seed the demo watchlist and alert rule. Then:

```sh
make ps
make logs
make seed               # re-seed demo data (idempotent keys)
make down               # stop the stack and remove Compose volumes
make down-local         # same for the self-contained stack
```

The UI is served at `http://localhost:5173`, the API gateway at `http://localhost:8080`, Keycloak at `http://localhost:8081`, Grafana at `http://localhost:3000`, and Prometheus at `http://localhost:9090`. `make up`/`make up-local` enable the `dev` Compose profile so Keycloak is available for local OIDC login. The realm includes `demo@cryptoscope.local`; its default password is `demo-password`. Change local credentials before sharing the environment.

`make up-all` starts the backend containers and then runs the Vite development server on the host; it requires Node.js/npm in addition to Docker but does not start Keycloak. The gateway and the query, command, and alert services share `INTERNAL_AUTH_TOKEN` from `.env`; the gateway presents it on every proxied request so a caller that bypasses the gateway is rejected. For API calls, the development gateway accepts `X-Tenant-Id` while `DEV_MODE=true`; Compose pairs that with `CRYPTOSCOPE_ENV=development`, since the bypass is rejected under any other environment label.

## Useful commands

```sh
make test              # Go, Python, and frontend suites
make lint              # Go, Python, and frontend checks
make proto             # regenerate Go and Python protobuf bindings
make migrate           # apply command-service Alembic migrations
make frontend          # production frontend build
make help              # full target list
```

Test and lint commands run in Docker Compose containers.

## Documentation

The documentation set lives in [`docs/`](docs/README.md):

- [Architecture](docs/architecture.md), [capability inventory](docs/capabilities.md) (what already exists), and [ADRs](docs/adr/README.md)
- [API reference](docs/api.md) and [trade semantics](docs/trade-semantics.md)
- [Deployment](docs/deployment.md), [security](docs/security.md), and [LLM providers](docs/llm-providers.md)
- [Development](docs/development.md) and [operations](docs/operations.md) (SLOs, performance, runbooks)
- [Roadmap](docs/roadmap.md)

## Repository layout

`proto/` contains service contracts; `services/` contains the six deployable application services and command-service Alembic migrations; `libs/` contains shared Go and Python packages; `frontend/` contains the SPA; `deploy/` contains Keycloak, observability, and Kubernetes manifests; root-level `docker-compose*.yml` files define Compose stacks; and `docs/` contains operational, API, contributor, and architecture documentation.

The project is licensed under the [MIT License](LICENSE).
