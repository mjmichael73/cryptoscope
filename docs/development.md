# Development

How to run the stack, change code, and validate a change. Deployment details live in [deployment](deployment.md).

## Prerequisites

Docker Engine and Docker Compose v2. `make up-all` and the host frontend targets also require Node.js and npm. `.env.example` lists the environment values Compose needs; copy it to `.env` first. Choose the stack in [deployment](deployment.md): `make up` needs the shared PostgreSQL, `make up-local` is self-contained.

## Start the application

```sh
make up        # apply PostgreSQL migrations, start the stack, seed demo data
make ps
make logs
```

Open `http://localhost:5173`; the gateway is at `http://localhost:8080`. Keycloak is at `http://localhost:8081` for local sign-in. Use `make down` with care: it deletes Compose volumes and local data.

For Vite hot reload, run `make up-all`; it starts the backend and then runs `npm run dev` from `frontend/`. Alternatively, `make frontend-dev` starts Vite when the backend is already running.

## Repository map

- `proto/cryptoscope/v1/`: protobuf source contracts (`common.proto`, `query.proto`, `command.proto`).
- `services/`: three Go services (`ingest-service`, `stream-processor`, `api-gateway`) and three Python services (`query-service`, `command-service`, `alert-service`).
- `libs/go/`, `libs/python/`: shared modules.
- `frontend/`: React/TypeScript application and Vite config.
- `services/command-service/migrations/`: command-service Alembic migrations.
- `deploy/`: Kubernetes, Keycloak, and observability configuration.
- `docs/`: this documentation set (see [docs/README.md](README.md)).
- `scripts/`: bootstrap (demo seed), backup, and restore scripts.
- `tools/loadtest/`: the Go load-test harness.
- `tests/`: cross-cutting tests such as the Kubernetes config drift guard.

## Common changes

For gRPC contract edits, update `.proto` files and run `make proto`. For command database schema changes, add an Alembic migration with `make migrate-new msg="description"`, review it, then apply with `make migrate`. Use service-specific Make targets for tests and lint; see below.

## Local API identity

The gateway's local `DEV_MODE=true` bypasses JWT checks; Compose also sets `CRYPTOSCOPE_ENV=development`, because the gateway rejects the bypass under any other environment label, including an unset one. Direct calls can supply `X-Tenant-Id`; the frontend development proxy supplies the fixed seeded demo UUID (`11111111-2222-3333-4444-555555555555`). The gateway's own fallback string (`demo-tenant`) differs from that UUID, so use the seeded proxy/header value for command-service writes backed by PostgreSQL and for alert-service reads and mutations, which reject a non-UUID tenant identity with `401`.

Never copy development credentials or auth bypass settings into an externally reachable environment. Review [security](security.md) and [roadmap](roadmap.md) before changing tenant-sensitive code.

## Commands

The Makefile is the source of truth for available commands. `make help` lists targets. The demo seed command is `make seed` (there is no `make bootstrap` target).

### Full stack

| Command | Effect |
| --- | --- |
| `make up` | Migrate, then start the stack with `docker-compose.yml` (shared PostgreSQL), and seed |
| `make up-local` | Migrate, then start the self-contained stack with `docker-compose.local.yml` (bundled PostgreSQL), and seed |
| `make up-all` | Start backend containers and run Vite on the host |
| `make down` / `make down-local` | Stop the stack and remove volumes |
| `make ps`, `make logs`, `make restart svc=<service>` | Inspect or restart services |
| `make seed` | Seed the demo watchlist and alert rule via the gateway |
| `make migrate` / `make migrate-new msg="..."` | Apply or create command-service Alembic migrations |
| `make proto` | Regenerate Go and Python protobuf bindings |
| `make frontend` / `make frontend-dev` | Build or serve the frontend |
| `make loadtest LOADTEST_ARGS="..."` | Run the HTTP/SSE load test |
| `make backup` / `make restore` | Back up or restore the data stores |
| `make k8s-build`, `make k8s-deploy`, `make k8s-status` | Build images or operate the Kustomize deployment |
| `make swarm-secrets`, `make swarm-deploy`, `make swarm-remove` | Prepare and operate the Swarm stack |

## Testing and static checks

The project defines test and lint runners in `docker-compose.tests.yml`; Make targets are the supported shortcuts. Docker Compose v2 is required. Services use bind-mounted source for most test commands. Python test images install their service dependencies at build/start time as configured in Compose.

```sh
make test                 # Go, Python, and frontend suites
make test-go              # all Go service modules and Go shared libraries
make test-python          # all Python services and shared Python package
make test-frontend        # Vitest suite
make lint                 # Go, Python, and frontend checks
```

Focused targets include `make test-ingest`, `make test-processor`, `make test-gateway`, `make test-command`, `make test-query`, `make test-alert`, `make test-libs-go`, and `make test-libs-python`; lint has `make lint-go`, `make lint-python`, and `make lint-frontend`.

`make test` and `make lint` are the required gate for every change. GitHub Actions (`.github/workflows/ci.yaml`) also runs Go formatting/`go vet`, Ruff, Go and Python tests, and Docker image builds on pushes and pull requests to `main`.

### Integration tests

Tests that need a live datastore carry the `integration` marker and are deselected from the default run (`addopts` in the service's `pyproject.toml`). They also skip themselves when nothing is listening, so a stray run reports skips rather than failures.

```sh
make test-query-integration   # query-service tests against a real ClickHouse
```

The target runs through the `test-query-integration` service in `docker-compose.tests.yml`, which starts the `clickhouse-test` container, waits for its health check, and runs only the marked tests against the `cryptoscope_screener_test` database. That database is separate from the dev stack's, and the suite creates its own `candles` table, so it can run alongside a local stack. Run these when a change touches ClickHouse SQL, such as the screener scan.

### Test conventions

- Go tests live beside packages and use table-driven cases where they clarify parsing or enum behavior.
- Python tests live in each service's `tests/` directory and use pytest with asyncio mode from `pyproject.toml`.
- Frontend tests use Vitest and Testing Library patterns already present in `frontend/src`.
- Prefer in-memory fakes for Go interfaces and assert tenant isolation at service/API boundaries.
- For authorization changes, include both same-tenant success and cross-tenant denial cases.
- For stream and retry changes, cover reconnect, replay, duplicate delivery, and failure recovery.

## Workflow and conventions

1. Inspect the service boundary, current tests, and related documentation before editing. Check [capabilities](capabilities.md) before building a feature, and [api.md](api.md) before changing a route.
2. Make the smallest coherent change and update protobuf bindings if the contract changed (`make proto`).
3. Run the narrowest relevant test or lint target, then broader checks when the change crosses service boundaries.
4. Report commands run and any checks that could not be completed. Do not claim runtime behavior from static inspection alone.
5. Commit only when explicitly requested.

Language conventions:

- **Go**: format with `gofmt`; keep service internals in their existing module/package structure and follow the `go.mod` replacement setup.
- **Python**: use the service `app` package layout, Ruff formatting/lint rules, type annotations, and async patterns.
- **Frontend**: follow the TypeScript/React patterns in `frontend/src`; preserve accessible labels and keyboard behavior.
- Keep tenant identity explicit in every tenant-scoped operation. Cross-tenant denial belongs in tests.
- Keep API contracts in protobuf where the services communicate through gRPC.
- Use shared logging/config/tracing packages when appropriate. Never log secrets or bearer tokens.

Do not commit generated secrets, credentials, local data, or build output.

## Commit conventions

The repository's contributor notes request concise lowercase commit messages without trailing punctuation. Preserve repository history and author configuration; do not backdate commits unless the user explicitly asks.
