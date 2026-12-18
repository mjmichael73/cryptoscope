# Roadmap

This page lists only what is open. The dated narrative of everything delivered (November 15, 2026 onward) is preserved in [archived roadmap history](archive/roadmap-history.md); do not add new history here. The archive keeps the relative links of its original location, so a few links inside it do not resolve from `docs/archive/`.

## Open work

### Production verification

- **Deploy either supported path to a real cluster.** Neither the Swarm stack nor the Kubernetes overlays have run against a live cluster. Replace the operator placeholders first: Kafka broker endpoints, datastore `ipBlock` CIDRs, the CORS origin, TLS certificates, the `cryptoscope-secrets` Secret and registry pull secret, and a default StorageClass. See [production topologies](production-topology.md#gaps-to-close-before-exposure).
- **Run the outage-recovery drill.** Procedures exist in the [outage drill runbook](runbooks/outage-drills.md) for broker, database, and downstream outages plus consumer replay; none has been executed.
- **Back up observability state.** Prometheus, Grafana, Loki and Jaeger state are excluded from the backup scripts ([backup and restore](runbooks/backup-restore.md)). Kafka topics and Redis are documented as manual/rebuildable.
- **Re-confirm the SLOs in the target environment.** The latency targets in [operations](operations.md) come from a single-host Compose baseline with about 3× headroom; no error budget is in force yet.

### Security hardening

- **Stream tokens travel in query strings.** They are short-lived and series-scoped, but edge and access logs must strip query parameters; keep `STREAM_TOKEN_TTL_SECONDS` short. See [security](SECURITY.md).

### Test depth

- The deferred review minors from the B0-B8 refactor batches are recorded in each batch plan under `docs/superpowers/plans/`; the largest remaining frontend gaps are the `Admin`, `AlertRules`, and `MarketData` page branches.

## Planned phases

Phase 6 onward. Each phase is independently shippable and gets its own spec and plan under `docs/superpowers/` before implementation.

### Phase 10 — Conversational market copilot

- **Goal:** Extend the one-shot LLM chart analysis into a tenant-scoped chat copilot that can call the platform's own read APIs.
- **Scope:**
  - `command-service`: chat sessions persisted per tenant and a tool-calling loop over `query-service` (candles, indicators, large prints, symbol search) plus read-only alert history, provider-agnostic through the existing `infra/llm.py` adapters.
  - Draft actions (add a watchlist item, create an alert rule) require explicit user confirmation before any write.
  - `api-gateway` and frontend: streamed responses over SSE in a side panel, with chart links that apply a suggested symbol and interval to the workspace.
  - Guardrails: tenant scoping on every tool call, per-tenant token and cost caps, and prompt-injection tests for tool outputs.
- **Done when:** the copilot answers multi-step questions (for example "compare 1h BTCUSDT last week with ETHUSDT on RSI") using real tool calls; tests cover tool selection, tenant isolation, and confirmation gates; the [LLM chart analysis guide](guides/llm-chart-analysis.md) is extended.
- **Remaining (December 14, 2026):** streamed SSE responses (the reply is returned as one JSON response), per-tenant token/cost caps, and confirmation-gated draft writes (the tool set is read-only, so there is nothing to confirm yet). Conversations, the two-step tool loop with keyword fallback, tenant scoping, and the Copilot page are delivered.

### Phase 46 — Price action analysis

- **Goal:** Read the candle chart the way a price-action trader does: market structure, classical chart patterns, trendlines and channels, their confluence with the platform's existing analytics, and alignment across timeframes.
- **Scope:**
  - `query-service`: a new `price_action` domain package (swing model, structure labels HH/HL/LH/LL with BOS and CHoCH, classical chart patterns with forming/confirmed/invalidated states, trendline and channel fitting, confluence against levels/SMC/Fibonacci/candlestick patterns, multi-timeframe aggregation) and `GET /v1/price-action`.
  - `api-gateway`: tenant-scoped proxy route with the same parameter validation as other query routes.
  - Frontend: a `PriceActionPanel` plus candle-chart overlays for swing labels, structure breaks, trendlines, and pattern outlines.
- **Done when:** `/v1/price-action` returns structure, patterns, trendlines, confluences, and MTF alignment for a tenant-scoped window; every detector has unit tests covering positive, negative, and boundary cases; overlays and panel render them; `docs/API.md` documents the route.

### Phase 47 — Portfolio and PnL tracking

- **Goal:** Turn the market views into a decision tool: let each tenant track paper holdings and see how they perform against live prices.
- **Scope:**
  - `command-service`: portfolio and position records in PostgreSQL (symbol, side, quantity, average cost, opened/closed timestamps) with CRUD endpoints and domain events on position changes, tenant-scoped.
  - `query-service`: a valuation endpoint that prices open positions from the latest ClickHouse candles and returns unrealized PnL, allocation, and realized PnL from closed lots.
  - `api-gateway` proxy routes; frontend `Portfolio` page with a holdings table, equity sparkline, allocation breakdown, and performance against BTC.
- **Done when:** positions can be created, edited, and closed from the UI; valuation matches candle closes within a documented tolerance in tests; realized and unrealized PnL have unit tests; `docs/API.md` documents the routes.

### Phase 48 — Market anomaly radar

- **Goal:** Surface unusual market activity as it happens instead of making users scan symbols one by one.
- **Scope:**
  - `stream-processor` (or a dedicated analytics job): detect volume z-score spikes, volatility bursts, large prints, and cross-exchange spread blowouts over rolling windows, and emit anomaly events to a Kafka topic.
  - `query-service`: recent anomalies per symbol and a ranked feed endpoint; `api-gateway` pushes new events over SSE.
  - Frontend `Radar` page: ranked live feed with filters, jump-to-chart, and one-click "create alert from this event" prefilled from the anomaly.
- **Done when:** every detector has unit tests covering positive, negative, and boundary cases; events flow end-to-end to the Radar page over SSE; creating an alert from an event works; `docs/API.md` documents the feed.

### Phase 49 — Derivatives and funding overlay

- **Goal:** Extend the platform beyond spot candles with the derivatives context that moves price.
- **Scope:**
  - `ingest-service`: pollers for funding rate, open interest, and long/short ratio (Binance and Coinbase where available), normalized and published as their own series.
  - `stream-processor` and storage: persist the series in ClickHouse alongside candles.
  - `query-service` includes the series in market reads; `alert-service` gains rule conditions on funding extremes; frontend chart overlay plus a funding gauge.
- **Done when:** the series are ingested and queryable by symbol and window; an alert fires on a funding threshold in tests; the overlay renders; `docs/API.md` documents the new fields and conditions.

### Phase 50 — Shareable read-only dashboards

- **Goal:** Let users share what they see without giving away tenant access.
- **Scope:**
  - `command-service`: share-link records (target type: chart, watchlist, or strategy result; snapshot or live config; expiry; revocation) backed by signed, tenant-scoped tokens.
  - `api-gateway`: a public read-only route that validates the token, enforces expiry and revocation, rate-limits, and serves only the shared snapshot.
  - Frontend: share dialog, public viewer page, and an embeddable widget build.
- **Done when:** a link renders the shared content without login; expired and revoked links are rejected in tests; no other tenant data is reachable through the token; `docs/SECURITY.md` and `docs/API.md` are updated.

### Phase 51 — Scheduled digests and reports

- **Goal:** Push a periodic summary instead of requiring users to visit the app.
- **Scope:**
  - `alert-service` (or a scheduler worker): per-tenant digest schedules that assemble watchlist movers, triggered alerts, screener hits, and portfolio PnL.
  - Delivery through the existing notification channels (SMTP, Slack, Telegram, webhook), plus a downloadable report endpoint.
  - Frontend `Notifications` page: schedule configuration and a preview of the next digest.
- **Done when:** a scheduled digest is generated on a cron in tests; each channel renders it; per-tenant opt-out is respected; `docs/API.md` and the notification guide are updated.

## Conventions

- Record completed work in the [history file](archive/roadmap-history.md), not here.
- Every item here should name its evidence (a command, a report, or a file) so "done" is checkable.
