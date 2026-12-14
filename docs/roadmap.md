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

### Phase 11 — Volume profile and value area

- **Goal:** Show where traded volume concentrated across price for any candle window, with a point of control and a 70% value area, so a trader can see acceptance and rejection zones instead of only time-ordered bars.
- **Scope:**
  - `query-service`: `GET /v1/volume-profile` bins each candle's volume across its high-low range, keeps the taker buy/sell split, and derives the point of control plus value-area high and low.
  - `api-gateway`: proxy the read with the shared internal token.
  - Frontend: a volume-profile panel under the Market Data chart with POC and value-area markers.
- **Done when:** profile volume reconciles with summed candle volume for the same window; tests cover single-price bars, empty windows, and value-area expansion; the route is documented in [API](API.md).

### Phase 12 — Correlation and relative-strength matrix

- **Goal:** Compare every tracked symbol against every other over one window, and against a benchmark, to surface pairs that move together and leaders that outrun the market.
- **Scope:**
  - `query-service`: `GET /v1/correlation` aligns per-symbol candles on open time, computes log-return Pearson correlation with a minimum overlap, and reports each symbol's excess return versus a benchmark.
  - `api-gateway`: proxy the read.
  - Frontend: a correlation matrix and relative-strength ranking on the Screener page.
- **Done when:** tests pin `+1` on identical series, `-1` on inverted series, and `null` on thin overlap or flat prices; the matrix is symmetric with a unit diagonal; the route is documented.

### Phase 13 — Support and resistance levels

- **Goal:** Detect swing-pivot price levels from candles, cluster nearby pivots, and draw the strongest levels on the chart so support and resistance are visible without manual drawing.
- **Scope:**
  - `query-service`: `GET /v1/levels` finds swing highs and lows with a configurable fractal lookback, clusters them within a relative tolerance, scores clusters by touches and recency, and classifies each against the latest close.
  - `api-gateway`: proxy the read.
  - Frontend: horizontal level lines on the Market Data candle chart.
- **Done when:** tests cover pivot detection at window edges, clustering, support/resistance classification, and empty data; the route and chart behavior are documented.

### Phase 14 — Alert insights

- **Goal:** Summarize trigger history so noisy rules, busy hours, and the symbols generating the most alerts are visible at a glance.
- **Scope:**
  - `alert-service`: `GET /v1/alert-insights` aggregates the tenant's triggers over a day window into per-rule counts, median gap, last fire time, a 24-hour histogram, and symbol totals.
  - `api-gateway`: proxy the read.
  - Frontend: summary cards on the Alert Triggers page.
- **Done when:** aggregation tests cover empty history, even and odd medians, and multi-rule data; tenant scoping is tested; the route is documented.

### Phase 15 — Saved chart workspaces

- **Goal:** Save a Market Data view (symbol, interval, selected indicators) per tenant and restore it in one click.
- **Scope:**
  - `command-service`: a `chart_workspaces` table (migration), idempotent create, list, get, update, and delete routes, all tenant-scoped.
  - `api-gateway`: proxy the command routes.
  - Frontend: save the current view and apply a saved workspace from the Market Data page.
- **Done when:** CRUD tests cover validation, cross-tenant `404`s, and idempotent create; the migration and the routes are documented.

## Conventions

- Record completed work in the [history file](archive/roadmap-history.md), not here.
- Every item here should name its evidence (a command, a report, or a file) so "done" is checkable.
