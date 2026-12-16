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

### Phase 31 — Hurst persistence gauge

- **Goal:** Tell whether a symbol's returns trend or mean-revert, so strategy choice follows the market's own memory instead of a guess.
- **Scope:**
  - `query-service`: a pure `hurst` domain module that estimates the Hurst exponent with rescaled-range analysis over log returns, regresses log R/S on log lag, and classifies the series as trending, random, or mean-reverting together with the fit quality and per-lag points.
  - `GET /v1/hurst` with lag bounds, gateway proxying, and a Market Data panel that shows the estimate, the classification, and the R/S points.
- **Done when:** a synthetic random walk lands near 0.5, a monotonic trend reads above it, an alternating series below it, short windows return no estimate rather than a misleading one, and unit, validation, route, gateway, and panel tests cover those cases.

### Phase 32 — Effective spread and liquidity score

- **Goal:** Estimate the bid-ask spread a trader actually pays from OHLC bars alone, since the store has no quotes.
- **Scope:**
  - `query-service`: a pure `liquidity` domain module with the Corwin-Schultz high-low spread estimator and Roll's serial-covariance estimator, reported in basis points with a median, a per-bar series, and a liquidity grade.
  - `GET /v1/liquidity`, gateway proxying, and a Market Data panel with the grade, the estimators, and the spread distribution.
- **Done when:** a wide-range alternating series grades wider than a tight one, a constant price reports no spread instead of zero, negative covariance falls back to the high-low estimate, and unit, validation, route, gateway, and panel tests cover those cases.

### Phase 33 — Volatility cone and expected move

- **Goal:** Put the current realized volatility in the context of its own history and turn it into an expected price range.
- **Scope:**
  - `query-service`: a pure `volatility_cone` domain module that computes annualized rolling realized volatility per horizon, the percentile rank of the latest reading against every earlier one, the min/median/max cone, and the one-sigma expected move over each horizon.
  - `GET /v1/volatility-cone` with configurable horizons, gateway proxying, and a Market Data panel with one ranked row per horizon.
- **Done when:** constant returns report zero volatility, a seeded noise series widens with the horizon, the percentile rank is 0 at the historical minimum and 100 at the maximum, horizons are validated and bounded, and unit, validation, route, gateway, and panel tests cover those cases.

### Phase 34 — Alternative chart types

- **Goal:** Serve the chart forms traders read in addition to raw candles: Heikin-Ashi, Renko, and Kagi.
- **Scope:**
  - `query-service`: a pure `chart_types` domain module that transforms a candle window into Heikin-Ashi bars, ATR-scaled Renko bricks, or Kagi lines with a reversal threshold, reporting the parameters it derived and the resulting series.
  - `GET /v1/chart-types?kind=...`, gateway proxying, and a Market Data panel with a kind selector and the latest transformed rows.
- **Done when:** the first Heikin-Ashi bar is defined, a monotonic rise produces the expected Renko brick count while a flat series produces none, Kagi flips direction only past the reversal threshold, an unknown kind is rejected, and unit, validation, route, gateway, and panel tests cover those cases.

### Phase 35 — Liquidation cascade detector

- **Goal:** Mark the moments forced selling or buying flushed the book, since they precede many sharp reversals.
- **Scope:**
  - `query-service`: a pure `cascades` domain module that flags bars with an outsized wick against both the body and ATR on abnormal volume, clusters adjacent flags into one event per direction, and measures the follow-through return after each cluster.
  - `GET /v1/cascades` with thresholds, gateway proxying, and a Market Data panel listing the newest events with their volume, wick, and follow-through.
- **Done when:** a long lower wick on a volume spike is detected while a quiet wick is not, adjacent signals merge into one event, long and short events stay separate, follow-through is measured only when later bars exist, and unit, validation, route, gateway, and panel tests cover those cases.

## Conventions

- Record completed work in the [history file](archive/roadmap-history.md), not here.
- Every item here should name its evidence (a command, a report, or a file) so "done" is checkable.
