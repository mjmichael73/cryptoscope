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

### Phase 21 — Multi-timeframe alignment

- **Goal:** answer "do the timeframes agree?" in one read instead of eyeballing four charts.
- **Scope:**
  - `query-service`: a pure `mtf` module scores each requested interval from its own candles (EMA fast/slow spread in ATR units, EMA slope, and RSI momentum), and a weighted consensus summarizes them.
  - `GET /v1/mtf-alignment` takes a symbol, an interval set (subset of `1m`, `5m`, `1h`, `1d`), and a bounded bar count; each interval is one tenant-scoped candle read.
  - `api-gateway` proxies the route; Market Data gains an alignment panel with per-interval rows and a consensus header.
- **Done when:** the domain tests cover up, down, flat, and short-history series; the route validates the interval set and bar bounds; and the panel renders the consensus from one request.

### Phase 22 — Market regime timeline

- **Goal:** label the recent past as trend, range, or high volatility so a strategy can react to context rather than price alone.
- **Scope:**
  - `query-service`: a pure `regime` module computes Kaufman's efficiency ratio and ATR as a percentage of close per bar, classifies each bar, merges consecutive bars into segments, and summarizes the distribution.
  - `GET /v1/regime` takes a symbol, interval, window, and efficiency threshold; the current regime, current segment, and the most recent segments are returned.
  - `api-gateway` proxies the route; Market Data gains a regime panel with the current badge, distribution bars, and a recent-segment timeline.
- **Done when:** tests distinguish a clean trend from chop and from high volatility, segment merging is covered, and the route and panel are tested.

### Phase 23 — RSI divergence radar

- **Goal:** surface the symbols where price and momentum disagree right now instead of checking each chart.
- **Scope:**
  - `query-service`: a pure `divergence` module finds confirmed swing pivots, compares price and RSI at consecutive same-type pivots, and classifies regular and hidden bullish/bearish divergences with a recency-weighted strength.
  - `GET /v1/divergences` scans every tracked symbol from one all-symbols candle read, keeps the newest divergence per symbol inside a maximum age, and ranks them by strength.
  - `api-gateway` proxies the route; the Screener page gains a radar panel with bullish/bearish counts and ranked rows.
- **Done when:** crafted series produce each divergence kind, stale and non-divergent series are dropped, ranking is deterministic, and the route and panel are tested.

### Phase 24 — Candle data-quality audit

- **Goal:** make missing candles visible before they silently distort indicators, backtests, and alerts.
- **Scope:**
  - `query-service`: a pure `data_quality` module compares each symbol's candles against the expected interval grid and reports coverage, gap count, the longest gap, duplicates, zero-volume bars, and staleness.
  - `GET /v1/data-quality` takes an interval and window plus an optional symbol, a minimum coverage and a row limit, and returns per-symbol rows with a summary and the worst series.
  - `api-gateway` proxies the route; the Screener page gains a coverage table.
- **Done when:** tests cover a complete grid, a missing middle, duplicates, empty series, and summary counts, and the route and panel are tested.

### Phase 25 — Journal insights

- **Goal:** turn the trade journal into feedback by summarizing what the notes say about a tenant's process.
- **Scope:**
  - `command-service`: a pure `journal` module aggregates existing chart notes into totals, per-symbol and per-tag counts, untagged notes, a UTC hour/weekday histogram, and note-length statistics.
  - `GET /v1/journal-insights` reads the caller's notes through the existing tenant-scoped repository and returns the aggregate; no schema change.
  - `api-gateway` proxies the route; Market Data adds an insights card beside the notes panel.
- **Done when:** the aggregation is unit-tested including the empty journal, the route is tenant-scoped, and the gateway and frontend are covered.

## Conventions

- Record completed work in the [history file](archive/roadmap-history.md), not here.
- Every item here should name its evidence (a command, a report, or a file) so "done" is checkable.
