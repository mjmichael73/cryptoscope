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

### Phase 26 — Smart-money structure map

- **Goal:** Surface the imbalances that aggressive flow leaves behind: fair value gaps (a three-candle range with no overlap) and order blocks (the last opposite candle before a displacement), so a trader can see where price may react.
- **Scope:**
  - `query-service`: `GET /v1/smc` detects bullish and bearish fair value gaps, tracks whether later price mitigated (traded into) or filled each one and when, derives order blocks from ATR-scaled displacement candles, and reports the nearest unmitigated zone above and below the latest close.
  - Frontend: a Market Data panel listing the active zones with their fill state, plus chart overlay bands for unmitigated gaps.
- **Done when:** bullish/bearish gaps, partial and full mitigation, order blocks, and empty or too-short windows are covered by unit tests; the route is tenant-scoped and tested; the gateway proxies it with a table-driven test; the panel renders and is tested.

### Phase 27 — Fibonacci swing map

- **Goal:** Anchor the classic retracement and extension ladder to the most recent confirmed swing instead of to an arbitrary window, and say where price sits inside it.
- **Scope:**
  - `query-service`: `GET /v1/fibonacci` finds the latest alternating swing-high/swing-low pair with a symmetric pivot lookback, builds retracement (23.6/38.2/50/61.8/78.6%) and extension (127.2/161.8%) levels, classifies the current price zone, and reports the distance to the nearest level.
  - Frontend: a Market Data panel with the ladder and the current zone, and horizontal lines on the candle chart.
- **Done when:** up legs, down legs, multiple candidate pivots (the newest alternating pair wins), flat and empty series are covered by unit tests; the route, gateway proxy, and panel are tested.

### Phase 28 — Trading session breakdown

- **Goal:** Show how each UTC trading session behaves for a symbol, because liquidity and volatility rotate with Asia, London, New York, and the late/Sydney hours.
- **Scope:**
  - `query-service`: `GET /v1/sessions` assigns every bar to one fixed, non-overlapping UTC session window, and per session reports bars, volume and its share, mean return, realized volatility, high/low range, and session VWAP, plus the overall totals.
  - Frontend: a Market Data panel with one row per session.
- **Done when:** boundary hours, volume share, empty sessions, and a single-bar series are covered by unit tests; the route, gateway proxy, and panel are tested.

### Phase 29 — Monte Carlo projection cone

- **Goal:** Turn the historical return distribution into a forward price cone with explicit probabilities instead of a single-point forecast.
- **Scope:**
  - `query-service`: `GET /v1/monte-carlo` bootstrap-resamples close-to-close log returns with a seeded generator, simulates a configurable number of paths and steps from the last close, and returns per-step p5/p25/p50/p75/p95 bands plus terminal probabilities (gain, +5%, -5%) and the median maximum drawdown.
  - Frontend: a Market Data fan-chart panel drawn from the bands.
- **Done when:** the same seed reproduces the same cone, bands widen monotonically with the horizon, the probabilities are consistent with the terminal distribution, and too-short histories are validated; the route, gateway proxy, and panel are tested.

### Phase 30 — Pattern edge statistics

- **Goal:** Measure which candlestick patterns actually pay for this symbol, rather than only marking where they appeared.
- **Scope:**
  - `query-service`: `GET /v1/pattern-stats` runs the existing pattern detector over the window and, per pattern, records forward close-to-close returns at 1, 3, and 5 bars, direction-adjusted edge, win rate, and sample counts, ranked by the 3-bar edge.
  - Frontend: a Screener page table of the ranked patterns.
- **Done when:** bullish/bearish/neutral patterns, direction adjustment, truncated tails at the end of the window, and no-hit windows are covered by unit tests; the route, gateway proxy, and table are tested.

## Conventions

- Record completed work in the [history file](archive/roadmap-history.md), not here.
- Every item here should name its evidence (a command, a report, or a file) so "done" is checkable.
