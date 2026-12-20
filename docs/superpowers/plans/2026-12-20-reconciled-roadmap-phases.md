# Reconciled roadmap phases implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the real gaps left after reconciling the five phases proposed on December 20, 2026 with the code already in the repository.

**Architecture:** The repository already delivered most of the proposal: funding/open-interest ingestion with funding alerts (P-1), depth reads/SSE plus book-imbalance reporting (P-2), a correlation matrix endpoint and panel (P-3), and the scheduled market digest (P-5). This plan implements what is genuinely missing: a depth heatmap (P-2), correlation clusters and a watchlist concentration warning (P-3), a walk-forward optimizer (P-4, wholly missing), and real liquidation ingestion (P-1). P-5 needs no code.

**Tech Stack:** Go 1.27 (ingest-service, stream-processor, api-gateway), Python 3.11+ FastAPI/SQLAlchemy/Alembic (query-service, alert-service, command-service), React 19 + TypeScript + Vitest (frontend), ClickHouse, Kafka, PostgreSQL.

**Spec:** `docs/roadmap.md` planned phases, reconciled against `docs/API.md` and the delivered code.

## Global Constraints

- Tenant identity always comes from the gateway-forwarded identity; never from a request parameter.
- Internal services are reachable only through the gateway's internal token; every new gateway route needs a proxy test.
- New series reads join on aligned timestamps; missing legs suppress a signal instead of interpolating.
- Every phase is independently shippable, documented in the same commit, and committed on its own.
- Do not modify delivered features or the working tree's unrelated changes; no commit unless the phase is verified.

## Review Focus

- A depth heatmap can fold an empty book side into the wrong price bucket: an empty or crossed snapshot must be skipped, not drawn.
- Correlation clusters can drift with input order: cluster and member order must be deterministic for a fixed matrix.
- An optimizer that reports only the best combination hides overfitting: every result must keep its out-of-sample metrics and sample counts.
- A grid can explode: the combination cap must be enforced before any fetch or replay starts.
- A liquidation stream carries all symbols at once: an unknown or unsubscribed symbol must be stored, not silently dropped, and a malformed frame must not kill the stream.

---

## Phase P-2 gap: depth heatmap

### Task 1: DepthHeatmap component

**Files:**
- Create: `frontend/src/components/DepthHeatmap.tsx`
- Test: `frontend/src/components/DepthHeatmap.test.tsx`
- Modify: `frontend/src/components/DepthPanel.tsx`

**Interfaces:**
- Consumes: `DepthSnapshot` from `frontend/src/types` (`ts_ms`, `source`, `bids`/`asks` as `{price, size}[]`, `imbalance`).
- Produces: `export default function DepthHeatmap({ snapshots }: { snapshots: DepthSnapshot[] })` and exported bounds `HEATMAP_COLUMNS`, `HEATMAP_ROWS`.

- [ ] **Step 1: Write the failing test** covering: empty snapshots renders a no-data message; a bid-heavy snapshot colours its cell green and an ask-heavy one red; a larger resting size yields a larger intensity; more than `HEATMAP_COLUMNS` snapshots keep only the newest; an empty book side is skipped without crashing.
- [ ] **Step 2: Run `npx vitest run src/components/DepthHeatmap.test.tsx`** and confirm it fails because the component does not exist.
- [ ] **Step 3: Implement** the component: take the newest `HEATMAP_COLUMNS` snapshots, compute the min bid / max ask price across them, bucket prices into `HEATMAP_ROWS` rows, sum resting size per (row, column) and per side, and render an accessible grid (`aria-label` per cell with price bucket, side, and size) with intensity proportional to the largest cell.
- [ ] **Step 4: Run the test** and confirm it passes.
- [ ] **Step 5: Render `<DepthHeatmap snapshots={snapshots} />` in DepthPanel** under the ladder, and run `npx vitest run src/components/DepthHeatmap.test.tsx src/hooks/useDepthStream.test.ts`.
- [ ] **Step 6: Update `docs/API.md`** (the depth read's frontend note) and commit.

## Phase P-3 gap: correlation clusters and watchlist concentration

### Task 2: Clusters in the correlation matrix

**Files:**
- Modify: `services/query-service/app/domain/correlation.py`
- Modify: `services/query-service/app/api/schemas.py`
- Test: `services/query-service/tests/test_correlation.py`
- Modify: `frontend/src/types/index.ts`
- Modify: `frontend/src/components/CorrelationPanel.tsx`
- Test: `frontend/src/components/CorrelationPanel.test.tsx`

**Interfaces:**
- Consumes: the existing `CorrelationMatrix(symbols, pairs, relative_strength)` and `CorrelationPair(a, b, correlation, overlap)`.
- Produces: `CorrelationMatrix.clusters: tuple[tuple[str, ...], ...]`; `CorrelationClusterOut{symbols: list[str]}` in the API schema; `CorrelationSnapshot.clusters: string[][]` in the frontend types.

- [ ] **Step 1: Write the failing tests**: two strongly correlated symbols group together while an uncorrelated one stays apart; a null pair never joins two symbols; clusters are ordered by size then first symbol; a single symbol is its own cluster; the route serializes clusters.
- [ ] **Step 2: Run `python3 -m pytest tests/test_correlation.py -q`** in `services/query-service` and confirm failure.
- [ ] **Step 3: Implement** connected components over pairs with `correlation >= CLUSTER_THRESHOLD` (0.7), ordering members alphabetically and clusters by size descending then first member.
- [ ] **Step 4: Run the tests** and confirm they pass.
- [ ] **Step 5: Frontend**: type the field, render a cluster list in CorrelationPanel with a test that clusters render from a snapshot and are absent when the API sends none.
- [ ] **Step 6: Update `docs/API.md`** for the new response field and commit.

### Task 3: Watchlist concentration warning

**Files:**
- Modify: `frontend/src/pages/Watchlists.tsx`
- Test: `frontend/src/pages/Watchlists.test.tsx`

- [ ] **Step 1: Write the failing test**: when `getCorrelation` reports a pair above `CONCENTRATION_THRESHOLD` among watched symbols, the page shows a warning naming the pair; below it, no warning; a failed correlation call never breaks the watchlist.
- [ ] **Step 2: Run the test** and confirm failure.
- [ ] **Step 3: Implement** a single `getCorrelation` call for the watched symbols (using the page's existing interval), derive the strongest pair above the threshold, and render a dismissible-free warning card.
- [ ] **Step 4: Run the test** and confirm it passes, then commit.

## Phase P-4: walk-forward optimizer

### Task 4: Schema and store

**Files:**
- Create: `services/command-service/migrations/versions/<next>_optimization_runs.py`
- Modify: `services/alert-service/app/infra/db.py` (`OptimizationRunModel`)
- Create: `services/alert-service/app/infra/optimization_store.py`
- Test: `services/alert-service/tests/test_optimization_store_integration.py`

- [ ] **Step 1: Write the failing integration test** for create → claim → succeed, cancel wins over a late success, retry only a failed run, cross-tenant get is None, stale runs fail.
- [ ] **Step 2: Add the migration** `optimization_runs` (id, tenant_id, rule_id, base parameters snapshot, grid JSONB, split, status, combinations, completed, best JSONB, result JSONB, error, timestamps) and the SQLAlchemy model mirroring `BacktestRunModel`.
- [ ] **Step 3: Implement the store** by mirroring `backtest_store.py` with a `fail_stale_runs` lease like the worker's.
- [ ] **Step 4: Run the store tests** against PostgreSQL (Docker) and commit.

### Task 5: Optimizer domain

**Files:**
- Create: `services/alert-service/app/domain/optimizer.py`
- Test: `services/alert-service/tests/test_optimizer.py`

- [ ] **Step 1: Write the failing tests**: grid expansion produces the cartesian product with the base value always included; the combination cap raises before any replay; ranking sorts by out-of-sample score then in-sample; the overfit delta is in-sample minus out-of-sample; a combination with no triggers scores last instead of dividing by zero; walk-forward split assigns bars by open time, never by count.
- [ ] **Step 2: Implement** `expand_grid(base, grid, cap)`, `split_bars(from_ms, to_ms, fraction)`, `score(result)`, and `rank(rows)` as pure functions.
- [ ] **Step 3: Run the tests** and commit.

### Task 6: Worker

**Files:**
- Create: `services/alert-service/app/infra/optimization_worker.py`
- Modify: `services/alert-service/app/main.py`
- Test: `services/alert-service/tests/test_optimization_worker.py`

- [ ] **Step 1: Write the failing tests** using the backtest worker's fakes: a claimed run expands the grid, fetches the range once per split, replays every combination through `run_backtest`, persists the best and full result, and marks the run succeeded; a fetch failure marks it failed; an over-cap run fails without fetching; cancellation is not overwritten.
- [ ] **Step 2: Implement** the worker on the `BacktestWorker` pattern (poll interval, stale reconciliation, one claim per pass).
- [ ] **Step 3: Wire it in `main.py`, run the tests, and commit.**

### Task 7: Routes, gateway, and UI

**Files:**
- Modify: `services/alert-service/app/api/routes.py`, `services/alert-service/app/api/schemas.py`
- Modify: `services/api-gateway/internal/gateway/gateway.go`, `gateway_test.go`
- Modify: `frontend/src/api/client.ts`, `frontend/src/types/index.ts`, `frontend/src/pages/AlertRules.tsx`
- Test: `services/alert-service/tests/test_routes.py`, `frontend/src/pages/AlertRules.test.tsx`

- [ ] **Step 1: Write the failing route tests**: create requires `Idempotency-Key`, snapshots the rule, rejects an unknown grid field and an over-cap grid with 422, another tenant's run is 404, cancel/retry follow the backtest semantics.
- [ ] **Step 2: Implement** `POST /v1/alert-rules/{rule_id}/optimizations`, `GET /v1/optimizations`, `GET /v1/optimizations/{run_id}`, cancel and retry, plus gateway proxying and its test.
- [ ] **Step 3: Frontend**: client methods and types, an Optimize panel on Alert Rules with a train fraction selector, ranked table (in-sample vs out-of-sample, overfit delta), and an apply action that only prefills the editor. Add the page test.
- [ ] **Step 4: Update `docs/API.md`** and commit.

## Phase P-1 gap: liquidation ingestion

### Task 8: Ingest the forced-order stream

**Files:**
- Create: `services/ingest-service/internal/source/binance_force_order.go`
- Test: `services/ingest-service/internal/source/binance_force_order_test.go`
- Create: `services/ingest-service/internal/pipeline/liquidation_runner.go`
- Test: `services/ingest-service/internal/pipeline/liquidation_runner_test.go`
- Modify: `services/ingest-service/cmd/ingest/main.go`
- Modify: `services/stream-processor/internal/etl/` (handler + ClickHouse store)
- Test: `services/stream-processor/internal/etl/liquidations_test.go`

**Interfaces:**
- Produces: `Liquidation{Symbol, Source, Price, Size, Side string, TsMillis int64}` on the new `market.liquidations.raw` topic; the processor writes the ClickHouse `liquidations` table.

- [ ] **Step 1: Write the failing Go tests**: a `forceOrder` frame parses into a Liquidation with symbol, side (`long`/`short` from the order side), price, size, and time; a malformed frame is discarded without stopping the stream; the runner publishes every valid record and survives a publish failure.
- [ ] **Step 2: Implement** the `!forceOrder@arr` stream (all-market, no symbol subscription) following `binance_depth.go`'s reconnect loop, plus a runner modelled on `DepthRunner`.
- [ ] **Step 3: Add the stream processor handler and ClickHouse table** (tenant, symbol, ts, price, size, side, source) with a `ReplacingMergeTree` or plain `MergeTree`, tested against a fake store.
- [ ] **Step 4: Wire the topic through `main.go` and the Compose/env configuration, run `go test ./...` in both modules, and commit.**

### Task 9: Serve and show liquidations

**Files:**
- Modify: `services/query-service/app/infra/clickhouse_repo.py`, `app/domain/service.py`, `app/api/routes.py`, `app/api/schemas.py`
- Modify: `services/api-gateway/internal/gateway/gateway.go` (+ test)
- Modify: `frontend/src/api/client.ts`, `frontend/src/types/index.ts`, `frontend/src/pages/MarketData.tsx`
- Test: `services/query-service/tests/` route and domain tests, `frontend/src/pages/MarketData.test.tsx`

- [ ] **Step 1: Write the failing tests**: tenant-scoped read returns newest-first rows with a limit cap; another tenant's rows never appear; the gateway proxies with the tenant header and internal token.
- [ ] **Step 2: Implement `GET /v1/liquidations?symbol=&limit=`** and the ClickHouse read, then the gateway proxy.
- [ ] **Step 3: Add a liquidation tape/marker panel** to Market Data with a page test.
- [ ] **Step 4: Document the route in `docs/API.md` and the topic/table in `docs/architecture.md`, then run the query-service, gateway, and frontend tests and commit.**

## Phase P-5: no code

- [ ] Reconcile `docs/roadmap.md` with delivered work and record the delivered phases in `docs/archive/roadmap-history.md` per the repository convention.

## Verification

- `go test ./...` in `services/ingest-service`, `services/stream-processor`, `services/api-gateway`.
- `python3 -m pytest` in `services/query-service` and `services/alert-service` (integration tests need PostgreSQL from `docker-compose.tests.yml`).
- `npm test` and `npm run lint` in `frontend`.

## Delivered (December 20, 2026)

Reconciled before implementation: funding/open-interest ingestion with funding alerts, the correlation matrix, depth reads with the book-imbalance report, and the market digest already existed.

- **P-2 gap:** `DepthHeatmap` in the depth panel, with bounds and skipped-book tests (`f68987c`).
- **P-3 gap:** correlation clusters in the API and panel, plus the watchlist concentration warning (`bb41e17`).
- **P-4:** walk-forward optimizer end to end: migration `0024_optimization_runs`, store, worker, routes, gateway, Alert Rules panel (`2a79eb0`).
- **P-1 gap:** Binance forced-order ingestion through `market.liquidations.raw` to the `liquidations` table and `GET /v1/liquidations`, with the Market Data tape (`d5b1bea`).
- **P-5:** no code; the digest already existed.

Still open (kept on the roadmap): liquidation-based and book-imbalance-based alert comparators.

