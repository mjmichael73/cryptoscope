# Design: five new workspace features (P51–P55)

Date: 2026-12-25
Status: approved

## Intent

Add five distinct, useful features to Cryptoscope on top of what already ships (see `docs/capabilities.md`), keeping the established phase cadence: one independent phase at a time, in order, each with implementation, tests, bug fixes, docs, and its own commit.

## Goals and non-goals

- Goals: forward-looking portfolio stress testing, alert trigger context on the chart, reusable dashboard layouts, portable alert-rule configs, and paper execution cost quality.
- Non-goals: live order execution, FX conversion, client WebSockets, and rebuilding existing analytics (`portfolio-risk`, `position-sizing`, `paper-portfolios/{id}/analytics`, `chart-workspaces`, `watchlists/import`, `paper-fills`, `alert-rules/export`, `triggers`).
- Anti-goals: unbounded fan-out queries, cross-tenant reads/writes, and silent schema drift without migrations or docs updates.

## Constraints

- Tenant identity always comes from the verified gateway JWT (or dev bypass only in development); tenant scoping is mandatory in every store and route.
- Every new route is proxied explicitly in `services/api-gateway/internal/gateway/gateway.go` and documented in `docs/api.md`.
- Bounded inputs and outputs (symbol counts, row limits, time windows) everywhere.
- Migrations in `services/command-service/migrations/versions/` follow the existing sequential numbering.
- Frontend uses the existing `client` object in `frontend/src/api/client.ts`, types in `frontend/src/types/index.ts`, and Vitest/React Testing Library conventions.

## Approaches considered

1. **Per-phase vertical slices (chosen).** Each phase adds a pure domain module, service route + schemas, gateway route, frontend client/types/panel, and focused tests. Matches P46–P50, keeps each commit reviewable, and isolates failures.
2. **Single bundled release.** One commit for all five features. Rejected: breaks the roadmap's "independently shippable, own tests/docs/commit" convention and makes bug fixing opaque.
3. **Backend-only endpoints.** Skip frontend panels. Rejected: all five features are user-facing workspace improvements; UI is part of the definition of done.

## Phase designs

### P51 — Portfolio stress-test simulator

- `POST /v1/portfolio-stress` in query-service, stateless and tenant-scoped.
- Input: `positions` (same holding shape as `/v1/portfolio-risk`), optional `benchmark` with `benchmark_shock_pct`, or explicit `shocks` (symbol → percent), and `interval` (default `1h`).
- Pure domain module computes each position's shocked price from the latest stored close, signed market value before/after, total PnL and percent, before/after weights, and top contributors sorted by absolute PnL; reports `missing_symbols` rather than valuing unknown symbols at zero.
- Rejects unbounded position/shock counts, empty positions, and negative or absurd shocks.
- Frontend: stress panel on the Portfolio page with a benchmark shock input and ranked impact table.

### P52 — Alert trigger markers on the chart

- `GET /v1/trigger-markers?symbol=&from_ms=&to_ms=&limit=` in alert-service, tenant-scoped and bounded (max 200 markers).
- Reads the tenant's trigger history filtered by symbol and window; returns time, price, rule id/name, condition, and side where available.
- Frontend: client method + types + a chart overlay component drawing trigger markers, behind a "Alert triggers" toggle that defaults off (same pattern as P20 paper fills).

### P53 — Saved dashboard layouts

- New Alembic migration for `dashboard_layouts` (id, tenant_id, name, widgets JSONB, symbol, interval, timestamps; unique per tenant + name).
- Command-service routes `GET/POST /v1/dashboards`, `GET/PATCH/DELETE /v1/dashboards/{id}` with tenant ownership checks, name/widget validation, and idempotent create.
- Frontend: client methods + types + save/load/delete controls on the Dashboard page that apply a saved layout's symbol/interval/widget selection.

### P54 — Alert rule import

- `POST /v1/alert-rules/import` in command-service: accepts a JSON array of rule payloads (or `{rules: [...]}` matching the `/v1/alert-rules/export` JSON shape), bounded to 25 rules per call.
- Reuses the existing rule validation and creation path; deduplicates by name within the tenant (reporting `created` and `skipped` counts) and stays idempotent under retries.
- Frontend: import form on the Alert Rules page parsing pasted JSON and showing the created/skipped result.

### P55 — Paper execution quality scorecard

- `GET /v1/paper-portfolios/{id}/execution-quality` in alert-service, tenant-scoped, reading `paper_fills` plus portfolio cost settings.
- Pure domain module derives per-fill and aggregate slippage bps (`(price - market_price) / market_price` adjusted for side), fee bps, total cost drag, buy/sell averages, and a bounded quality grade/threshold; no intrabar simulation.
- Frontend: scorecard panel in Strategy Lab with a fill-quality table.

## Order and per-phase checklist

Phases run strictly P51 → P52 → P53 → P54 → P55. For each phase:

1. Implement backend + gateway + frontend.
2. Write focused backend and frontend tests and run them.
3. Fix any bugs surfaced by tests or checks.
4. Update `docs/api.md`, `docs/capabilities.md`, and `docs/roadmap.md` (row to `Delivered` + condensed milestone).
5. Commit with a descriptive message (`feat(<area>): ... (P5x)`).

## What is left to the builder

Concrete field names, bounds, and UI placement follow each service's existing conventions and are finalized as each phase is implemented.
