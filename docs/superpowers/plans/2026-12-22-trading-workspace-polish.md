# Trading workspace polish (P16–P20) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Connect the existing alert, screener, and paper-trading surfaces with five independently shippable features (phases P16–P20).

**Architecture:** Each phase extends the service that already owns its data: stream-processor publishes large prints as domain events (P16), alert-service ranks derivatives samples (P17) and serves paper-portfolio comparison (P18), alert-rule preview (P19), and fills-by-symbol (P20). Frontend panels are added to Screener, Strategy Lab, Alert Rules, and Market Data.

**Tech Stack:** Go (ingest/processor/gateway), Python/FastAPI/SQLAlchemy (alert, command, query services), React/TypeScript/Vitest frontend, ClickHouse, PostgreSQL, Kafka.

**Spec:** `docs/superpowers/specs/2026-12-22-trading-workspace-polish-design.md`

## Global Constraints

- Tenant identity from the verified gateway JWT; every tenant-owned store read/write is tenant-scoped with a cross-tenant test.
- Routes documented in `docs/api.md` + gateway routing table; capability inventory updated on delivery; roadmap status Planned → In progress → Delivered.
- Migrations via command-service Alembic (`make migrate-new`).
- No live order execution, no WebSocket transport, no new market data sources.
- One commit per phase after implementation, tests, bug fixes, and docs.
- Never claim a test passed unless it was run.

## Review Focus

- Large-print events redelivered by Kafka must not double-count in the rolling window (idempotence by print identity).
- A funding ranking with no samples must return an empty list, not an error, and never leak another tenant's context.
- Comparing portfolios must reject ids the tenant does not own, not silently skip them.
- A preview of an invalid or composite rule must return a bounded 4xx, not crash the builder.
- Paper-fill markers must align to candles like print markers: keep the forming bar, drop out-of-window fills.

---

### Task 1 (P16): Large-print alert comparators

**Files:**
- Modify: `services/stream-processor/internal/...` (publish `large_print_updated` after `SaveLargePrints`)
- Modify: `services/alert-service/app/...` (history window, comparator family, engine wiring)
- Modify: `services/command-service` (migration for `large_print_history`; comparator validation)
- Modify: `frontend/src/pages/AlertRules.tsx`, `frontend/src/types/index.ts`
- Test: stream-processor domain event test; alert-service engine/route/cross-tenant tests; command-service validation test.

**Interfaces:**
- Produces: `LARGE_PRINT_UPDATED` event type; `large_print_above` / `large_print_below` comparator values; net-notional window semantics (buy positive, sell negative).

- [ ] Step 1: Write the failing alert-engine test on a synthetic large-print feed; run it and see it fail.
- [ ] Step 2: Publish the event from stream-processor (idempotent by print identity); unit test.
- [ ] Step 3: Implement the bounded window + comparator evaluation + history mirror; make the test pass.
- [ ] Step 4: Add the migration, route/validation tests (cross-tenant included), and frontend comparator option.
- [ ] Step 5: Run the narrowest suites (`make test-python`, Go processor tests, frontend Vitest for touched files), fix failures.
- [ ] Step 6: Update `docs/api.md`, `docs/capabilities.md`, roadmap status; commit.

### Task 2 (P17): Funding arbitrage screener

**Files:**
- Modify: `services/alert-service/app/api/routes.py`, domain/derivatives or a new ranking module, `services/api-gateway/internal/gateway/gateway.go`
- Modify: `frontend/src/pages/Screener.tsx`, `frontend/src/api/client.ts`, `frontend/src/types/index.ts`
- Test: ranking unit test (ordering, empty samples, ties), route test with tenant required, gateway route test if patterns are tested, frontend Vitest.

**Interfaces:**
- Produces: `GET /v1/funding-arbitrage` → ranked rows `{symbol, funding_rate, annualized_funding_pct, open_interest, long_short_ratio, mark_price, ts_ms}`; rank by descending absolute annualized funding, then symbol.

- [ ] Step 1: Write the failing pure-ranking test; run it.
- [ ] Step 2: Implement the ranking over the newest sample per symbol; pass the test.
- [ ] Step 3: Add the route + gateway proxy + route tests.
- [ ] Step 4: Add the Screener panel and its Vitest.
- [ ] Step 5: Run suites, fix, update docs, commit.

### Task 3 (P18): Multi-portfolio comparison

**Files:**
- Modify: `services/alert-service/app/infra/paper_store.py`, `app/api/routes.py`, `services/api-gateway/internal/gateway/gateway.go`
- Modify: `frontend/src/pages/StrategyLab.tsx`, `frontend/src/api/client.ts`, `frontend/src/types/index.ts`
- Test: analytics reuse (equity curve + summary per id), tenant rejection test, frontend Vitest.

**Interfaces:**
- Produces: `GET /v1/paper-portfolios/comparison?ids=a,b,c` → per portfolio `{id, name?, symbol, initial_equity, equity, return_pct, max_drawdown_pct, win_rate, sharpe, equity_curve}` ranked by return; unknown or foreign ids rejected with 404.

- [ ] Step 1: Write the failing route test (two portfolios ranked; foreign id rejected).
- [ ] Step 2: Implement the comparison read reusing the analytics function.
- [ ] Step 3: Gateway route + frontend panel with multi-select and ranking table; Vitest.
- [ ] Step 4: Run suites, fix, update docs, commit.

### Task 4 (P19): Alert dry-run preview

**Files:**
- Modify: `services/alert-service/app/api/routes.py`, backtest/evaluation module
- Modify: `services/api-gateway/internal/gateway/gateway.go`
- Modify: `frontend/src/pages/AlertRules.tsx`, `frontend/src/api/client.ts`, `frontend/src/types/index.ts`
- Test: preview route over a fixed candle fixture (flat rule and composite), invalid payload 4xx, tenant required, frontend Vitest.

**Interfaces:**
- Produces: `POST /v1/alert-rules/preview` with the normal rule fields → `{triggers: [{open_time_ms, value}], evaluated: int}`; no persistence; bounded candle window.

- [ ] Step 1: Write the failing preview route test; run it.
- [ ] Step 2: Implement the preview by reusing the backtest evaluator over a bounded candle read.
- [ ] Step 3: Gateway route + builder preview UI + Vitest.
- [ ] Step 4: Run suites, fix, update docs, commit.

### Task 5 (P20): Paper fills on the chart

**Files:**
- Modify: `services/alert-service/app/infra/paper_store.py`, `app/api/routes.py`, `services/api-gateway/internal/gateway/gateway.go`
- Modify: `frontend/src/pages/MarketData.tsx`, `frontend/src/components/CandleChart.tsx`, `frontend/src/api/client.ts`, `frontend/src/types/index.ts`
- Test: fills-by-symbol store test (across portfolios, tenant isolation, limit), route test, frontend alignment test + Vitest.

**Interfaces:**
- Produces: `GET /v1/paper-fills?symbol=&limit=` → `{fills: [{portfolio_id, side, price, size, notional, fill_time_ms}]}` newest last; frontend reuses the print-marker alignment approach.

- [ ] Step 1: Write the failing store/route test (two portfolios, another tenant's fill excluded).
- [ ] Step 2: Implement the read and route; pass.
- [ ] Step 3: Gateway route + chart overlay toggle + Vitest.
- [ ] Step 4: Run suites, fix, update docs, commit.
