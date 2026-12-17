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

### Phase 36 — Kalman trend filter

- **Goal:** a noise-adaptive trend estimate with honest uncertainty bands, instead of a fixed-span moving average.
- **Scope:**
  - query-service: a local-linear-trend Kalman filter over candle closes (state `[level, slope]`), reporting the smoothed level, per-bar slope, ±1σ/±2σ bands, a trend classification (up/down/flat) from the slope against its own uncertainty, and the final slope in percent per bar; `GET /v1/kalman`.
  - gateway proxy and a Market Data panel that draws the smoothed line with its bands.
- **Done when:** a constant window reports a flat trend with shrinking bands, a ramp recovers its slope, noisy input is smoothed (output variance below input), and route, gateway, and panel tests pass.

### Phase 37 — GARCH(1,1) volatility forecast

- **Goal:** forward-looking volatility that clusters and mean-reverts, instead of a trailing percentile.
- **Scope:**
  - query-service: fit GARCH(1,1) on log returns by constrained maximum likelihood (deterministic grid search plus local refinement), reporting `omega`, `alpha`, `beta`, persistence, long-run annualized volatility, the latest conditional volatility, an N-step forecast path with its terminal value, and the log-likelihood; `GET /v1/garch`.
  - gateway proxy and a Market Data panel with the fitted parameters and the forecast path.
- **Done when:** synthetic volatility clustering is recovered (persistence meaningfully above zero), the forecast converges to the long-run level with horizon, flat returns give near-zero volatility, short windows are rejected, and route, gateway, and panel tests pass.

### Phase 38 — Cointegration pairs scan

- **Goal:** statistically grounded pairs-trading candidates rather than raw correlation.
- **Scope:**
  - query-service: Engle-Granger over two timestamp-aligned series: OLS hedge ratio and intercept, residual ADF t-statistic with critical values and a coarse verdict, mean-reversion half-life from an AR(1) fit, and the current spread z-score with long/short/neutral signal bands; `GET /v1/cointegration`.
  - gateway proxy and a Market Data panel.
- **Done when:** a synthetic cointegrated pair reports a hedge ratio near the true one, a stationary verdict, and a finite half-life; two independent random walks do not; a missing second leg is rejected; and route, gateway, and panel tests pass.

### Phase 39 — Lead-lag detector

- **Goal:** decide which of two series moves first, and by how many bars.
- **Scope:**
  - query-service: timestamp-aligned log returns, Pearson cross-correlation for lags `-max_lag..max_lag`, the per-lag profile, the best lag with its documented sign convention, and a synchronous/leads verdict; `GET /v1/lead-lag`.
  - gateway proxy and a Market Data panel that shows the correlation profile.
- **Done when:** a deliberately shifted series recovers its lag, identical series peak at zero, unaligned timestamps are excluded rather than interpolated, and route, gateway, and panel tests pass.

### Phase 40 — Order-book imbalance gauge

- **Goal:** read resting liquidity pressure from the depth snapshots already stored in ClickHouse.
- **Scope:**
  - query-service: aggregate the newest depth snapshots per symbol into a per-snapshot imbalance series, mean and median imbalance, mean spread in basis points, weighted-mid drift, a buyers/sellers/balanced pressure classification, and best-level sizes; `GET /v1/book-imbalance`.
  - gateway proxy and a Market Data panel.
- **Done when:** bid-heavy and ask-heavy synthetic books classify correctly, the spread math matches hand values, an empty history returns a clear empty report, and route, gateway, and panel tests pass.

## Conventions

- Record completed work in the [history file](archive/roadmap-history.md), not here.
- Every item here should name its evidence (a command, a report, or a file) so "done" is checkable.
