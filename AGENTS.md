# Repository guide for contributors and coding agents

These instructions apply across the repository. Check for nested `AGENTS.md` files before changing a subdirectory; none were present during the December 21, 2026 documentation review.

## Project

Cryptoscope is a Go/Python market-data platform with a React frontend. Its six application services are `ingest-service`, `stream-processor`, `query-service`, `command-service`, `alert-service`, and `api-gateway`. `docker-compose.yml` defines the local stack on the shared-services topology; `docker-compose.local.yml` is the self-contained variant with a bundled PostgreSQL; `docker-compose.tests.yml` defines test and lint runners.

The source of truth for service contracts is `proto/cryptoscope/v1/`. Go modules are included in `go.work`; Python service packages live under `services/*/app` and shared Python code under `libs/python/cryptoscope_shared`.

## Before changing code

- Check [`docs/capabilities.md`](docs/capabilities.md) before proposing or implementing a feature: it maps what already exists by product area. Reconcile the request against it (and `docs/roadmap.md`) instead of rebuilding shipped work.
- Read the closest service README, relevant package code, and the related docs.
- Treat implementation and configuration as authoritative when they differ from prose; update the affected docs in the same change.
- Keep changes scoped. Do not commit unless the user asks.
- Do not claim tests, lint, deployment, or runtime behavior was verified unless you ran the corresponding command or inspected direct evidence.

## Commands

Docker Compose v2 is the expected environment. Common Make targets:

| Command | Effect |
| --- | --- |
| `make up` | Migrate, start the stack via `docker-compose.yml` (requires shared PostgreSQL + `POSTGRES_DSN`), and seed demo data |
| `make up-local` | Migrate, start the self-contained stack via `docker-compose.local.yml` (bundled PostgreSQL), and seed demo data |
| `make up-all` | Start backend containers and run Vite on the host (no Keycloak) |
| `make down` / `make down-local` | Stop the stack and remove Compose volumes |
| `make ps`, `make logs`, `make restart svc=<service>` | Inspect or restart services |
| `make seed` | Re-seed the local demo watchlist and alert rule via the gateway (`scripts/bootstrap.sh`) |
| `make migrate` / `make migrate-new msg="..."` | Apply or create command-service Alembic migrations |
| `make proto` | Regenerate Go and Python protobuf bindings |
| `make test`, `make test-go`, `make test-python`, `make test-frontend` | Run test suites in containers |
| `make test-query-integration` | Run query-service tests against a real ClickHouse container |
| `make lint` | Run Go, Python, and frontend checks in containers |
| `make frontend` / `make frontend-dev` | Build or serve the frontend |
| `make k8s-build`, `make k8s-deploy`, `make k8s-status` | Build images or operate the Kustomize deployment |
| `make swarm-secrets`, `make swarm-deploy`, `make swarm-remove` | Prepare and operate the Swarm stack |

Use `make help` and the Makefile for the current complete target list. There is no `make bootstrap` target; the demo data command is `make seed`.

## Service boundaries and data flow

`ingest-service` reads Binance and Coinbase trades (WebSocket streams by default, REST polling when disabled), folds them into one tick per symbol per second, captures order-book depth and Binance USD-M forced orders, and publishes to Kafka. `stream-processor` consumes those topics, archives ticks to MongoDB, writes candles, large prints, depth snapshots, and liquidations to ClickHouse, and publishes `candle_updated` events. `query-service` exposes tenant-scoped ClickHouse and MongoDB reads over REST and gRPC. `command-service` owns PostgreSQL writes for user-managed configuration and copilot state. `alert-service` consumes domain events, evaluates rules, runs background workers, and writes trigger history to PostgreSQL. `api-gateway` authenticates and routes client HTTP/SSE traffic.

Tenant identity comes from the verified gateway JWT in non-development use, and the gateway forwards it only alongside the shared internal token. Redis is used by the gateway rate limiter and by ingestion for dedupe, trade cursors, and coverage state. Notification implementations include SMTP email, Slack webhook, Telegram bot, and a generic webhook. Real-time candle and depth delivery is SSE; there is no WebSocket endpoint.

## Conventions

- Go: run `gofmt`; follow each module's existing package boundaries and `go.mod` replacement setup.
- Python: follow the service's `pyproject.toml`, Ruff, mypy, and async conventions.
- Frontend: TypeScript/React conventions in `frontend/`; use `npm run lint` and the existing Vitest setup when validation is requested.
- Keep tenant identity derived from a verified gateway JWT in non-development use and propagate it to every tenant-scoped store operation. Alert-service routes scope reads and writes to the forwarded tenant and have cross-tenant route tests; keep both properties when editing them.
- Keep credentials out of source control. Production settings use mounted secret files where supported; review `docs/deployment.md` because not all deployment secrets are wired uniformly.
- Preserve protobuf as the contract source and regenerate bindings with `make proto` after contract changes.
- Use structured logging through the shared packages. Avoid printing credentials or tokens.

## Scope and validation

Follow the user's request for tests and verification. If requested, run the narrowest relevant Make target first, then broader checks as needed. The project's test runner uses Docker and bind mounts. Do not commit unless explicitly requested.

## Documentation map

Start at `README.md`; the documentation index is `docs/README.md`. Current system behavior is described in `docs/architecture.md`, endpoints in `docs/api.md`, what already exists (check first for feature work) in `docs/capabilities.md`, setup and production paths in `docs/deployment.md`, security in `docs/security.md`, operations in `docs/operations.md`, development workflow in `docs/development.md`, and outstanding work in `docs/roadmap.md`. ADRs in `docs/adr/` are historical design records; annotate them when they no longer match current implementation rather than silently treating them as current behavior.
