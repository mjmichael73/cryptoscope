# Capability inventory

What the platform already does, grouped by product area, so a new feature request can be reconciled against reality before it becomes a plan. **Check this file first** when asked for a feature: much of what sounds new may already exist in some form, and rebuilding it duplicates shipped work.

Sources of truth, strongest first: the implementation, [api.md](api.md) for routes, then this file. If they disagree, the code wins and both docs should be corrected in the same change.

Last reviewed: **January 1, 2027** against the checked-in source and the route tables in [api.md](api.md).

## How to use and maintain it

- Before proposing a feature: search this file, [api.md](api.md), and [roadmap.md](roadmap.md). Use CodeGraph to confirm whether code already exists.
- When a feature ships: add or update its row here in the same commit, and record the delivered work in [roadmap.md](roadmap.md) following its conventions.
- When a capability is removed: delete its row rather than leaving a stale claim.
- Keep rows at capability level (what a user can do), not endpoint level; [api.md](api.md) already lists every route.

---

## 1. Market data ingestion and storage

| Capability | Where it lives | Notes |
| --- | --- | --- |
| Trade ingestion from Binance and Coinbase | `ingest-service` | WebSocket trade streams by default (`aggTrade`, `matches`); REST trade polling is the opt-out (`INGEST_WEBSOCKET_ENABLED=false`) |
| One tick per symbol per second with volume, taker split, trade count | `ingest-service` | Deduped in Redis; durable per-series cursors survive restarts |
| Large-print extraction | `ingest-service` → `large_prints` | Trades above `INGEST_LARGE_PRINT_NOTIONAL` (20 per tick max) |
| Order-book depth capture | `ingest-service` → `market.depth.raw` → `order_book_snapshots` | Binance partial depth and Coinbase level2; top-20 complete books, one row per observation |
| Forced-order (liquidation) capture | `ingest-service` → `market.liquidations.raw` → `liquidations` | Binance USD-M all-market `!forceOrder@arr`, filtered to tracked symbols |
| Candle aggregation | `stream-processor` → `candles` | `1m`, `5m`, `1h` by default (configurable via `PROCESSOR_INTERVALS`, `1d` supported); OHLCV + `buy_volume` + trade count |
| Raw tick archive | `stream-processor` → MongoDB `raw_ticks` | Audit and replay source |
| Dead-letter handling | `stream-processor` → `market.ticks.dlq` | Unparseable payloads keep source coordinates and original bytes |
| Candle events for downstream consumers | `stream-processor` → `domain.events` | `candle_updated` drives alert evaluation and paper trading |
| Liquidation events for downstream consumers | `stream-processor` → `domain.events` | `liquidation_updated` drives liquidation alert comparators; the alert service mirrors the feed into `liquidation_history` |
| Depth imbalance events for downstream consumers | `stream-processor` → `domain.events` | `depth_updated` carries each snapshot's imbalance; the alert service mirrors it into `imbalance_history` |
| Derivatives samples (funding, open interest, long/short ratio) | `alert-service` poller → PostgreSQL | Binance USD-M, opt-in (`DERIVATIVES_POLL_ENABLED`), one row per symbol per poll |

## 2. Market analytics and charting

All reads are tenant-scoped through `query-service` (REST, some over gRPC) and proxied by the gateway.

| Capability | Endpoint(s) |
| --- | --- |
| Candles and exports | `GET /v1/candles`, `GET /v1/candles/export` (CSV/JSON) |
| Indicators, single and batched | `GET /v1/indicators`, `GET /v1/indicators/batch` — `sma`, `ema`, `rsi`, `macd` (+signal/histogram), Bollinger bands, `vwap`, `atr`, `volatility`, `stoch_k/d`, `williams_r`, `cci`, `obv`, `roc`, `cvd`, `taker_buy_ratio` |
| Live candle streaming | `POST /v1/candles/stream-token`, `GET /v1/candles/stream` (SSE, up to 20 series per token) |
| Historical replay | `GET /v1/replay` (paced SSE, optional trigger markers) |
| Screener and anomalies | `GET /v1/screener`, `GET /v1/screener/export`, `GET /v1/leaderboard`, `GET /v1/ticker`, `GET /v1/volume-leaders`, `GET /v1/breakouts`, `GET /v1/market-breadth`, `GET /v1/anomalies`, `GET /v1/anomalies/stream` | Screener supports an optional `symbols` filter (and export respects it) for watchlist-scoped snapshots; leaderboard ranks gainers/losers over a bounded window; ticker returns a compact per-symbol window snapshot (last/change/high/low/volume); volume leaders ranks symbols by traded volume; breakout scanner ranks N-bar high/low breaks; market breadth summarizes advancers/decliners and leaders for a symbol set (exportable as CSV/JSON) |
| Market sentiment (Fear/Greed index) | `GET /v1/sentiment` | Composite 0–100 score from stored candles fusing median momentum, above-mean trend share, advancer/decliner breadth, annualized volatility (high vol = fear), and taker-buy pressure, with weighted component scores, a trailing score history, and per-symbol rows; rendered as the Dashboard Sentiment card |
| Market map treemap | Dashboard component only — reuses `GET /v1/volume-leaders` | Squarified treemap of up to 40 symbols sized by volume and colored by window change, with keyboard/click tile selection and a price/change/volume detail strip; the deterministic layout lives in `frontend/src/lib/treemap.ts` and adds no backend endpoint |
| Correlation and relative strength | `GET /v1/correlation` / `GET /v1/correlation/export` (matrix, clusters, benchmark excess, CSV/JSON export), `GET /v1/compare` / `GET /v1/compare/export` (percent-normalized multi-symbol comparison, CSV/JSON export), `GET /v1/basis` (pair bps/ratio basis series + summary), `GET /v1/momentum-rotation` (multi-horizon return heatmap and recency-weighted momentum rank) |
| Derivatives history | `GET /v1/derivatives` (funding, open interest, long/short samples; charted in the Funding & derivatives panel) |
| Funding arbitrage ranking | `GET /v1/funding-arbitrage`, `GET /v1/funding-arbitrage/export`, `GET /v1/funding-carry` (newest sample per perpetual ranked by absolute annualized funding; CSV/JSON export, plus a carry projection with break-even move and sign consistency; shown as a Screener panel) |
| Regime, quality, divergence reads | `GET /v1/regime`, `GET /v1/data-quality`, `GET /v1/divergences` |
| Technical studies | `/v1/anchored-vwap`, `/v1/risk`, `/v1/patterns`, `/v1/pattern-stats`, `/v1/seasonality`, `/v1/smc`, `/v1/fibonacci`, `/v1/sessions`, `/v1/monte-carlo`, `/v1/hurst`, `/v1/liquidity`, `/v1/volatility-cone`, `/v1/chart-types`, `/v1/cascades`, `/v1/kalman`, `/v1/garch`, `/v1/vpin`, `/v1/kyle-lambda`, `/v1/half-life`, `/v1/entropy`, `/v1/markov-regime`, `/v1/cointegration`, `/v1/lead-lag`, `/v1/book-imbalance`, `/v1/mtf-alignment`, `/v1/price-action`, `/v1/levels` |
| Order flow and book reads | `GET /v1/footprint`, `GET /v1/orderflow`, `GET /v1/volume-profile`, `GET /v1/large-prints`, `GET /v1/depth`, `GET /v1/depth/stream`, `GET /v1/liquidations`, `GET /v1/liquidations/heatmap` |
| Symbol discovery | `GET /v1/symbols`, `GET /v1/symbols/search`, `GET /v1/assets/search` |
| Admin market catalog | `GET/POST /v1/admin/market-symbols`, `GET /v1/admin/market-pairs/search` |

The Market Data page renders the candle chart with overlays and panes, depth ladder + heatmap, liquidation tape, and the study panels; all indicator series for a refresh come from one batched request.

## 3. Watchlists, workspaces, journal, and sharing

| Capability | Endpoint(s) | UI |
| --- | --- | --- |
| Watchlist CRUD, export, and import | `/v1/watchlists` (+ `/{id}`, `/{id}/symbols`, `/{id}/symbols/remove`, `/{id}/duplicate`, `/{id}/export`, `/import`, `/bulk-delete`) | Watchlists page, with a per-watchlist performance snapshot (filtered screener), concentration warning when two symbols correlate at 0.80+, CSV/JSON export, duplicate, rename, CSV/JSON import, symbol merge/remove, bulk delete, and alert coverage matrix (`GET /v1/alert-coverage`) |
| Saved chart workspaces | `/v1/chart-workspaces` (+ `/{id}`, rename, duplicate) | Market Data page |
| Saved dashboard layouts | `/v1/dashboards` (+ `/{id}`, `/{id}/duplicate`) | Dashboard page; save/load/delete/duplicate/rename named widget layouts |
| Chart notes (journal) | `/v1/chart-notes` (+ `/{id}`), `GET /v1/journal-insights`, `GET /v1/chart-notes/export` | Market Data notes panel; list/export filter by symbol/interval/tag, CSV/JSON export |
| Share links | `POST/GET /v1/shares`, `DELETE /v1/shares/{id}`, public `GET /v1/public/shares/{token}` | Share dialog; `/share/:token` renders a signed snapshot without login |
| Saved screener screens | `/v1/screener-screens` (+ `/{id}`, `/{id}/duplicate`) | Screener page; named filter sets saved per tenant, with duplicate/rename |

## 4. Alerts, notifications, and automation

| Capability | Endpoint(s) | Notes |
| --- | --- | --- |
| Alert rule management | `POST/PATCH/DELETE /v1/alert-rules`, `GET /v1/alert-rules` (+ `/{id}`, `/duplicate`, `/export`, `/import`, `/bulk-status`, `/bulk-snooze`, `/bulk-delete`) | Tenant-owned in PostgreSQL; rules can be paused/resumed, snoozed for a duration, bulk paused/resumed, bulk snoozed, or bulk deleted, duplicated without rebuilding config, and exported/imported as CSV/JSON |
| Rule templates | `GET /v1/alert-templates` | Offered in the Alert Rules builder |
| Comparator families | in the rule payload | Price (`above`, `below`, crossings, percent change), momentum (`rsi_*`), order flow (`delta_divergence`, `absorption`), cross-venue spread (`spread_*`), funding (`funding_above/below`), liquidations (`liquidation_above/below`, net forced-order notional over a rolling window), book imbalance (`book_imbalance_above/below`, `[-1, 1]` depth pressure), large prints (`large_print_above/below`, net large-print notional over a rolling window), drawdown (`drawdown_pct_above/below`, % drop from the rolling peak over a window), volume spike (`volume_spike_above/below`, current volume as a multiple of average volume over a window) |
| Composite rules | rule `expression` | AND/OR/NOT tree, bounded (10 nodes, depth 3, 5 symbols) |
| Trigger history | `GET /v1/triggers`, `GET /v1/triggers/summary` (+ `/export`), `GET /v1/triggers/stats` (+ `/export`), `GET /v1/triggers/export`, `POST /v1/triggers/{id}/ack`, `POST /v1/triggers/ack-all`, `POST /v1/triggers/prune`, `DELETE /v1/triggers`, `GET /v1/alert-insights` | Alert Triggers page; summary and per-rule stats with CSV/JSON export, trigger history export, bulk acknowledge, and age-based prune |
| Per-rule notification routing | `/v1/notification-channels`, `/v1/alert-rules/{id}/channels` | Email, Slack, Telegram, Discord, webhook; secrets encrypted |
| Quiet hours and trigger digests | `/v1/notification-settings`, `/v1/notification-digests` | Delivery attempts recorded |
| Rule backtests | `/v1/alert-rules/{id}/backtests`, `/v1/backtests...` (+ export, delete) | Queued worker, close-based metrics, trigger-marked chart, CSV/JSON export, tenant-owned run delete |
| Rule preview (dry run) | `POST /v1/alert-rules/preview` | Evaluate an unsaved rule over recent candles in the builder; nothing persisted |
| Synchronous rule replay | `POST /v1/alert-rules/{id}/replay-triggers` | Feeds replay markers |
| Walk-forward optimizer | `POST /v1/alert-rules/{id}/optimizations`, `/v1/optimizations...` | Grid sweep with in-sample/out-of-sample split and overfit delta (migration `0024_optimization_runs`) |
| Admin price-history backfill | `/v1/admin/price-history/backfill...` | Rebuilds a series for the alert engine |
| Daily market digest | `/v1/market-digest-settings`, `/v1/market-digests...` | Scheduled per tenant, stored, delivered through notification channels |
| Rule paper actions | rule payload `paper_action` + `paper_portfolio_id` | A triggered rule fills one paper buy/sell in the target portfolio, idempotent per trigger; fills pay the portfolio's fee and slippage |

## 5. Strategies, paper trading, and portfolios

| Capability | Endpoint(s) | UI |
| --- | --- | --- |
| Saved strategies | `/v1/strategies` (+ `/{id}`) | Strategy Lab |
| Strategy comparison | `POST /v1/strategy-comparisons` | Strategy Lab; ranks 2–10 saved strategies over one window by return, max drawdown, and per-bar Sharpe |
| Strategy walk-forward optimizer | `/v1/strategies/{id}/optimizations`, `/v1/strategy-optimizations...` (+ delete) | Strategy Lab; grid sweep of entry/exit thresholds with in/out-of-sample split and overfit delta; runs can be deleted |
| Synchronous strategy backtest | `POST /v1/strategy-backtests` | Strategy Lab, long-only and close-based |
| Paper trading | `POST/GET/PATCH/DELETE /v1/paper-portfolios` (+ `/{id}`, `/{id}/export`, `/{id}/fills/export`, `/{id}/stop`, `/{id}/reset`, `/{id}/duplicate`) | Strategy Lab; fills and positions persist across restarts; optional stop-loss, take-profit, and trailing-stop brackets exit a position from candle highs/lows; optional fee and slippage (bps) are booked on every fill; portfolio summary/positions/fills exportable as CSV/JSON (including fills-only export); portfolios can be renamed, reset (clears fills/position, keeps config), duplicated, or deleted |
| Paper portfolio analytics | `GET /v1/paper-portfolios/{id}/analytics`, `GET /v1/paper-portfolios/{id}/analytics/export`, `GET /v1/paper-portfolios/{id}/execution-quality` | Equity curve, max drawdown, win rate, profit factor, expectancy, average R, per-trade Sharpe, fees/slippage paid, and a buy-and-hold benchmark with alpha, charted beside the equity curve; exportable as CSV/JSON; execution-quality scorecard grades fill slippage/fee drag |
| Paper portfolio comparison | `GET /v1/paper-portfolios/comparison?ids=...` | 2–10 portfolios ranked by total return in one read; Strategy Lab has a comparison panel |
| Paper fills on the chart | `GET /v1/paper-fills?symbol=` | Market Data overlay draws the tenant's paper buys/sells at their fill price; toggle defaults off |
| Alert trigger markers on the chart | `GET /v1/trigger-markers?symbol=` | Market Data overlay draws the tenant's recent alert triggers at their fired value; toggle defaults off |
| Replay practice trading | `/v1/replay-sessions` (+ `/orders`, `/close`, delete) | Replay page; discretionary paper account filled at the replayed price with optional fee and slippage, one long position per session; sessions can be deleted with their orders |
| Manual portfolios | `/v1/portfolios` (+ rename, duplicate, positions/close/snapshots, portfolio export, positions import/export/clear), `POST /v1/portfolio-valuation`, `POST /v1/portfolio-risk`, `POST /v1/portfolio-rebalance`, `POST /v1/portfolio-drift`, `POST /v1/portfolio-stress`, `POST /v1/position-sizing`, `POST /v1/dca-simulator` | Portfolio page; holdings marked against the newest close, with concentration (top holding, HHI), historical VaR, and benchmark beta beside the valuation, plus saved valuation history snapshots (export/delete/clear), portfolio and positions exportable as CSV/JSON, positions importable from JSON (upsert by symbol/side) or cleared in bulk, an equal-weight rebalance planner, a drift report, and a market-wide/per-symbol stress-test simulator, and renameable in place; Strategy Lab has an ATR-based paper position sizing calculator; the Portfolio page also has a DCA vs lump-sum simulator (periodic buys with fees, contribution ledger, equity curve, and equal-total lump-sum benchmark) |

## 6. Market copilot

Tenant-owned conversations over the market-data tools, served by `command-service` with the LLM configuration (`LLM_*`):

- `POST/GET /v1/copilot/conversations`, messages, SSE-streamed turns.
- Each model call is metered in the per-tenant daily usage ledger and refused past the configured token/cost limits.
- `GET /v1/copilot/usage?days=` reads that ledger into a zero-filled daily token/cost series with window totals, active days, and today's budget remaining; the Copilot page's **Usage** modal renders totals, budget bars, a daily token chart, and a recent-day table.
- Draft write proposals are stored and only executed by an explicit confirm route (cancel supported).

## 7. Identity, edge, and administration

| Capability | Notes |
| --- | --- |
| Keycloak OIDC login | RS256 JWT validation in non-development use; `tenant_id` claim becomes the tenant identity |
| Development tenant bypass | `X-Tenant-Id` accepted only with `DEV_MODE=true` in an explicitly development environment |
| Internal service authentication | Shared `INTERNAL_AUTH_TOKEN`; downstream services reject requests that bypass the gateway |
| Rate limiting | Redis-backed at the gateway |
| SSE authorization | Short-lived, tenant- and series-bound stream tokens |
| Frontend auth | OIDC PKCE login (`/login`, `/callback`) and session refresh |

## 8. Frontend pages

| Route | Page | Purpose |
| --- | --- | --- |
| `/` | Dashboard | Watchlist grid with live prices, top movers, the Fear/Greed sentiment card, and the volume/change market-map treemap |
| `/market-data` | Market Data | Charts, indicators, studies, depth, liquidations, notes, workspaces |
| `/screener` | Screener | Ranked rows, correlation/clusters, divergence radar, data quality, momentum rotation heatmap, funding arbitrage, pattern stats, saved screens |
| `/radar` | Radar | Live anomaly feed, turn a hit into an alert rule |
| `/replay` | Replay | Paced historical playback with optional rule triggers |
| `/strategy-lab` | Strategy Lab | Strategies, backtests, paper portfolios |
| `/portfolio` | Portfolio | Manual holdings and valuation |
| `/copilot` | Copilot | LLM chat with drafts |
| `/watchlists` | Watchlists | Watchlist CRUD with concentration warning |
| `/alert-rules` | Alert Rules | Rule builder, templates, backtests, optimizer |
| `/triggers` | Alert Triggers | Trigger history and insights |
| `/notifications` | Notifications | Channels, routing, quiet hours, digests, market digest |
| `/admin` | Admin | Market symbols and admin operations |
| `/health` | Health | Service health |
| `/share/:token` | Shared View | Public signed snapshot |
| `/login`, `/callback` | Auth | OIDC login flow |

**Global command palette (Cmd/Ctrl+K).** The `CommandPalette` (mounted once in the app `Layout`, with a sidebar/mobile-header trigger) fuzzy-searches static pages and actions plus the tenant's symbols, watchlists, alert rules, portfolios, and strategies, with full arrow-key/Enter/Escape navigation. Symbol hits deep-link to `/market-data?symbol=…` (Market Data reads the parameter on mount and also listens for an in-app set-symbol event when already open). The scoring/grouping logic is pure in `frontend/src/lib/palette.ts`; the palette aggregates existing list endpoints and adds no backend route.

---

## Not implemented (checked December 21, 2026)

These are boundaries worth knowing before a request assumes otherwise:

- **No live order execution.** Trading is paper trading and a manual portfolio journal; the platform never places an order.
- **No client WebSocket endpoint.** Live updates are SSE only.
- **No FX conversion or USD/USDT blending.** Coinbase USD series and Binance USDT series stay separate (`BTCUSD` vs `BTCUSDT`).
- **Liquidations come from Binance USD-M only.** Coinbase has no forced-order feed in the pipeline.
- **No liquidation or book-imbalance alert comparators yet.** They are open roadmap items; the reads exist, the rule comparators do not.
- **No options, on-chain, or order-book delta data.** Depth is periodic complete snapshots, not deltas.
- **Analytics are close-based.** No intrabar path, fill, or slippage simulation.
- **Production deployment is not verified.** The Swarm/Kubernetes assets exist but have not run against a live cluster (see [roadmap](roadmap.md)).
