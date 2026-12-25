# Cool features P51–P55 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship five independently committable workspace features (P51–P55) on the existing Cryptoscope services.

**Architecture:** Each phase adds a pure domain module, a service route with Pydantic schemas, an explicit gateway proxy entry, frontend API client/types/UI, focused backend + frontend tests, docs updates, and one commit.

**Tech Stack:** Python/FastAPI + Pydantic + pytest, Go api-gateway, React/TypeScript + Vitest, PostgreSQL Alembic migrations, ClickHouse via query-service repository.

**Spec:** `docs/superpowers/specs/2026-12-25-cool-features-p51-p55-design.md`

## Global Constraints

- Tenant identity from gateway-verified JWT only; every tenant-scoped store and route enforces it.
- All new gateway routes proxied in `services/api-gateway/internal/gateway/gateway.go` and listed in `docs/api.md`.
- Bounded symbol/row/window limits on every read and write.
- Every phase updates `docs/api.md`, `docs/capabilities.md`, `docs/roadmap.md` (row to `Delivered` + condensed milestone) and commits as `feat(<area>): ... (P5x)`.
- Do not rebuild existing capabilities listed in `docs/capabilities.md`.

## Review Focus

- Missing candle data for a stressed holding must be reported in `missing_symbols`, never valued at zero (P51 test: absent symbol in repo).
- Trigger markers must never expose another tenant's triggers, even when the symbol matches (P52 test: foreign tenant trigger excluded).
- Dashboard layout names must be unique per tenant but reusable across tenants (P53 test: same name in two tenants).
- Alert rule import must reject invalid comparator payloads and skip duplicate rule names idempotently (P54 test: invalid rule 422, duplicate name skipped on rerun).
- Zero-fill portfolios and fills with zero `market_price` must not divide by zero in execution quality (P55 test: empty fills and zero market price).

---

### Task 1: P51 Portfolio stress-test simulator

**Files:**
- Create: `services/query-service/app/domain/portfolio_stress.py`
- Modify: `services/query-service/app/domain/service.py`, `services/query-service/app/api/schemas.py`, `services/query-service/app/api/routes.py`, `services/api-gateway/internal/gateway/gateway.go`, `frontend/src/api/client.ts`, `frontend/src/types/index.ts`, `frontend/src/pages/Portfolio.tsx`, `docs/api.md`, `docs/capabilities.md`, `docs/roadmap.md`
- Create test: `services/query-service/tests/test_portfolio_stress.py`
- Modify test: `frontend/src/pages/Portfolio.test.tsx`

**Interfaces:**
- Consumes: `portfolio.Holding`, `self._repo.latest_candles(tenant_id, symbols, interval)` from `domain/service.py`.
- Produces: `POST /v1/portfolio-stress` → `StressReport`; `client.stressPortfolio(positions, options)`.

- [ ] **Step 1:** Implement pure domain `build_stress(...)` returning stressed values, PnL, before/after weights, and ranked contributors, plus service method, schemas, route, gateway proxy, frontend client/types/panel.
- [ ] **Step 2:** Write pytest tests (normal shock, per-symbol shocks, missing symbol, bounds, tenant scoping) and Vitest test for the panel.
- [ ] **Step 3:** Run `pytest services/query-service/tests/test_portfolio_stress.py -q` and `npm --prefix frontend test -- --run src/pages/Portfolio.test.tsx`; fix any failures.
- [ ] **Step 4:** Update `docs/api.md`, `docs/capabilities.md`, `docs/roadmap.md` (P51 Delivered + condensed milestone).
- [ ] **Step 5:** `git add` phase files and commit `feat(portfolio): add stress-test simulator (P51)`.

### Task 2: P52 Alert trigger markers on the chart

**Files:**
- Create: `services/alert-service/app/domain/trigger_markers.py`, `frontend/src/components/TriggerMarkersOverlay.tsx`, `frontend/src/components/TriggerMarkersOverlay.test.tsx`
- Modify: `services/alert-service/app/api/routes.py`, `services/alert-service/app/api/schemas.py`, `services/api-gateway/internal/gateway/gateway.go`, `frontend/src/api/client.ts`, `frontend/src/types/index.ts`, `frontend/src/pages/MarketData.tsx`, `frontend/src/pages/MarketData.test.tsx`, docs as above
- Create test: `services/alert-service/tests/test_trigger_markers.py`

**Interfaces:**
- Consumes: alert-service trigger store/view used by `GET /v1/triggers`.
- Produces: `GET /v1/trigger-markers` → `TriggerMarkerReport`; `client.listTriggerMarkers(...)`.

- [ ] **Step 1:** Implement tenant-scoped bounded marker query, schemas, route, gateway proxy, frontend client/types/overlay with off-by-default toggle.
- [ ] **Step 2:** Write pytest (tenant isolation, window/limit bounds, ordering) and Vitest (toggle behavior, markers rendered).
- [ ] **Step 3:** Run both targeted suites; fix failures.
- [ ] **Step 4:** Update docs (P52 Delivered + milestone).
- [ ] **Step 5:** Commit `feat(chart): add alert trigger markers (P52)`.

### Task 3: P53 Saved dashboard layouts

**Files:**
- Create: `services/command-service/migrations/versions/0037_dashboard_layouts.py` (next free revision), `services/command-service/app/domain/dashboards.py`, `services/command-service/tests/test_dashboards.py`, `frontend/src/components/DashboardLayoutControls.tsx`, `frontend/src/components/DashboardLayoutControls.test.tsx`
- Modify: command-service models/schemas/routes/service as needed, gateway, frontend client/types/Dashboard.tsx/Dashboard.test.tsx, docs
- Create test: `services/command-service/tests/test_dashboards.py`

**Interfaces:**
- Produces: `GET/POST /v1/dashboards`, `GET/PATCH/DELETE /v1/dashboards/{id}`; `client.listDashboards/createDashboard/updateDashboard/deleteDashboard`.

- [ ] **Step 1:** Add migration, tenant-owned model/store, validation, routes, gateway proxy, frontend controls.
- [ ] **Step 2:** Write pytest (CRUD, tenant isolation, unique name per tenant, validation) and Vitest (save/load/delete).
- [ ] **Step 3:** Run both targeted suites; fix failures.
- [ ] **Step 4:** Update docs (P53 Delivered + milestone).
- [ ] **Step 5:** Commit `feat(dashboard): add saved dashboard layouts (P53)`.

### Task 4: P54 Alert rule import

**Files:**
- Modify: `services/command-service/app/api/routes.py`, `services/command-service/app/api/schemas.py`, command-service rule domain as needed, gateway, frontend `client.ts`, `types/index.ts`, `AlertRules.tsx`, `AlertRules.test.tsx`, docs
- Create test: `services/command-service/tests/test_alert_rule_import.py`

**Interfaces:**
- Consumes: existing alert rule validation and store.
- Produces: `POST /v1/alert-rules/import` → `{created, skipped, ids}`; `client.importAlertRules(rules)`.

- [ ] **Step 1:** Implement bounded import reusing existing rule validation, tenant-scoped name dedupe, gateway proxy, frontend import form.
- [ ] **Step 2:** Write pytest (valid import, invalid comparator rejection, duplicate skip/idempotency, 25-rule cap, tenant isolation) and Vitest (form submit/result).
- [ ] **Step 3:** Run both targeted suites; fix failures.
- [ ] **Step 4:** Update docs (P54 Delivered + milestone).
- [ ] **Step 5:** Commit `feat(alerts): add alert rule import (P54)`.

### Task 5: P55 Paper execution quality scorecard

**Files:**
- Create: `services/alert-service/app/domain/execution_quality.py`, `frontend/src/components/ExecutionQualityPanel.tsx`, `frontend/src/components/ExecutionQualityPanel.test.tsx`
- Modify: alert-service routes/schemas, gateway, frontend client/types/StrategyLab.tsx/StrategyLab.test.tsx, docs
- Create test: `services/alert-service/tests/test_execution_quality.py`

**Interfaces:**
- Consumes: `paper_fills` rows from alert-service DB (price, market_price, fee, side, quantity, fill_time_ms).
- Produces: `GET /v1/paper-portfolios/{id}/execution-quality` → `ExecutionQualityReport`; `client.getExecutionQuality(id)`.

- [ ] **Step 1:** Implement pure domain scorecard, tenant-scoped route/schema, gateway proxy, frontend client/types/panel.
- [ ] **Step 2:** Write pytest (slippage/fee math, empty fills, zero market price, tenant isolation) and Vitest (panel rendering).
- [ ] **Step 3:** Run both targeted suites; fix failures.
- [ ] **Step 4:** Update docs (P55 Delivered + milestone).
- [ ] **Step 5:** Commit `feat(paper): add execution quality scorecard (P55)`.
