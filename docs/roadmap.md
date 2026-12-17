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

### Phase 41 — VPIN order-flow toxicity

- **Goal:** Measure how one-sided recent volume is with volume-synchronized buckets instead of time bars, so informed-flow toxicity can be read across symbols and windows.
- **Scope:**
  - `query-service`: build equal-volume buckets from stored candles by splitting each bar's volume pro rata across the taker-buy/taker-sell split, score each bucket as |buy volume − sell volume| / bucket volume, and report the VPIN mean, latest and max bucket, plus a toxicity label.
  - The route reads candles only; bars with no taker-buy split (older rows) count as all taker sell, which the docs state.
- **Done when:** synthetic all-buy and all-sell windows read 1.0, balanced flow reads near 0, bucket boundaries split a bar without losing total volume, and the route, gateway proxy, and Market Data panel are tested and documented.

### Phase 42 — Kyle's lambda price impact

- **Goal:** Estimate how many basis points of return one unit of net taker flow buys, the classic Kyle lambda read of market depth.
- **Scope:**
  - `query-service`: regress bar returns in basis points on signed taker volume (buy − sell, normalized by the window's mean bar volume) and report lambda, its t-statistic, the regression R², the intercept, and a liquidity label for the window.
  - Fewer than 30 bars, zero flow variance, and zero-volume bars are rejected or skipped explicitly rather than producing a meaningless slope.
- **Done when:** a synthetic series where returns are driven by signed flow recovers the known lambda and a high R², pure noise reads near zero, and the route, gateway proxy, and panel are tested and documented.

### Phase 43 — Mean-reversion half-life

- **Goal:** Fit an Ornstein-Uhlenbeck process to log prices and say how fast a price move decays, turning "is it stretched?" into a z-score against the process's own stationary distribution.
- **Scope:**
  - `query-service`: AR(1) fit on log closes, then report the mean-reversion speed, the long-run mean, the half-life in bars, the stationary standard deviation, the latest z-score, and a label (`mean_reverting`, `random_walk`, `trending`) from the fitted phi.
  - Distinct from the cointegration spread half-life: this is a single-series read with a band the frontend draws.
- **Done when:** a synthetic OU series recovers its half-life within tolerance, a random walk fits phi near 1 with no half-life, a trending series fits phi above 1, and the route, gateway proxy, and panel are tested and documented.

### Phase 44 — Permutation entropy gauge

- **Goal:** Quantify how predictable the window's bar-to-bar ordering is without assuming linearity, by measuring the diversity of ordinal price patterns.
- **Scope:**
  - `query-service`: embed closes into overlapping order-3 permutations, count the six possible patterns, normalize the Shannon entropy by its maximum, and report predictability (1 − normalized entropy), the dominant pattern and its share, and the full distribution.
  - A window with one repeated pattern reads as perfectly predictable; alternating patterns read as maximal entropy.
- **Done when:** a monotone ramp reads the ramp pattern with zero entropy, an alternating zigzag covers multiple patterns with high entropy, shuffled noise lands between them, and the route, gateway proxy, and panel are tested and documented.

### Phase 45 — Markov regime transitions

- **Goal:** Estimate how likely the market is to stay in or switch between down, flat, and up regimes, so persistence and expected regime duration are explicit.
- **Scope:**
  - `query-service`: classify each bar as `down`, `flat`, or `up` by its return against a threshold derived from the window's own volatility, count transitions, row-normalize the 3×3 matrix, and report each state's persistence, expected duration in bars, the stationary distribution, the current state, and the next-state probabilities.
  - States with no observations report an empty row rather than a fabricated distribution.
- **Done when:** a synthetic series with long runs concentrates the diagonal, a choppy series spreads it, the stationary distribution sums to 1, and the route, gateway proxy, and panel are tested and documented.

## Conventions

- Record completed work in the [history file](archive/roadmap-history.md), not here.
- Every item here should name its evidence (a command, a report, or a file) so "done" is checkable.
