# Cool features P96–P100 — market intelligence, planning & navigation

Date: 2027-01-01
Status: Approved by the requester's standing instruction to propose five features, add them to `docs/roadmap.md` as phases, and implement them in order with tests, docs, and one commit per phase.

## Intent

The platform already ships P1–P95, so most classic analytics studies and workspace
lifecycle/export features exist. This batch adds five user-visible capabilities that
are genuinely absent, each independently shippable, tested, documented, and committed:

1. **P96 — Market Sentiment & Fear/Greed index.** A composite 0–100 sentiment read
   built only from stored candles (and their taker-buy volume), with component scores
   and a short history, surfaced as a Dashboard card.
2. **P97 — DCA & Lump-Sum simulator.** A stateless calculator comparing periodic
   dollar-cost averaging against investing the same total as one lump sum, including
   fees, an equity curve, and contribution records.
3. **P98 — Market Map treemap.** A squarified treemap of tracked symbols sized by
   volume and colored by change, rendered on the Dashboard from the existing
   `/v1/volume-leaders` read (no new backend contract).
4. **P99 — Copilot usage & cost analytics.** A tenant-scoped read over the existing
   `llm_usage` daily ledger (currently write-only) with totals, a daily series, and
   the configured budgets, rendered in the Copilot page.
5. **P100 — Command palette.** A global Cmd/Ctrl+K palette with fuzzy search over
   pages, symbols, and the tenant's existing watchlists/rules/portfolios/strategies,
   plus quick navigation actions.

## Recon findings that shape the design

- `docs/capabilities.md` and the route tables were checked first. There is no
  sentiment/fear-greed, DCA, treemap/market-map, usage-read, or command-palette
  capability. "Journal" already means chart notes + journal insights, so none of the
  new features use that name.
- Query-service analytics follow a fixed pattern: a pure module in
  `app/domain/<name>.py`, a `QueryService` method that loads candles through the
  repository and validates bounds, a FastAPI route + Pydantic schema in
  `app/api/`, an explicit gateway registration in `api-gateway/internal/gateway/gateway.go`,
  a typed client method in `frontend/src/api/client.ts`, and a panel/card component.
- The gateway registers every `/v1` route explicitly. Query reads use
  `proxyToQuery`; command writes/reads use `proxyToCommand`.
- Alert-rule **reads** (`GET /v1/alert-rules/*`) are proxied to alert-service while
  alert-rule **writes** go to command-service. Alert rules are immutable after
  creation — `PATCH /alert-rules/{id}` only changes status/snooze and the Alert Rules
  page has no edit action. A rule "version history" would therefore only capture
  create/delete/duplicate and was dropped from this batch. The existing `llm_usage`
  ledger (migration `0019_copilot_drafts.py`, `LlmUsage` model,
  `record_llm_usage`) is metered on every copilot turn but has no read endpoint or UI,
  making usage analytics the higher-value command-service addition.
- Test loops verified on this host before starting:
  - query-service: `docker compose -f docker-compose.tests.yml run --rm test-query pytest <file> -q`
  - command-service: same with `test-command`
  - frontend: `cd frontend && npx vitest run <file>` (the root-owned
    `node_modules/.vite-temp` was removed; the parent dir is user-writable)
  - gateway: native `go test ./...` / `go build ./...` in `services/api-gateway`.

## Approaches considered

### Batch composition

- **Analytics-heavy (three new query studies + two CRUD features).** Rejected: the
  analytics surface is already the deepest part of the product (50+ studies), and
  another indicator would be hard to distinguish.
- **Workflow/CRUD-heavy (five lifecycle endpoints like P86–P95).** Rejected: the last
  several batches already covered rename/duplicate/delete/export/import/bulk actions
  for every workspace object; more of the same is not "cool".
- **Chosen mix: two decision-support calculators/reads, one signature visualization,
  one usage/ops read, and one cross-app navigation feature.** This spans query-service,
  command-service, the gateway, and the React app, and every item is visible in the UI.

### Sentiment construction

- *External sentiment API (social/news).* Rejected: no credentials or data source in
  the platform, and it would break the offline/testable guarantee.
- *Single-signal RSI gauge.* Rejected: RSI already exists as an indicator; a composite
  that fuses momentum, trend, breadth, volatility, and taker-buy pressure is new and
  uses data already stored.
- *Chosen:* deterministic weighted composite of five normalized 0–100 component
  scores, weights renormalized when a component has no data, with an equal-weight
  cross-sectional history computed by reusing the same scoring on trailing windows.

### Treemap data source

- *New dedicated `/v1/market-map` endpoint.* Rejected: it would duplicate
  `/v1/volume-leaders` (volume + change per symbol). The treemap is a presentation of
  an existing contract, so P98 is frontend-only and says so in the docs.

### Command palette data

- *New backend search aggregator.* Rejected for this batch: every data source the
  palette needs already has a list/search endpoint, and a frontend aggregator keeps
  the change off the critical request path and independently testable. The palette
  degrades to pages + symbol search if an optional list call fails.

## Cross-cutting conventions

- Every new read is tenant-scoped through the existing `require_tenant` dependency and
  the gateway's tenant forwarding; cross-tenant isolation is tested where storage is
  involved (P99).
- All windows, symbol counts, limits, and history lengths are bounded and validated;
  validation errors follow the existing `ValidationError` → 422 mapping.
- No new external services, credentials, or protobuf changes. No WebSocket work.
- Frontend follows the existing dark Tailwind style, `client.ts` typed calls, and
  Vitest + Testing Library conventions. Components fetch their own data where they are
  leaf cards so page diffs stay small; every fetch is guarded so a failed optional card
  never breaks its page.
- Each phase: implement → add/run tests and fix failures → update `docs/api.md` (when a
  route is added), `docs/capabilities.md`, and `docs/roadmap.md` (row → Delivered plus
  a milestone line) → commit with a conventional message and explicit paths. Do not
  push. Do not commit unrelated working-tree changes.
- The user explicitly ordered implementation before tests for this batch; tests are
  still written and run before each commit, and no phase is called complete without
  green targeted tests plus type/build checks.

## Phase contracts

### P96 — `GET /v1/sentiment`

Query params: `interval` (default `1h`), `lookback_days` (1–30, default 7),
`history_bars` (0–120, default 24), optional `symbols` CSV (at most 50).

Response: `available`, `score` (0–100 or null), `label`, `components[]`
(`key`, `label`, `score`, `weight`, `value`), `history[]` (`ts_ms`, `score`, `label`),
`symbols_evaluated`, and `rows[]` (`symbol`, `close`, `return_pct`,
`volatility_pct`, `buy_ratio`), plus echo/window fields.

Pure logic lives in `domain/sentiment.py`; the service uses one
`screener_candles` read. Labels use the standard bands: `<25` Extreme fear,
`<45` Fear, `<=55` Neutral, `<=75` Greed, otherwise Extreme greed.

UI: `components/SentimentCard.tsx` on the Dashboard with the score, label, component
bars, a history sparkline, and strongest/weakest symbols. Tests cover scoring
monotonicity/bands, missing-data handling, history length, bounds, the route, and the
component.

### P97 — `POST /v1/dca-simulator`

JSON body: `symbol`, `interval` (default `1h`), `lookback_days` (1–365),
`investment_usd` (>0), `every_bars` (1–1000), optional `max_contributions`
(1–500), `fee_bps` (0–100). The requested span is capped at 2,000 bars and rejected
with a validation error if it exceeds that.

Response: contribution count, total invested, fees, units, average cost, final
price/value, absolute and percent return, a lump-sum benchmark under the same fee, a
per-contribution `buys[]` ledger, and an equity `curve[]`.

Pure logic in `domain/dca.py`; service loads one symbol's candles. UI:
`components/DcaPanel.tsx` on the Portfolio page. Tests cover buy math, fees,
lump-sum equivalence at zero fees/one contribution, bounds, the route, and the panel.

### P98 — Market map treemap (frontend only)

`lib/treemap.ts` implements the squarified layout (deterministic, zero/negative-safe)
and change→color mapping; `components/MarketTreemap.tsx` fetches
`getVolumeLeaders("1h", 1, 40)`, renders an SVG treemap with labels/tooltips and a
selected-symbol detail strip, and is mounted on the Dashboard. Tests cover the layout
(area conservation, bounds, ordering), colors, and component rendering with a mocked
client.

### P99 — `GET /v1/copilot/usage`

Query: `days` (1–90, default 30). Returns `days` echoed, `daily[]`
(`day`, `requests`/tokens/cost — using the fields actually stored on `LlmUsage`),
`totals`, and the configured daily token/cost limits. Adds a repository range read
(`list_llm_usage`) plus the in-memory fake implementation. UI:
`components/CopilotUsagePanel.tsx` on the Copilot page with totals, budget usage, and a
daily bar/table. Tests cover aggregation, tenant scoping, bounds, the route, and the
panel.

### P100 — Command palette (frontend only)

`lib/palette.ts` provides fuzzy matching, scoring, and grouping for static pages,
symbols, and tenant objects. `components/CommandPalette.tsx` opens on Cmd/Ctrl+K (and a
button), supports arrow-key navigation, Enter to navigate/run, Esc to close, and loads
symbols plus watchlists/rules/portfolios/strategies in parallel with per-source
fallback. Mounted once in `components/Layout.tsx`. Tests cover the fuzzy matcher,
keyboard behavior, filtering, and navigation with a mocked client/router.

## Non-goals

- No real order execution, no new WebSocket endpoint, no options/on-chain data.
- No external sentiment/social data and no LLM-generated sentiment.
- No full alert-rule editing or rule versioning in this batch.
- No new database migration unless P99 reveals the ledger lacks a needed column (it does
  not appear to); the treemap and palette add no persistence.
- No deployment/cluster verification and no push/PR.
