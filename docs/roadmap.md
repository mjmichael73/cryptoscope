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

### Phase 6 — Order-book depth capture and liquidity heatmap

- **Goal:** Add a second market-data dimension: live order-book depth, stored historically and rendered as a liquidity heatmap under the candle chart.
- **Scope:**
  - `ingest-service`: subscribe to Binance diff-depth and Coinbase level2 streams, keep a local book per symbol, publish top-N snapshots and deltas to a new `market.depth.raw` topic, and persist book state in Redis so a restart resyncs from a snapshot instead of rebuilding blind.
  - `stream-processor`: aggregate snapshots per second, write an `order_book_snapshots` table to ClickHouse (`ReplacingMergeTree`), and derive bid/ask imbalance metrics.
  - `query-service`: expose depth ranges and imbalance series over REST and gRPC; extend `proto/cryptoscope/v1/` and regenerate bindings with `make proto`.
  - `api-gateway` and frontend: proxy the read API, stream live depth over SSE, and add a heatmap panel to the Market Data page with a depth crosshair and cumulative-size side panel.
- **Done when:** a recorded depth stream round-trips from ingest to the heatmap; the ClickHouse table and proto changes are documented in [API](API.md) and [architecture](architecture.md); tests cover snapshot resync and stream-gap handling.
- **Remaining (December 14, 2026):** Coinbase level2 capture (Binance partial depth is delivered), the gRPC depth contract, and live depth over SSE (the panel polls `GET /v1/depth`).

### Phase 7 — Market replay ("time machine")

- **Goal:** Step through any historical window as if it were live: candles, large prints, and alert triggers replay at 1x-1000x speed with play, pause, and step.
- **Scope:**
  - `query-service`: a replay-session endpoint that slices candles and large prints from ClickHouse (falling back to MongoDB raw ticks for sub-candle detail), paced by a server-side cursor and streamed over SSE.
  - `alert-service`: evaluate a chosen rule against replayed closes and emit trigger markers by reusing the existing backtest machinery.
  - Frontend: a replay workspace with timeline scrubber, speed control, symbol picker, and a trigger log beside the chart.
  - Optional: paper-trade from the replay cursor, which also exercises Phase 9.
- **Done when:** a 24-hour BTCUSDT replay streams end-to-end at 60x without exceeding the pacing tolerance; tests and docs cover session lifecycle, cancellation, and cleanup.
- **Remaining (December 14, 2026):** alert-rule evaluation during replay (trigger markers in the stream); the replay workspace and paced SSE endpoint are delivered.

### Phase 8 — Order-flow footprint and cumulative delta

- **Goal:** Turn the `volume`, taker-buy split, `trade_count`, and large prints already stored into a trader-grade order-flow view.
- **Scope:**
  - `query-service`: per-candle footprint aggregation (buy/sell volume by price bucket from raw ticks and `large_prints`), cumulative delta, and imbalance/absorption markers; new proto messages and REST endpoints.
  - `alert-service`: new `delta_divergence` and `absorption` rule types evaluated on those series.
  - Frontend: a footprint chart mode beside the candlestick chart, a cumulative-delta overlay, and a summary panel (delta, buy/sell ratio, largest print).
- **Done when:** footprint totals reconcile with candle `volume` and `buy_volume` for the same window; tests cover the new rule types; the view is documented in [API](API.md).
- **Remaining (December 14, 2026):** the alert-service `delta_divergence` and `absorption` rule types (rule evaluation only carries close prices today), and a per-price-bucket footprint read from raw ticks. The delta/CVD view and divergence markers are delivered as `GET /v1/orderflow` plus the Market Data panel.

### Phase 9 — Strategy lab and paper trading

- **Goal:** Compose indicator-based strategies without code, backtest them on history, then paper-trade them live against a virtual portfolio.
- **Scope:**
  - `command-service`: strategy definitions (entry/exit conditions, position sizing) in PostgreSQL, published as domain events.
  - `alert-service`: a backtest runner on the existing candle read path producing equity curve, drawdown, win rate, and a trade list; a paper-trading loop that opens and closes virtual positions on live candle events and records fills.
  - Frontend: a Strategy Lab page with a condition builder, backtest results (equity curve and trade table), and a paper portfolio dashboard with P&L.
- **Done when:** a seeded strategy backtests reproducibly for the same range and parameters, and a paper position survives a service restart; migrations and docs are updated.
- **Remaining (December 14, 2026):** live paper trading (a loop that opens virtual positions on candle events and persists fills) is not implemented. Strategy CRUD, the synchronous close-based backtest with equity curve, and the Strategy Lab page are delivered.

### Phase 10 — Conversational market copilot

- **Goal:** Extend the one-shot LLM chart analysis into a tenant-scoped chat copilot that can call the platform's own read APIs.
- **Scope:**
  - `command-service`: chat sessions persisted per tenant and a tool-calling loop over `query-service` (candles, indicators, large prints, symbol search) plus read-only alert history, provider-agnostic through the existing `infra/llm.py` adapters.
  - Draft actions (add a watchlist item, create an alert rule) require explicit user confirmation before any write.
  - `api-gateway` and frontend: streamed responses over SSE in a side panel, with chart links that apply a suggested symbol and interval to the workspace.
  - Guardrails: tenant scoping on every tool call, per-tenant token and cost caps, and prompt-injection tests for tool outputs.
- **Done when:** the copilot answers multi-step questions (for example "compare 1h BTCUSDT last week with ETHUSDT on RSI") using real tool calls; tests cover tool selection, tenant isolation, and confirmation gates; the [LLM chart analysis guide](guides/llm-chart-analysis.md) is extended.
- **Remaining (December 14, 2026):** streamed SSE responses (the reply is returned as one JSON response), per-tenant token/cost caps, and confirmation-gated draft writes (the tool set is read-only, so there is nothing to confirm yet). Conversations, the two-step tool loop with keyword fallback, tenant scoping, and the Copilot page are delivered.

### Phase 16 — Anchored VWAP and deviation bands

- **Goal:** Anchor the volume-weighted average price at the start of the loaded window (or a chosen timestamp) and draw ±1σ/±2σ bands, so price can be read as stretched or accepted around the volume-weighted mean.
- **Scope:**
  - `query-service`: `GET /v1/anchored-vwap` accumulates typical price × volume from the anchor, derives the running variance, and returns the VWAP plus upper and lower bands per candle.
  - `api-gateway`: proxy the read with the shared internal token.
  - Frontend: an Anchored VWAP toggle that overlays the line and bands on the Market Data candle chart.
- **Done when:** bands widen with dispersion and collapse onto the line for a constant-price series; tests cover a mid-window anchor, zero volume, and the band-count bound; the route is documented in [API](API.md).

### Phase 17 — Risk and drawdown report

- **Goal:** Summarize the risk of holding one series over a window: total return, annualized volatility, Sharpe, Sortino, maximum drawdown with its peak and trough, current drawdown, historical VaR and expected shortfall, and win rate.
- **Scope:**
  - `query-service`: `GET /v1/risk` derives close-to-close returns from candles, annualizes by the interval's bars per year, and returns the summary plus the largest drawdown episodes.
  - `api-gateway`: proxy the read.
  - Frontend: a Risk panel under Market Data with metric cards and the drawdown episodes.
- **Done when:** a flat series has zero volatility and drawdown, a monotonic decline has a 100% drawdown, and annualization differs per interval; the route is documented.

### Phase 18 — Candlestick pattern scanner

- **Goal:** Detect classic reversal and continuation candles (doji, hammer, shooting star, engulfing, morning/evening star, three white soldiers/black crows) and mark them on the chart.
- **Scope:**
  - `query-service`: `GET /v1/patterns` classifies each bar against its neighbours and returns the pattern name, direction, and price.
  - `api-gateway`: proxy the read.
  - Frontend: pattern markers on the candle chart with a toggle and a recent-patterns list.
- **Done when:** each pattern has a positive case and a near-miss negative case, edge bars are handled, and markers align to candle open times; the route is documented.

### Phase 19 — Seasonality heatmap

- **Goal:** Show whether returns cluster by time of day and day of week as a 7×24 heatmap of mean returns with hit rates and sample counts.
- **Scope:**
  - `query-service`: `GET /v1/seasonality` groups close-to-close returns by UTC weekday and hour and reports per-cell means, per-hour and per-weekday summaries, and the best/worst cells.
  - `api-gateway`: proxy the read.
  - Frontend: a Seasonality panel on Market Data rendering the heatmap with a hover tooltip.
- **Done when:** cells sum back to the total sample count, empty buckets report null means, and a synthetic repeating series lands in the expected cells; the route is documented.

### Phase 20 — Trade journal chart notes

- **Goal:** Annotate a chart with tenant-owned notes anchored to a candle time and price, so a setup, mistake, or alert can be revisited later.
- **Scope:**
  - `command-service`: a `chart_notes` table (migration), idempotent create, list by symbol/interval, get, update, and delete, all tenant-scoped.
  - `api-gateway`: proxy the command routes.
  - Frontend: a notes panel on Market Data that adds a note at the latest candle, lists the series' notes, and marks them on the chart.
- **Done when:** CRUD tests cover validation, cross-tenant `404`s, and idempotent create; the migration and routes are documented.

## Conventions

- Record completed work in the [history file](archive/roadmap-history.md), not here.
- Every item here should name its evidence (a command, a report, or a file) so "done" is checkable.
