# Roadmap and review findings

Status reviewed on **November 15, 2026** against the checked-in source and deployment configuration. Checkboxes describe repository evidence, not production verification. No test suites or deployments were run for this review.

**Update, November 29, 2026 (ingestion):** HP-3's remaining delivery slice is implemented. Setting `INGEST_WEBSOCKET_ENABLED=true` switches ingest-service from REST polling to the Binance `aggTrade` and Coinbase `matches` WebSocket trade streams, with per-connection subscription sets, chunked Binance connections, reconnect with exponential backoff, and one tick per symbol per second so the pipeline's per-second dedupe key still means something. Trade cursors are now persisted in Redis under a provider and series key: a restart resumes from the last counted trade instead of re-seeding from the newest one, so the REST poller recovers downtime trades instead of skipping them. The protobuf `Candle` gained `buy_volume`, and the candle REST read, CSV/JSON export, gRPC response, and SSE candle event all carry it, ending the split where taker volume existed in ClickHouse but not in the client contract. Still open in HP-3: large-print trade markers and a documented comparison of the venues' trade semantics beyond the taker-side field.

**Update, November 29, 2026:** HP-6 composite rules and HP-7 notification routing are implemented and documented. Commit `c14ba79` shipped the AND/OR/NOT rule contract and evaluation, tenant-owned notification channels with encrypted secrets, per-rule routing, quiet hours, digests, delivery history, and the `Notifications` page, with service, gateway, and frontend tests, but no documentation changes; this entry and the HP-6/HP-7 sections below record that work, and `docs/API.md` now documents the composite create shape and the notification routes. HP-1 through HP-8 are now all delivered except HP-3's WebSocket trade-stream slice.

**Update, November 28, 2026:** the roadmap now carries a **Product feature priorities** section (HP-1 through HP-8), all tracked as high priority. **HP-1, rule backtesting, HP-2, cross-venue spreads, HP-4, the market screener, HP-5, the multi-series live tape, and HP-8, batched indicators, are implemented** — see the annotated entries for the routes, tables, worker, metrics, batching, screener semantics, streaming, and spread design. HP-3 is partially delivered (its trade-API slice; WebSocket streams remain), and HP-6 and HP-7 remain proposals: none of the routes, tables, indicators, or UI described for them exist. The November 15 findings below are unchanged and remain the correctness and production-operations record.

**Update, November 27, 2026:** alert-service rolling close history is now persisted. Every `candle_updated` event upserts its close into the `price_history` table (migration `0006_price_history`), writes prune each series to `PRICE_HISTORY_MAXLEN`, and startup hydrates the comparator windows from PostgreSQL instead of starting warm. Closes are keyed by tenant as well as symbol and interval, and an administrator with the Keycloak `admin` realm role can queue a backfill from the new Admin page: `POST /v1/admin/price-history/backfill` returns `202` with a persisted job, an alert-service worker fetches a bounded candle range from query-service and records progress in `backfill_jobs`, and the page polls the job list until it succeeds or fails.

**Update, November 27, 2026:** ingest-service now reports source coverage. Each provider poll returns the ticks it priced plus a reasoned miss for every requested symbol it could not price, the scheduler logs empty and partial batches with the missing symbols, and the metrics server exports `cryptoscope_ingest_fetch_total{source,outcome}`, `cryptoscope_ingest_ticks_fetched_total`, `cryptoscope_ingest_missing_symbols_total{source,symbol}`, and `cryptoscope_ingest_last_success_timestamp_seconds`. A batch where every symbol failed is no longer indistinguishable from a healthy empty poll.

**Update, November 27, 2026:** malformed tick payloads are no longer dropped silently. The stream processor copies them to `market.ticks.dlq` with their source topic, partition, offset, key, and parse error, and commits the source offset only after that copy is durable; a failed dead-letter publish leaves the message uncommitted for redelivery.

**Update, November 27, 2026:** Coinbase ticks are now published under the quote they were priced in (`BTCUSD` for the `BTC-USD` product) instead of the requested `BTCUSDT` symbol, so USD and USDT quotes no longer blend into one candle series.

**Update, November 27, 2026:** internal service authentication is implemented. The gateway presents a shared `INTERNAL_AUTH_TOKEN` on every request it proxies to the query (HTTP and gRPC), command, and alert services, and those services reject requests that do not carry it with `401`, so the tenant headers they trust can only arrive through the gateway. The token is required in production (mounted as a secret file, at least 16 characters), the Kubernetes secret and Deployment env wiring carry it, the Compose stack publishes the internal service ports on loopback only, and the existing Kubernetes NetworkPolicies already admit ingress only from the gateway and Prometheus. Details are in the annotated P1 entry below.

**Update, November 27, 2026:** `docs/production-topology.md` now documents the supported production topologies and secret delivery for both Swarm and Kubernetes, written from the checked-in files and a `kubectl kustomize` render of both overlays rather than from the previous prose. Writing it surfaced configuration gaps in the Kubernetes path that were not recorded before, listed under delivery priority 3.

**Update, November 26, 2026:** alert-service tenant enforcement is implemented and covered by route tests, ingestion dedupe now represents successful publication and is covered by a publish-failure retry test, the gateway allows `Idempotency-Key` in CORS preflight with a preflight test, and SSE now uses tenant-bound short-lived stream tokens with per-series fan-out and isolation tests, and gateway candle export serves real CSV and JSON downloads (see the annotated entries below). The staging overlay no longer enables the auth bypass: the gateway accepts `DEV_MODE=true` only in an explicitly development environment, and staging runs with `DEV_MODE=false` and `CRYPTOSCOPE_ENV=staging`, so it requires Keycloak like production. Local setup documentation now points at the existing `.env.example`, which already carries the shared PostgreSQL DSN; the external `shared-services-network` and shared PostgreSQL service remain prerequisites. The remaining findings and priorities are unchanged.

## Current capability

The repository contains application paths for polling Binance/Coinbase, producing Kafka ticks, creating interval candles, querying candle and symbol coverage, managing watchlists and alert rules, evaluating alert triggers, sending optional notifications, and presenting the data through a React SPA. Ingestion classifies every provider poll as success, partial, empty, or error and records the symbols it could not price. Alert evaluation keeps its rolling closes in PostgreSQL and can rebuild one series from historical candles through an admin-only backfill. The gateway supports Keycloak JWT validation, rate limiting, tenant propagation, and a tenant-bound SSE candle stream authorized by short-lived stream tokens. Every gateway-to-service request also carries a shared internal token that the downstream services verify, so their tenant headers are only trusted on that path. The local Compose file relies on external PostgreSQL/network setup and is not a self-contained stack.

Alert rules can also combine conditions: an AND/OR/NOT tree over up to five symbols, stored with a schema version, evaluated only when every referenced series has a current candle, and replayable as a backtest. Notifications are routed per rule to tenant-owned channels (email, Slack, Telegram, webhook) whose secrets are encrypted in the database, with quiet hours that defer delivery and an optional daily digest; triggers and their queued deliveries are written together so a failing channel cannot drop a trigger.

Kubernetes and Swarm deployment definitions exist, but their presence does not establish a complete or secure production deployment. Kubernetes base manifests expect external infrastructure/secrets, the staging overlay now runs with gateway authentication enabled, and the Swarm file wires external services and secrets. Resolve the findings below before exposing a multi-tenant deployment.

Rule backtesting (HP-1) is implemented: a rule's parameters are snapshotted, replayed over stored candles by a background worker, and returned as close-based metrics, with a Test action and a trigger-marked candle chart on the Alert Rules page. Batched indicators (HP-8) are implemented: query-service computes a list of series from one candle read, the gateway exposes the batch, and the Market Data page fetches every indicator in one request. The market screener (HP-4) is implemented: one tenant-scoped request returns every tracked symbol with trailing 1h/24h/7d returns, RSI, ATR-normalized volatility, and volume and return z-scores against each symbol's own recent distribution, ranked deterministically and flagged at a configurable sigma threshold. Multi-series streaming (HP-5) is implemented: a stream token covers up to 20 symbols on one interval, one SSE connection carries the whole set, and the Dashboard watchlist grid updates from it. HP-3 is complete except large-print trade markers and a fuller cross-venue trade-semantics write-up. Its remaining open question is whether to keep REST polling as the default now that WebSocket streams exist.

## Product feature priorities (high priority, proposed November 28, 2026)

HP-1, HP-2, HP-4, HP-5, and HP-8 are implemented, and HP-3's trade-API slice is delivered. HP-6 and HP-7 are **proposed** features: no route, schema, migration, indicator, or UI described for them exists in the repository. All eight are recorded as high priority; the numbering is the recommended build order rather than a strict ranking. Each item names the existing code it reuses so the work stays inside the current architecture (gateway edge, tenant-scoped services, ClickHouse candles, PostgreSQL rule state).

| # | Feature | Effort | Reuses |
| --- | --- | --- | --- |
| HP-1 | Strategy Lab: backtest an alert rule against stored history (**implemented November 28, 2026**) | Medium | alert-service evaluator, `backfill_jobs` worker pattern, ClickHouse candles |
| HP-2 | Cross-venue spread monitor (`BTCUSD` vs `BTCUSDT`) (**implemented November 28, 2026**) | Medium | `price_history`, alert evaluator, the separated USD/USDT series from November 27 |
| HP-3 | Trade-stream ingestion: real volume and order flow (CVD) (**implemented November 29, 2026**) | Large | ingest-service sources/scheduler, stream-processor aggregator, ClickHouse candle schema |
| HP-4 | Market screener with relative strength and anomaly badges (**implemented November 28, 2026**) | Medium | query-service ClickHouse reads, Market Data page |
| HP-5 | Multi-series live tape and live watchlist grid (**implemented November 28, 2026**) | Medium | gateway `StreamHub`, stream tokens, `useCandleStream` |
| HP-6 | Composite (multi-condition, multi-symbol) alert rules (**implemented November 28, 2026**) | Medium | `evaluation.py` comparators, command-service rule schema |
| HP-7 | Per-rule notification routing, quiet hours, daily digest (**implemented November 28, 2026**) | Small | `notify.py` channels, alert-service trigger path |
| HP-8 | Market Data page: batched indicator request and overlay chart (**implemented November 28, 2026**) | Small | query-service indicator surface, `MarketData.tsx` |

HP-1 through HP-8 are done. HP-3 delivers real volume, a taker split, CVD and taker-buy share from exchange trades, opt-in WebSocket trade streams with durable Redis cursors, and `buy_volume` through the candle contract; only large-print trade markers and a fuller cross-venue semantics write-up remain inside it.

### HP-1 — Strategy Lab: backtest an alert rule against stored history (implemented November 28, 2026)

**Goal:** let a tenant validate a rule against past candles instead of waiting days for it to fire (or never fire).

**Scope:**
- Replay the rule's comparator over a bounded ClickHouse candle range fetched through query-service, reusing the pure `evaluate()` function and honoring `cooldown_seconds` and warm-up.
- Persist runs in a `backtest_runs` table mirroring `backfill_jobs` (status, progress, lease, cancellation, retry) and run them on the existing SKIP-LOCKED worker.
- Routes: `POST /v1/alert-rules/{rule_id}/backtests` (requires `Idempotency-Key`), `GET /v1/alert-rules/{rule_id}/backtests`, `GET /v1/backtests/{run_id}`. Tenant from the gateway identity only; another tenant's run is `404`.
- Metrics: trigger count and frequency, forward return at +1h/+4h/+1d after each trigger, maximum adverse excursion, longest quiet period, and bars needed for warm-up.
- UI: a "Test this rule" action on the Alert Rules page with a result card, plus trigger timestamps plotted on the candle chart.

**Constraint:** evaluation is close-based. Candles are built from polled price snapshots, so intrabar path is unknown; the UI and the run record must say so and must not imply stop-loss or fill simulation.

**Done when:** a fixed range and rule produce deterministic metrics, cross-tenant runs are invisible, and the close-only limitation is stated in the API response and the UI.

**Implemented November 28, 2026:** the rule's parameters are snapshotted into the new `backtest_runs` table (migration `0008_backtest_runs`) at queue time, so a later rule edit or deletion cannot change a stored result. `POST /v1/alert-rules/{rule_id}/backtests` returns `202` with the run, a SKIP-LOCKED alert-service worker claims it with a 15-minute lease, fetches the bounded range from query-service, and records the metrics as JSONB; `GET /v1/backtests?rule_id=` and `GET /v1/backtests/{run_id}` expose the results to the same tenant only. Replay reuses `evaluate()` and the live cooldown semantics, measured on candle open times, and reports trigger count, the most recent 200 trigger timestamps, mean and win rate at +1h/+4h/+1d, worst adverse close move, longest quiet period, and the closes needed for warm-up. The replay is bounded by `PRICE_HISTORY_MAXLEN` like the live engine, so `window_fits_history` flags a rule whose window needs more closes than the engine keeps (for example a 24-hour window on 1m candles) instead of flattering it. Ranges above 5,000 bars are rejected at queue time. The Alert Rules page gained a lookback selector, a per-rule Test action that polls the run, and a metrics card that states the evaluation is close-based. It also plots the triggers on a candle chart: the chart requests the last 300 bars of the replayed window from query-service and marks each trigger on the candle open time that produced it, labelled with how many of the run's triggers fall inside the charted range so triggers outside it are not mistaken for missing data. A queued or running run can be cancelled, and a failed run can be retried in place over the same snapshotted parameters and window; terminal runs are rejected as conflicts. Tests cover the replay metrics and cooldown, worker success and failure, tenant scoping, validation, cancellation, and retry across the routes, the store transitions against real PostgreSQL, the gateway proxies, and the page's backtest flow.

### HP-2 — Cross-venue spread monitor (`BTCUSD` vs `BTCUSDT`)

**Goal:** turn the corrected quote separation into a feature only this data model can offer: alert when Binance's USDT price and Coinbase's USD price diverge beyond their normal range.

**Scope:**
- A paired-series rule type with comparators such as `spread_above`, `spread_below`, and `spread_zscore_above`, evaluated over two tenant-scoped series in `price_history` (both legs keyed by tenant, symbol, interval).
- Baseline from the pair's own rolling distribution (for example 30 days), reported in basis points so the number is comparable across assets.
- Trigger payload carries both legs, the spread, and the percentile; a spread chart with a percentile band on the Market Data page.
- Candles stay unmodified: no FX conversion and no blending of the two series is introduced by this feature.

**Constraint:** ticks arrive from independent polls, so the legs can be misaligned or one leg can be missing. A rule must evaluate only aligned timestamps and must never fire on a missing leg; coverage gaps are surfaced, not interpolated.

**Done when:** a spread rule fires only on aligned closes, a missing leg suppresses the trigger, and cross-tenant series can never form a pair.

**Implemented November 28, 2026:** the shared comparator vocabulary gained `spread_above`, `spread_below`, and `spread_zscore_above`, which require a `symbol_b` and reject `window_seconds`. `alert_rules` and `alert_triggers` carry the optional second leg (migration `0009_alert_rule_spread`), command-service validates the pairing and publishes it, and the Alert Rules page can create such a rule with a quote-symbol selector. `evaluate_spread` pairs the two series by candle open time, converts to basis points relative to the quote leg, and computes the z-score against the pair's retained aligned spreads; the engine evaluates only when both legs' newest candle has the same open time, so a missing or older leg suppresses the trigger instead of comparing a stale price. Both legs are read from the same tenant's history, so a cross-tenant pair cannot form. Triggers record `symbol_b` and the compared value. Cross-venue backtests are rejected with `422`. The Market Data page gained a spread view: choosing a quote venue reads that venue's candles from the same tenant-scoped endpoint, pairs only identical `open_time_ms` values, and draws the bps spread with a zero line and a p10–p90 band plus the newest spread's percentile rank; the card states how many unaligned candles were skipped and that the band summarizes the loaded window rather than a stored baseline. Still open: a percentile-based comparator, a baseline longer than the retained close window, and spread-rule backtesting.

### HP-3 — Trade-stream ingestion: real volume and order flow

**Goal:** replace price-only polling with trade streams so candles carry real volume and the platform can compute order-flow signals.

**Context:** Binance uses `/api/v3/ticker/price`, which returns no volume, so Binance ticks carry `Volume: 0`; Binance-backed candle volume, OBV, and VWAP are therefore degenerate today. Coinbase's `/products/{id}/ticker` does return volume. This is the data foundation for anything volume-based.

**Scope:**
- Consume exchange trade or aggregate-trade WebSocket streams (or a documented `ticker/24hr` stopgap), with per-symbol subscription management, reconnect/backoff, and the existing Redis claim/confirm/release dedupe semantics preserved.
- Emit true volume and keep `TradeCount` meaningful; add a taker buy/sell split so cumulative volume delta can be computed.
- New `cvd` indicator and an order-flow panel (buy/sell pressure, large-print markers) on the candle chart; document that the two venues' volume semantics differ.

**Constraint:** do not sum a rolling 24-hour volume field into each candle — the aggregator adds `tick.Volume` per observation, so a rolling provider figure would inflate bars unpredictably. Interval volume must come from trades or be a documented delta between snapshots.

**Done when:** Binance-series candles report non-zero interval volume, reconnect and replay are covered by tests, offsets commit only after durable handling, and the source semantics are recorded in the architecture and API docs.

**Implemented November 29, 2026 (WebSocket streams, durable cursors, candle contract):** `internal/source/binance_ws.go` and `coinbase_ws.go` subscribe to the public `aggTrade` and `matches` feeds behind an optional `INGEST_WEBSOCKET_ENABLED`, which replaces REST polling instead of running beside it. Each stream manages its own subscriptions (Binance combined streams split into chunks of 100 symbols, Coinbase a single `matches` subscribe per connection), reconnects with exponential backoff up to a cap plus jitter, refreshes its read deadline on every message so a silent socket is detectable, and closes cleanly on context cancellation. `internal/source/trade_batch.go` folds trades into one tick per symbol per second — the pipeline's dedupe key includes the second, so a finer cadence would drop volume — and the stream runner publishes completed seconds and drains the open one on shutdown. Trade cursors moved into the new `internal/cursor` package backed by Redis (`ingest:cursors:<provider>:<series>`), which both REST sources and both streams load and advance; a restart therefore resumes at the last counted trade, the REST poller recovers trades that happened while it was down, and a replayed trade cannot double-count volume. A cursor store failure is reported as a poll warning instead of dropping ticks. The protobuf `Candle` gained `buy_volume`, and the query-service REST read, CSV/JSON export, gRPC response, gateway candle response, gateway export, and SSE candle event all carry it, with older rows reporting `0`. Production validation requires `wss://` stream URLs when streams are enabled. Tests cover the batcher, both parsers, subscription messages, cursor skipping and persistence, cursor-store failure fallback, reconnect, runner flush and shutdown drain, config parsing and validation, the candle contract across REST/export/gRPC mapping, and the gateway candle, export, and SSE payloads.

**Implemented November 28, 2026 (trade-API slice, not WebSocket streams):** both ingesters now read trades instead of price snapshots — Binance `/api/v3/aggTrades` by aggregate-trade id (up to five 1,000-trade pages per poll, with leftover trades continuing on the next poll) and Coinbase `/products/{id}/trades` by `trade_id` — and fold each poll's new trades into one tick with base-asset `volume`, `buy_volume` (taker buy), and `trade_count`. One tick per poll keeps the Redis claim/confirm/release dedupe key meaningful, and the stream processor adds the per-observation fields to the candle, so Binance-backed candles finally carry non-zero interval volume and Coinbase no longer sums a rolling 24-hour ticker figure. ClickHouse gains `buy_volume` (added in place on existing tables), MongoDB archives the new fields, and the `candle_updated` event carries them. Query-service reads `buy_volume` and computes two new indicators: `cvd` (cumulative taker-buy minus taker-sell, window-relative) and `taker_buy_ratio` (taker-buy share in percent), batched with the rest; the Market Data page renders them in separate CVD and taker-share panes. Cursors are in memory and seeded from the newest trade on start, so a restart neither re-counts nor backfills downtime trades; a Coinbase burst above 1,000 trades per poll under-counts that interval and is logged. Implemented later, on November 29, 2026: WebSocket trade streams, durable cursors, and `buy_volume` on the candle contract. Still open: large-print trade markers and a documented comparison of the venues' trade semantics beyond the taker-side field.

### HP-4 — Market screener with relative strength and anomaly badges

**Goal:** move from "inspect one symbol" to "find what is interesting right now".

**Scope:**
- One tenant-scoped read returning every tracked symbol with 1h/24h/7d return, RSI, ATR-normalized volatility, and volume z-score, sortable and searchable, backed by a single ClickHouse query rather than N client calls.
- Anomaly badges when a return or volume observation exceeds a configurable sigma threshold against that symbol's own rolling distribution.
- Sparklines per row and a "top movers" block on the dashboard.

**Done when:** the page loads from one request, rankings are stable for a fixed time window, and the anomaly threshold is configurable and documented.

**Implemented November 28, 2026:** `GET /v1/screener` returns one row per tracked symbol from a single tenant-scoped ClickHouse scan (`screener_candles` groups the range by symbol in one query), and the gateway proxies it to query-service's HTTP surface with the shared internal token. Each row carries trailing 1h/24h/7d returns measured over time windows rather than bar counts, 14-period Wilder RSI, ATR as a percentage of the close, the latest bar's volume z-score, and the z-score of the newest 24-hour return against the symbol's own preceding returns. Anomalies are reported when either z-score is at or beyond `sigma` (default 2, accepted 0.5–5); the badge never appears for a metric with too little history, which reports `null` instead of guessing from a handful of samples. The read is padded by one bar so a window of exactly `days` still has a base candle for the longest lookback, `interval=1m` over the full 7-day window is rejected against a 5,000-bar cap, and rows are ranked by 24-hour return with the symbol as tiebreaker so a fixed window always ranks the same way. The new Screener page loads that single request, filters by symbol and re-sorts locally (nulls last) without refetching, shows a sparkline per row, and states that anomalies compare each symbol with itself rather than with other symbols. The Dashboard gained a Top Movers block built from the same ranked rows. Tests cover the return and z-score math, the padding and bar cap, null metrics on short history, threshold suppression, ranking stability, tenant scoping, the gateway proxy, and the page's single request, filtering, sorting, and threshold refetch.

### HP-5 — Multi-series live tape and live watchlist grid

**Goal:** stream more than one series per connection so a watchlist updates live instead of refreshing every 60 seconds.

**Scope:**
- Extend stream tokens from a single symbol/interval to a bounded symbol set (cap around 20), keeping the tenant and interval binding and the existing expiry and HMAC rules.
- `StreamHub` already polls each distinct tenant/symbol/interval subscription once; add per-series delivery for a set subscription.
- A live watchlist grid on the dashboard with per-row price, change, and sparkline from the stream.

**Done when:** one connection delivers several series, an out-of-set symbol is rejected at token mint time, and a client never receives a series it did not request.

**Implemented November 28, 2026:** `POST /v1/candles/stream-token` now accepts `symbols` (comma-separated, deduplicated, capped at 20) as well as the single-series `symbol`, and the signed payload carries the whole set, so one token authorizes one tenant, one interval, and the requested symbols. A malformed, empty, or oversized set is rejected with `400` at mint time and the single-series contract still works. `GET /v1/candles/stream` accepts `symbols`, resolves the set from the token when the parameter is omitted, and rejects any symbol outside the signed set with `401`; each connection registers one `streamSeries` per symbol, the hub polls every distinct series once per tick, and delivery is checked per series so a client never receives a series it did not request. Tokens carry a contract version, so a token minted for the old single-symbol shape fails verification instead of being reinterpreted. `StreamHub` also re-reads the bar that is still open (its read window starts one interval before the cursor), because an in-progress candle is rewritten in place and a poll that asked only for newer bars stayed silent until the interval closed. On the frontend, `useSeriesStream` opens one EventSource for a symbol set, routes each event to its own symbol, replaces an updated bar in place, and ignores symbols it did not request; the Dashboard watchlist became a live grid with per-row price, last-bar change, and sparkline, seeded from the screener's 1h closes and capped at the gateway's 20-series limit with the omitted count shown. Go tests cover set minting, dedupe and the cap at both mint and connect, subset verification, narrowing a signed set, version rejection, per-series delivery, per-bar refetch, out-of-set rejection, and token-only connection; frontend tests cover the single-connection set token, per-symbol routing, bar replacement, reconnecting with the same set, clearing stale series when the set changes, the cap, an empty watchlist, and the Dashboard seeding its grid from screener rows.

### HP-6 — Composite (multi-condition, multi-symbol) alert rules

**Goal:** express conditions like "ETHUSDT drops 3% and BTCUSDT is flat" or "RSI(1h) above 70 and price crossed below the 20-day high".

**Scope:**
- An AND/OR/NOT expression tree over the existing comparators, with stable serialization and a schema version so stored rules remain readable.
- Evaluation composes existing pure comparator functions over each component series; no new datastore.
- UI builder that still offers the existing templates as single-node rules.

**Constraint:** rules must stay bounded in cost — cap node count and distinct series per rule, and keep evaluation non-blocking on the candle event path.

**Done when:** single-node rules remain byte-compatible with the current schema, composite evaluation is covered by cross-symbol tests, and per-rule cost limits are enforced at create time.

**Implemented November 28, 2026:** `libs/python/cryptoscope_shared/expressions.py` owns the tree contract both services share — `condition`, `and`, `or`, and `not` nodes, canonical JSON serialization, `schema_version = 1`, and create-time cost limits (10 nodes, depth 3, 2–6 children per `and`/`or`, one child per `not`, 5 distinct symbols). `POST /v1/alert-rules` accepts either the flat trio or an `expression`, never both. A composite rule keeps its flat `symbol`/`comparator`/`threshold` columns mirroring the tree's first condition so listings, cooldowns, and older clients keep working, and stores the tree in `alert_rules.expression` (migration `0010_alert_rule_expression`) with its `schema_version`. Single-condition rules stay byte-compatible: `expression` is NULL and `schema_version` is 1. The alert engine evaluates a composite rule when any referenced series receives a candle event, waits until every referenced series has a current candle instead of comparing a stale or missing leg, and stores the tree plus the condition that fired on the trigger. Backtests replay a composite tree over each referenced series aligned on bar open times, and the Alert Rules page gained an AND/OR/NOT builder that still offers the built-in templates as single-node rules. Tests cover canonicalization and the cost limits, persistence and idempotency, cross-symbol evaluation and warm-up, suppression while a series is missing, and composite backtests.

### HP-7 — Per-rule notification routing, quiet hours, and a daily digest

**Goal:** stop treating notifications as one global fan-out: let each tenant route specific rules to specific channels, mute them in quiet hours, and receive an overnight digest.

**Scope:**
- Channel configuration per tenant and optional per rule (email, Slack, Telegram, generic webhook already exist in `notify.py`), with secrets stored per tenant rather than only in process env.
- Quiet hours that suppress delivery but never suppress trigger persistence; a digest summarizing suppressed triggers.
- Delivery attempts recorded so a failed channel is visible instead of only logged.

**Constraint:** dispatch stays off the evaluation path — a slow or failing channel must never delay or drop a trigger write.

**Done when:** one rule can target one channel, quiet hours defer rather than discard, digest contents match persisted triggers, and channel secrets are tenant-scoped and never logged.

**Implemented November 28, 2026:** notification channels, per-rule routing, quiet hours, digests, and delivery history are tenant-scoped alert-service records (migration `0011_notification_routing`). `notification_channels` stores `email`, `slack`, `telegram`, and `webhook` channels with a public config (email recipients, Telegram chat id) and a write-only secret encrypted with `NOTIFICATION_SECRET_KEY`; responses expose only `secret_configured`, and a channel that needs a secret is rejected with `422` when the key is unset. `alert_rule_channels` routes a rule to up to 20 channels, and a rule without routing keeps the previous global fan-out. A trigger and its queued deliveries are written in the same transaction, so a slow or failing provider can never delay or drop a trigger; a worker dispatches the outbox, records every attempt in `delivery_attempts`, and retries with backoff. Quiet hours and the digest schedule are pure functions in `app/domain/notifications.py` evaluated in the tenant's timezone, so they are tested against fixed clocks; quiet hours hold a delivery until the window ends instead of discarding it, and a digest sends the held triggers once per tenant, channel, and date into `notification_digests`. The `Notifications` page manages channels, routing, quiet hours, digests, delivery history, and attempts. Tests cover quiet-hours and digest timing, secret encryption and redaction, routing, worker deferral and digest dispatch, and tenant scoping across the routes.

### HP-8 — Market Data page: batched indicator request and overlay chart

**Goal:** remove the N-request, N-panel indicator page that costs 18 calls per refresh and is hard to read.

**Scope:**
- Add a batched read to query-service and the gateway (for example `types=sma,ema,rsi` with a cap around 20) that returns each series in one response, with per-type validation and the existing period semantics.
- One chart with overlay toggles and separate panes only where scale requires it (RSI, MACD), instead of a panel per indicator.
- Keep single-type requests working for existing clients.

**Done when:** the page issues one indicator request per refresh, unknown types are rejected, and the existing single-type contract is unchanged.

**Implemented November 28, 2026:** `GET /v1/indicators/batch` takes a comma-separated `types` list (empty, unknown, or more than 20 types are rejected before the candle read, with `422` to match the single-type route) and returns `{"series": {type: [{time_ms, value}]}}` computed from one query-service candle fetch. The gateway proxies the path to query-service's HTTP surface with the shared internal token, configured by `QUERY_SERVICE_HTTP_ADDR` in Compose, the production Compose file, and the Kubernetes gateway manifest; the existing NetworkPolicy already admits gateway traffic to port 8001. The Market Data page now makes one indicator request per refresh instead of 18, overlays the price-scale series (SMA, EMA, Bollinger bands, VWAP) on the candle chart, and groups the rest into Momentum (RSI, Stochastic, Williams %R, CCI, ROC), MACD, Volatility (ATR, volatility), and OBV panes. Checkboxes toggle what is drawn without refetching, and the single-type route and its response shape are unchanged. Tests cover the batched read's single fetch and validation in query-service, the gateway proxy with the internal token and tenant header, and the page issuing one request and regrouping the series.

## Prioritized confirmed bugs

### P1 — Internal services trusted gateway headers without authenticating the gateway (resolved November 27, 2026)

After tenant scoping moved into the services, the gateway-forwarded `X-Tenant-Id` became an authorization input. Nothing in the query, command, or alert service verified that a request actually came from the gateway, so any caller that could reach ports 8001/9001, 8002, or 8003 directly could present an arbitrary tenant identity and read or write that tenant's data. Compose also published those ports on the host and placed every container on one flat network.

**Resolution:** authenticate the gateway to the services with a shared token that every service verifies, and keep the ports off untrusted networks.

**Resolved November 27, 2026:** `cryptoscope_shared.internal_auth` adds an ASGI middleware that compares the `X-Internal-Auth` header in constant time and rejects mismatches with `401`, leaving `/healthz` open for orchestrator probes. The gateway sends `INTERNAL_AUTH_TOKEN` with every proxied command and alert request and as gRPC metadata to query-service; query-service validates it on both surfaces through a server interceptor. The gateway strips any client-supplied `X-Internal-Auth` header before proxying so a caller cannot smuggle its own value. Settings require the token from a mounted `INTERNAL_AUTH_TOKEN_FILE` with at least 16 characters when `CRYPTOSCOPE_ENV=production`, and an unset token keeps the check disabled only for local development. Compose binds the three service ports to `127.0.0.1`, the Swarm and Kubernetes definitions inject the token from their secret stores, and the existing NetworkPolicies already restrict ingress to the gateway. Python and Go tests cover the middleware, the gRPC interceptor, the proxied header, header stripping, and production validation.

These were found by static inspection. The documentation change records them; it does not change runtime code.

### P1 — Alert routes do not enforce tenant ownership (resolved November 26, 2026)

`services/alert-service/app/api/routes.py` accepts optional caller-supplied `tenant_id` filters for listing rules and triggers. The gateway forwards the authenticated tenant in headers, but the alert routes do not derive scope from that identity. `get_alert_rule`, `acknowledge_trigger`, and `clear_triggers` query or mutate records without tenant predicates. A caller with a valid account can supply another tenant ID to read its lists, fetch a rule by ID, acknowledge another tenant's trigger, or delete trigger history across tenants. The service routes are reachable through authenticated gateway paths, so gateway authentication alone does not prevent this.

**Resolution:** require a trusted tenant identity at the alert-service boundary (or an equivalent verified internal contract), remove caller-selected tenant filters from public routes, and include tenant ID in every select/update/delete predicate. Add cross-tenant route tests for list, detail, acknowledge, and clear operations.

**Resolved November 26, 2026:** `app/api/deps.py` resolves the tenant from the gateway-forwarded `X-Tenant-Id` header and rejects a missing or non-UUID identity with `401` (tenant columns are UUIDs). All list/detail/acknowledge/clear routes scope by that identity, the public `tenant_id` query filter is gone, and another tenant's rule or trigger yields `404`. `tests/test_routes.py` covers list, detail, acknowledge, and clear across tenants. Because the header is trusted, keep the service reachable only through the gateway; that boundary requirement remains open under delivery priority 1.

### P1 — Failed Kafka publish can permanently suppress an ingested tick (resolved November 26, 2026)

`services/ingest-service/internal/pipeline/pipeline.go` called `Deduper.FirstSeen` before publishing. `libs/go/idempotency/idempotency.go` committed the key immediately with `SETNX`; ingestion configures a 24-hour TTL. If Kafka publish failed, a later scheduler retry saw the key and skipped the tick even though it was never published.

**Resolution:** make dedupe state represent successful publication, use a claim/complete or pending-state protocol, or use a transactional/outbox approach. Preserve concurrent duplicate protection and cover the publish-failure retry path.

**Resolved November 26, 2026:** the store now uses a token-guarded claim/confirm/release protocol. `Claim` reserves the key with `SETNX` for a 30-second in-flight window and rejects concurrent claimants; `Confirm` marks it completed for the configured 24-hour TTL only while the claim token still owns it; `Release` deletes only that token's reservation. The pipeline confirms after a successful Kafka publish and releases the claim on publish failure, so the next poll republishes the tick instead of skipping it. Confirm and release compare the token inside Lua scripts, so a stale worker cannot overwrite or delete a newer reservation. `TestProcessPublishFailureDoesNotSuppressRetry` covers failure, retry, and post-success dedupe.

### P1 — SSE does not serve the requesting tenant or market series (resolved November 26, 2026)

`services/api-gateway/internal/gateway/stream.go` polled ClickHouse with an empty tenant ID, hardcoded `BTCUSDT` and three intervals, and broadcast every candle to every connected client. It did not read the authenticated tenant, requested symbol, or requested interval. In addition, browser `EventSource` cannot attach the Bearer token stored by the frontend, so the authenticated production gateway rejected the connection.

**Resolution:** define a tenant-bound stream request contract, authorize it using a transport that supports credentials (or a short-lived stream token), query only the authenticated tenant and requested series, and cover reconnect and isolation behavior.

**Resolved November 26, 2026** (single-series contract; superseded by HP-5 on November 28, 2026, which bound a token to a set of up to 20 symbols on one connection): the gateway now issues HMAC-SHA256 stream tokens at `POST /v1/candles/stream-token`; each token is bound to one tenant, symbol, and interval and expires after `STREAM_TOKEN_TTL_SECONDS` (default 60). `GET /v1/candles/stream` accepts the token in its query string (or a Bearer header for non-browser clients), rejects mismatched series and expired tokens with `401`, and takes tenant identity from the token rather than request headers. `StreamHub` now polls each distinct tenant/symbol/interval subscription once per tick and delivers candles only to clients subscribed to that series; the hardcoded `BTCUSDT` broadcast and wildcard CORS origin are gone. The frontend hook mints a fresh token per connection attempt, so reconnect backoff and token refresh work together. Go tests cover token tampering, expiry, series binding, route authentication, and cross-tenant fan-out; the frontend hook tests cover token URL construction and reconnection. Stream tokens still appear in query strings, so access logs must not record query parameters beyond the 60-second lifetime.

### P2 — Production browser writes fail CORS preflight (resolved November 26, 2026)

`services/api-gateway/internal/gateway/security.go` allows `Content-Type`, `Authorization`, and tenant headers, but omits `Idempotency-Key`. The frontend adds that header to every non-GET request in `frontend/src/api/client.ts`. A browser frontend on a separate allowed origin will preflight these requests and refuse to send them because the required header is not listed in `Access-Control-Allow-Headers`.

**Resolution:** allow `Idempotency-Key` and test preflight with the exact headers used by the frontend.

**Resolved November 26, 2026:** the CORS middleware lists `Idempotency-Key` in `Access-Control-Allow-Headers`, and `TestCORSPreflightAllowsFrontendWriteHeaders` in `internal/gateway/security_test.go` drives an `OPTIONS` preflight with the headers the frontend sends (`content-type`, `authorization`, `idempotency-key`) and asserts each is allowed along with `POST`.

### P2 — Gateway candle export ignores the requested format

`services/api-gateway/internal/gateway/gateway.go` implements `/v1/candles/export` by fetching candles and returning JSON with a `format` field. It does not emit CSV or delegate to query-service's CSV implementation. A `format=csv` request therefore receives JSON.

**Resolution:** implement the gateway response serialization and content headers for both formats, or proxy to the query-service export route; test downloaded CSV and JSON responses.

**Resolved November 26, 2026:** `/v1/candles/export` now serializes the query-service candles itself. `format=csv` (the default) returns `text/csv; charset=utf-8` with the `open_time_ms,open_time,open,high,low,close,volume` header matching the query-service export, `format=json` returns a flat JSON array with an ISO-8601 `open_time`, and both set `Content-Disposition` with a sanitized `<symbol>_<interval>_candles.<format>` filename. An unknown format returns `400`. Gateway tests cover CSV and JSON downloads, the empty-result shapes, tenant-scoped query arguments, and the unsupported-format rejection.

## Other correctness and reliability work

- **P2 — Clean-checkout Compose startup is not self-contained.** `docker-compose.yml` requires `CLICKHOUSE_USER`, `CLICKHOUSE_PASSWORD`, `MONGO_ROOT_USERNAME`, `MONGO_ROOT_PASSWORD`, and `POSTGRES_DSN`, references an external `shared-services-network`, and assumes PostgreSQL is already running there. The repository now ships `.env.example`, but it does not define a Postgres service in this Compose file. Either include PostgreSQL and an example local environment/network setup, or provision/document the shared dependency as an explicit prerequisite. Ensure first-run instructions work from a clean checkout.

**Partially addressed November 26, 2026:** the existing `.env.example` is now referenced by the setup docs and satisfies the Compose file's required values (verified with `docker compose config`). The external `shared-services-network` and the shared PostgreSQL instance remain deliberate prerequisites; the Compose file intentionally does not provide PostgreSQL, so first-run setup still requires those shared services and the `.env` values. Runtime startup against the shared instance was verified with `make seed` and the candle export endpoint.
- **P2 — Failed exchange fetches can look like empty successful batches (resolved November 27, 2026).** `services/ingest-service/internal/source/coinbase.go` skipped per-product errors and returned nil error; Binance returned a successful empty result when requested symbols were absent, so a fully failed poll looked healthy and nothing in the scheduler or metrics distinguished it.

  **Resolved November 27, 2026:** `source.Fetch` now returns a `FetchResult` with the priced ticks plus a `SymbolMiss` for every requested symbol it could not price (`not_listed`, `unparsable_price`, `unsupported_symbol`, or `request_failed`). Coinbase still keeps a single failed product from failing the batch, but reports it instead of dropping it. The scheduler warns on empty and partial batches and names the missing symbols and reasons, and the ingest metrics server exports fetch outcomes, ticks fetched, missing symbols, and a last-success timestamp that only advances when a poll returned a tick. Tests cover missing and unparsable Binance symbols, failed and unsupported Coinbase products, partial batches, scheduler recording, and metric classification. Retry policy is unchanged: the next scheduled poll retries every missed symbol.
- **P2 — Malformed tick messages are acknowledged after being dropped (resolved November 27, 2026).** `services/stream-processor/internal/etl/etl.go` logged malformed JSON and returned nil, allowing the consumer to commit the message with no copy retained.

  **Resolved November 27, 2026:** malformed payloads are published to `market.ticks.dlq` (configurable with `KAFKA_TOPIC_TICKS_DLQ`) as a dead-letter record carrying the source topic, partition, offset, key, parse error, failure time, and the original bytes as base64. The processor returns success only after that publish succeeds, so the consumer commits the source offset only once the copy is durable; a dead-letter publish failure returns an error and leaves the offset uncommitted for redelivery. The DLQ producer uses the same Kafka transport security as the rest of the processor. `TestHandleDeadLettersMalformedPayload`, `TestHandleReturnsErrorWhenDeadLetterPublishFails`, and the end-to-end malformed-tick test cover the path.
- **P2 — Coinbase USD prices are labeled as USDT symbols (resolved November 27, 2026).** `toProduct` maps `BTCUSDT` to Coinbase `BTC-USD`, but the resulting USD price was published with the original `BTCUSDT` symbol and combined with Binance USDT prices. That mixed quote currencies in candle aggregation.

  **Resolved November 27, 2026:** the source now labels each tick with the quote it was actually priced in. `toProduct` still resolves the request to the Coinbase product, but `fetchOne` publishes the symbol derived from that product (`BTC-USD` becomes `BTCUSD`), so USD and USDT quotes aggregate into separate candle series instead of one blended bar. No conversion is applied; clients that want a USDT series read the Binance series, and symbol search now shows both. `TestCoinbaseFetchUsesThePricedQuoteSymbol` and `TestProductSymbol` cover the mapping.
- **P2 — Alert evaluation uses process-local price history (resolved November 27, 2026).** `services/alert-service/app/infra/consumer.py` kept rolling closes only in `PriceHistory`; a restart lost prior samples required for percentage-change/window comparisons, leaving those rules unable to fire until a full window refilled.

  **Resolved November 27, 2026:** closes are written to the new `price_history` table on every `candle_updated` event and pruned to `PRICE_HISTORY_MAXLEN` per series, and startup restores the in-memory windows from PostgreSQL. The series key now includes the tenant, so one tenant's closes can no longer feed another tenant's evaluation. A database write failure is logged and does not suppress evaluation of the event that arrived. Administrators can repopulate a series from historical ClickHouse candles with `POST /v1/admin/price-history/backfill`, which the gateway exposes only to tokens carrying the `admin` realm role and which the alert service accepts only from the gateway's internal token. Import runs as an asynchronous job: the request returns `202`, an alert-service worker claims the row with `FOR UPDATE SKIP LOCKED`, reads a range capped by the history size from query-service, and records `pending`/`running`/`succeeded`/`failed`/`cancelled` plus imported and stored counts for the polling Admin UI; stale running jobs fail after a 15-minute lease, and admins can cancel a queued or running job from the same page, with the worker stopping at its next checkpoint. Failed jobs can be retried in place, which clears the error and queues one new attempt. Tests cover history restore and pruning semantics, tenant isolation, write-failure tolerance, job creation and tenant-scoped list/detail, the worker's success and failure paths, the query-service client, the admin role guard, and the Admin UI.

## Delivery priorities

### 1. Tenant and request security

- [x] Enforce tenant scope on every alert-service read and mutation, with cross-tenant regression coverage. (November 26, 2026)
- [x] Include `Idempotency-Key` in production CORS allow headers and validate browser preflight. (November 26, 2026)
- [x] Bind SSE connections to the authenticated tenant and requested series with a short-lived stream token. (November 26, 2026)
- [x] Review internal service exposure and require authentication/network policy at the service boundary where traffic can bypass the gateway. (November 27, 2026)
- [x] Remove or clearly gate the staging `DEV_MODE=true` overlay before any shared or externally reachable staging environment. (November 26, 2026)

### 2. Data integrity

- [x] Correct ingestion dedupe ordering so publish failures remain retryable. (November 26, 2026)
- [x] Decide and implement dead-letter handling for malformed processor messages. (November 27, 2026)
- [x] Prevent mixed USD/USDT source values from entering the same candle series. (November 27, 2026)
- [x] Add explicit partial-source/empty-poll observability. (November 27, 2026)
- [x] Define restart behavior for alert windows and preserve required history. (November 27, 2026)

### 3. Production operations

- [ ] Add load tests and publish measured API/streaming latency and throughput baselines.
- [ ] Define service-level indicators, objectives, alert thresholds, and operational runbooks.
- [ ] Verify backups and restore procedures for PostgreSQL, ClickHouse, MongoDB, Kafka, Redis, and observability state as applicable.
- [ ] Exercise broker, database, and downstream outage recovery and consumer replay behavior.
- [x] Document supported production topology, required external infrastructure, and secret delivery for both Swarm and Kubernetes. (November 27, 2026)

**Documented November 27, 2026:** `docs/production-topology.md` records what each path deploys (from a rendered `kubectl kustomize` of both overlays), the ports and replica counts, the per-secret delivery mechanism against the service config loaders, the production validation rules, rotation order, and the gaps below. Neither path was deployed to a cluster for this documentation.

Configuration gaps recorded while writing that page, none verified against a live cluster:

- The Kubernetes manifests have no secured Kafka wiring: every service points at plaintext `kafka:9092`, the Secret carries no SASL or CA keys, and the production overlay sets neither `CRYPTOSCOPE_ENV` nor `CORS_ALLOWED_ORIGINS`. Setting `CRYPTOSCOPE_ENV=production` there fails Python startup until `_FILE` mounts and SASL_SSL settings are added, so the file-backed production validation is currently bypassed on that path while Swarm satisfies it.
- The Kubernetes datastore NetworkPolicies select in-namespace `app: postgres|clickhouse|mongo|redis|kafka` pods, but the base deploys none of them; with default deny in place, managed external endpoints are unreachable until `ipBlock` egress rules are added.
- Neither path terminates TLS: the Swarm stack publishes plaintext 80/8080, and the Kubernetes Ingress omits a `tls` block. The Kubernetes path also has no `imagePullSecrets`, no external secret operator, and a committed placeholder Secret.
- Kubernetes ships Fluent Bit and Loki but not the Prometheus, Grafana, Jaeger, or OpenTelemetry collector that services and NetworkPolicies reference.
- `command-service` runs `alembic upgrade head` from every replica on both paths (an initContainer in Kubernetes, a shell prefix in Swarm with `replicas: 2` despite a comment asking for 1), so concurrent migrations are possible.
- The Swarm stack defines no health checks and no autoscaling, and its Keycloak service runs `start-dev` without a published port, so browsers cannot reach that issuer without an external TLS front.

## Capability follow-ups

The high-priority product features proposed on November 28, 2026 are tracked in **Product feature priorities** above. HP-1 through HP-8 are implemented, including HP-3's trade-based volume, opt-in WebSocket streams, durable cursors, and candle-contract exposure; only HP-3's large-print trade markers and a fuller cross-venue semantics write-up remain, ahead of the capability questions below.

- [ ] Decide whether to add persistent market-source coverage/quality status.
- [x] Revisit analytics breadth after data-series semantics are corrected. (November 27, 2026) Added ATR, Stochastic (%K/%D), Williams %R, CCI, OBV, VWAP, and ROC indicators on top of the separated USD/USDT candle series.
- [ ] Keep SSE behavior and authentication documented as it evolves; no WebSocket endpoint is implemented.

## Targets and evidence

| Measure | Target | Current evidence |
| --- | --- | --- |
| Product feature priorities | HP-1–HP-8 delivered with tests and docs | HP-1–HP-8 implemented with service, gateway, and frontend tests; HP-3's WebSocket trades, durable cursors, and `buy_volume` candle contract were delivered on November 29, 2026, leaving large-print trade markers and a fuller venue-semantics write-up |
| Tenant data isolation | No cross-tenant reads or writes | Alert-service routes scope from the gateway-forwarded tenant with cross-tenant route tests; SSE subscriptions are tenant- and series-bound with isolation tests; downstream services require the gateway's shared internal token, backed by loopback-only Compose ports and NetworkPolicies that admit only the gateway (plus alert-service's backfill reads of query-service) |
| API p95 latency | Establish target after load test | Not measured in this review |
| Availability objective | Define SLO and error budget | Not established |
| Tests | Meaningful tests for critical paths | Go, Python, and frontend test targets exist; not run for this review |
| Notifications | Multiple optional channels | SMTP, Slack, Telegram, and generic webhook implementations exist |
| Production deployment | Repeatable secure deploy and restore | Compose, Swarm, and Kustomize assets exist and are documented in [production topologies](production-topology.md); integration and recovery not verified |
