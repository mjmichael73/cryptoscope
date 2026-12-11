# Changelog — cryptoscope

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added — 2026-12-11
- API gateway Prometheus metrics: `cryptoscope_gateway_http_requests_total{method,route,status}` and `cryptoscope_gateway_http_request_duration_seconds{method,route}` are served on the gateway metrics port, labeled by chi route pattern (`unmatched` for unregistered paths) so client traffic cannot grow the series set. The gateway-availability SLI and the latency SLOs in `docs/operations.md` now have Prometheus signals, `deploy/prometheus/alerts.yaml` gained a gateway 5xx-ratio alert, and the gateway Grafana dashboard queries the real metric names

### Changed — 2026-12-06
- Market Data charts now have plain-language Description popups, and each indicator option has a hover/focus hint; the usage guide describes these controls

### Added — 2026-12-05
- Spread percentile comparators (`spread_percentile_above`/`spread_percentile_below`, threshold validated to 0–100, minimum five aligned pairs) and a retained-baseline window longer than the evaluation slice (`PRICE_HISTORY_RETENTION_MAXLEN`, default 10,080) for spread z-score/percentile rules, live and in replay
- Cross-venue spread backtesting: flat spread rules queue with a snapshotted `symbol_b` (migration `0012_backtest_run_spread`), replay both legs on aligned bars only, and report `symbol_b`/`aligned_bars`
- Persistent ingest coverage: REST polls write per-(source, symbol) snapshots to Redis (`ingest:coverage:*`); both transports export `cryptoscope_ingest_symbol_covered` and `cryptoscope_ingest_symbol_last_poll_timestamp_seconds` gauges; stream ticks are recorded by `StreamRunner`
- Kubernetes production wiring: `CRYPTOSCOPE_ENV=production` + `SASL_SSL` + Redis TLS + HTTPS CORS in the production overlay, file-backed secret mounts from an out-of-band `cryptoscope-secrets` (committed placeholder replaced by `secrets.example.yaml`), Ingress `tls:` blocks, `imagePullSecrets`, managed-datastore `ipBlock` egress, and Prometheus/Grafana/OpenTelemetry/Jaeger deployments
- Swarm healthchecks for every service (Go binaries gained a shared `-healthcheck` mode in `libs/go/healthcheck`) and a production-mode Keycloak on a published port
- Self-contained local Compose: bundled PostgreSQL on a Compose-managed network; `cp .env.example .env && make up` works from a clean checkout

### Changed — 2026-12-05
- WebSocket trade streams are now the ingest default (`INGEST_WEBSOCKET_ENABLED` defaults true; `false` restores REST polling)
- Migrations run through `python -m app.migrate` under a PostgreSQL advisory lock on every path (K8s initContainer, Swarm, Compose, `make migrate`), so per-replica boot can no longer race DDL
- SLO latency targets adopted in `docs/operations.md` from the 2026-11-30 baseline (p95 ≤ 150 ms for candles/indicators-batch/screener at concurrency 8)

### Fixed — 2026-12-01
- Restore safety and verification: `scripts/restore.sh` now preflights the backup artifacts, `pg_restore`/`psql` (host or `PG_CONTAINER`), `CLICKHOUSE_USER`/`CLICKHOUSE_PASSWORD`, and the presence of every target ClickHouse table before the first destructive step, so a new stack without the `candles`/`large_prints` schema no longer replaces PostgreSQL and then dies on `TRUNCATE`. The post-restore check uses `PG_CONTAINER` when set, compares PostgreSQL, ClickHouse, and MongoDB row counts with the backup's `counts.txt`, and exits non-zero on a mismatch instead of swallowing `psql: command not found` behind `|| true`. `scripts/backup.sh` fails on an empty PostgreSQL dump or MongoDB archive and records source counts in `counts.txt`
- `docker-compose.yml` could not be parsed without `--profile dev`: `frontend` depended on the profiled `keycloak`, so plain `docker compose` commands failed at config time, and `make up-all` also listed a `postgres` service the file does not define. The frontend now carries the `dev` profile (already enabled by `make up`), and `make up-all` no longer names `postgres`

### Testing — 2026-12-01
- Backup/restore drill (roadmap priority 3): the procedure was executed end to end against a local Compose stack and a scratch project plus database, restoring 379 candles, 75 large prints, 1,416 raw ticks, 1 rule, 1 watchlist, 2 triggers, and 227 price-history closes with every count matching the source. Measured 6 s to back up and 3 s to restore; the defects the drill exposed are listed above and the results are recorded in `docs/runbooks/backup-restore.md`

### Fixed — 2026-11-30
- Coinbase taker side: both adapters treated the maker-side `side` field as the taker side, so `buy_volume` on every `*-USD` series held taker-sell volume and `cvd`/`taker_buy_ratio` read backwards. A maker sell is now a taker buy in the REST and WebSocket paths, with tests covering both directions and the docs recording the venue convention
- Binance taker side: both Binance payloads carry an `M` (ignore) flag after `m` (buyer is maker), and Go's JSON decoder matches field names case-insensitively, so `M` overwrote `m` and every Binance trade decoded as a taker sell. `buy_volume` stayed zero on all `BTCUSDT` series, which made `cvd` and `taker_buy_ratio` read one-sided. Both adapters now model `M` explicitly and ignore it, with tests pinning the decoding and taker split for the REST and WebSocket paths
- SSE closed bars: the hub read only one interval back, so the bar that had just closed could be missed, and the overlapping window could deliver the same bar on consecutive polls. The read window is now two intervals and `StreamHub` tracks the newest delivered `open_time` per series, so each closed bar is sent exactly once. Candles are written only when their interval closes; the previous docs claimed the hub re-read an in-progress bar, which the store never contains
- Load-test harness: `429` responses are counted as `rate_limited` instead of errors, so a run that trips the gateway limiter is visibly measuring the limiter rather than failing; a fresh stream token is minted on every reconnect instead of reusing an expired one; a failed or rejected connection waits 500 ms before retrying instead of spinning; and the console report prints the `429` count. `docker-compose.yml` reads `RATE_LIMIT_REQUESTS_PER_MINUTE`/`RATE_LIMIT_BURST` from the environment (defaults unchanged at 120/40) so a measurement run can raise the ceiling without editing the file

### Added — 2026-11-30
- Large-print trade markers (roadmap HP-3 finish): ingest attaches individual trades at or above `INGEST_LARGE_PRINT_NOTIONAL` (default 100000, `0` disables) to their tick, keeping at most the 20 largest per tick. The tick archive stores them, the stream processor writes a new ClickHouse `large_prints` table keyed by trade identity, and tenant-scoped `GET /v1/large-prints` serves them oldest first with an optional `min_notional` filter. The Market Data candle chart marks the largest taker buy and sell per bar, aligned to the candle that contains the print, and can hide them
- Production-operations harnesses: `tools/loadtest` (stdlib HTTP/SSE load generator with p50/p95/p99 and JSON reports, `make loadtest`), `deploy/prometheus/alerts.yaml` (scrape failure, ingest staleness, fetch error ratio, missing symbols) loaded by `deploy/prometheus.yaml`, `docs/operations.md` (SLIs, proposed SLOs, thresholds, error-budget policy), `docs/performance.md` (baseline table and measurement caveats), incident/backup/outage runbooks, and `scripts/backup.sh` / `scripts/restore.sh` with a dry-run mode. No baseline run or restore drill had been executed when this landed
- Load baseline: `docs/perf-reports/2026-11-30-api.json` and `2026-11-30-stream.json` record the first measured runs, summarized in `docs/performance.md`. The API run made 6,011 requests per endpoint over 60 s at concurrency 8 with zero errors and zero `429`s (p95 47 ms `candles`, 41 ms `indicators/batch`, 38 ms `screener`); the stream run held 3 connections for 150 s and observed 6 closed-bar events. Both ran against a local Compose stack, did not record symbol set, interval, resource limits, or the rate limit in force, and are regression baselines rather than capacity claims
- `docs/trade-semantics.md`: field-by-field comparison of Binance `aggTrades`/`aggTrade` and Coinbase `trades`/`matches`, taker-side derivation, aggregation and drop limits, quote separation, and the definition and bounds of a large print

### Added — 2026-11-29
- WebSocket trade streams (roadmap HP-3): `INGEST_WEBSOCKET_ENABLED=true` replaces REST polling with the Binance `aggTrade` and Coinbase `matches` feeds. Streams manage their own subscriptions (Binance combined streams are split into connections of 100 symbols), reconnect with capped exponential backoff plus jitter, refresh their read deadline per message, and close on context cancellation. Trades are folded into one tick per symbol per second, because the pipeline's dedupe key includes the second, and the runner drains the open second on shutdown
- Durable trade cursors: `internal/cursor` stores the last counted trade per provider and series in Redis (`ingest:cursors:<provider>:<series>`, seven-day TTL). Both REST sources and both streams load and advance it, so a restart resumes instead of re-seeding from the newest trade: the REST poller now recovers trades that happened while it was down, and a replayed or reconnected trade cannot double-count volume. A cursor store failure is logged as a poll warning and never drops ticks
- `buy_volume` on the candle contract (roadmap HP-3): the protobuf `Candle` gained field 7, and the query-service REST read, CSV/JSON export, gRPC response, gateway candle response, gateway export, and SSE `candle` event all carry it. Candles written before trade-based ingestion report `0`, which reads as all taker sell

### Added — 2026-11-28
- Composite alert rules (roadmap HP-6): `alert_rules.expression` (migration `0010_alert_rule_expression`) stores an AND/OR/NOT tree over the existing comparator vocabulary, with `schema_version` and canonical JSON from the new `cryptoscope_shared.expressions` module. `POST /v1/alert-rules` accepts either the flat trio or an expression, never both; flat columns mirror the tree's first condition so listings, cooldowns, and older clients keep working, and single-condition rules stay flat and byte-compatible. Create-time limits cap a rule at 10 nodes, depth 3, and 5 distinct symbols. The alert engine evaluates a composite rule from any referenced series' candle event, waits for every referenced series to have a current candle, and records the tree plus the firing condition on the trigger. Backtests replay a composite tree across its series, and the Alert Rules page gained an AND/OR/NOT builder
- Notification routing (roadmap HP-7): tenant-owned channels (`email`, `slack`, `telegram`, `webhook`) with write-only secrets encrypted by `NOTIFICATION_SECRET_KEY`, per-rule routing (`alert_rule_channels`), quiet hours and a digest schedule evaluated in the tenant's timezone, and an outbox/`delivery_attempts` log written in the same transaction as the trigger so a failing provider cannot delay or drop it. New routes cover channels, settings, per-rule channels, deliveries, attempts, and digests (migration `0011_notification_routing`); triggers held by quiet hours are delivered when the window ends, and a daily digest aggregates them per channel. The `Notifications` page manages all of it
- Multi-series live tape (roadmap HP-5): a stream token now covers one tenant, one interval, and up to 20 symbols, so a whole watchlist streams over a single SSE connection. `POST /v1/candles/stream-token` accepts `symbols` (deduplicated, capped at 20, `400` otherwise) and still accepts `symbol`; `GET /v1/candles/stream` accepts `symbols`, falls back to the token's set when the parameter is omitted, and rejects any symbol outside the signed set with `401`. Tokens are versioned, so a single-symbol token from the previous contract is rejected rather than reinterpreted. The hub registers one series per symbol, polls each distinct series once per tick, and delivers a series only to clients that requested it. Stream reads start before the poll cursor so a bar that has just closed is included; previously a stream stayed silent until the interval closed. **Corrected December 1, 2026:** the window is two intervals and each closed bar is delivered once — the original one-interval lookback could miss the newest bar, and the overlap could re-broadcast a bar on the next poll. The frontend hook `useSeriesStream` opens one connection for a symbol set, routes events per symbol, replaces an updated bar in place, and ignores unrequested symbols, and the Dashboard's tracked-symbol chips became a live watchlist grid with per-row price, last-bar change, and sparkline seeded from the screener's 1h closes
- Market screener (roadmap HP-4): `GET /v1/screener` returns every tracked symbol from one tenant-scoped ClickHouse scan with trailing 1h/24h/7d returns, 14-period RSI, ATR as a percentage of the close, and volume plus 24-hour-return z-scores measured against each symbol's own recent distribution. Rows are ranked by 24-hour return with the symbol as tiebreaker, metrics without enough history are `null` rather than guessed, and an anomaly threshold (`sigma`, default 2, accepted 0.5–5) sets the badge for `return` and `volume`. The read is padded by one bar so the longest lookback has a base candle, and windows needing more than 5,000 bars per symbol (for example `1m` over seven days) are rejected with `422`. The gateway proxies the route to query-service's HTTP surface with the internal token, and the new Screener page loads it in one request, filters and re-sorts locally with nulls last, and draws a sparkline per row; the Dashboard gained a Top Movers block from the same ranked rows
- Trade-based volume and order flow (roadmap HP-3, trade-API slice): ingest-service now reads Binance `/api/v3/aggTrades` and Coinbase `/products/{id}/trades`, folding each poll's new trades into one tick with base-asset volume, taker-buy volume, and trade count. Binance-backed candles therefore report real interval volume, and Coinbase stops summing its rolling 24-hour ticker volume. ClickHouse gains a `buy_volume` column (added in place to existing tables), the raw-tick archive and `candle_updated` event carry it, and query-service adds `cvd` and `taker_buy_ratio` indicators plus CVD and taker-share panes on the Market Data page. Cursors were seeded from the newest trade on start, so restarts did not re-count trades; WebSocket streams and durable cursors were added the next day (see 2026-11-29)
- Market Data spread chart (roadmap HP-2): a quote-venue selector compares the page's symbol against that venue's candles in basis points, pairing only identical open times; the chart draws the spread, a zero line, and a p10–p90 band with the newest spread's percentile rank over the loaded window, and states how many unaligned candles were skipped. The band is computed from that window, not a stored baseline
- Cross-venue spread rules (roadmap HP-2, rule and evaluation slice): `spread_above`, `spread_below`, and `spread_zscore_above` compare a rule's `symbol` with a new `symbol_b` over aligned candle open times, in basis points, using the pair's own retained spread history for the z-score; a missing or stale quote leg suppresses the trigger instead of interpolating, both legs stay tenant-scoped, and triggers record `symbol_b` (migration `0009_alert_rule_spread`). Spread rules cannot be backtested yet. The Alert Rules page can create them with a quote-symbol selector
- Batched indicator reads (roadmap HP-8): `GET /v1/indicators/batch` accepts a comma-separated `types` list (up to 20) and returns every series from one candle query, rejecting unknown types before the read; the gateway proxies it to query-service's HTTP surface with the internal token, and the single-type route is unchanged
- Market Data page: one indicator request per refresh replaces the 18 parallel calls, with price-scale series overlaid on the candle chart and RSI/Stoch/Williams/CCI/ROC, MACD, ATR/volatility, and OBV in grouped panes; checkboxes toggle what is drawn without refetching
- Alert-rule backtesting (Strategy Lab, roadmap HP-1): `POST /v1/alert-rules/{rule_id}/backtests` snapshots a tenant's rule into the new `backtest_runs` table (Alembic `0008_backtest_runs`) and returns `202`, a SKIP-LOCKED alert-service worker fetches the bounded candle range from query-service and replays it through the same `evaluate()` logic and cooldown the live engine uses, and `GET /v1/backtests` / `GET /v1/backtests/{run_id}` return the run to its tenant only. Results report bars evaluated, trigger count and recent trigger timestamps, mean and win rate at +1h/+4h/+1d, worst adverse close move, longest quiet period, and whether the rule's window fits the engine's close history; ranges above 5,000 bars are rejected at queue time and the response states that evaluation is close-based
- Alert Rules page backtests: a lookback selector plus a per-rule Test action that queues a run, polls it, and renders the metrics card, including the warning when a rule's window needs more closes than the engine keeps; the result also charts the last 300 bars of the replayed window with each trigger marked on the candle that fired it, and states how many of the run's triggers fall inside that range. The current run can be cancelled while it is queued or running, and a failed run can be retried in place over the same snapshotted parameters and window

### Testing — 2026-11-28
- Query-service integration tests for the screener: `tests/test_screener_clickhouse.py` runs the read against a real ClickHouse, creating the same `candles` table the stream processor creates, inserting candles for two tenants plus a decoy interval, and asserting one scan returns the tracked symbols in time order with served-at-boundary returns. The tests carry a new `integration` marker that the default pytest run deselects (`addopts` in `pyproject.toml`), and `make test-query-integration` starts a `clickhouse-test` service from `docker-compose.tests.yml` on its own database before running them. They skip themselves when no server is reachable

### Documentation — 2026-11-29
- Recorded the already-shipped HP-6 composite rules and HP-7 notification routing in the roadmap, README, changelog, and API reference: the composite create shape, its cost limits and derived flat columns, the alert engine's all-series-alignment rule, and the channel, routing, quiet-hours, digest, delivery, and attempt routes were served but undocumented, and the roadmap still listed both features as proposals. Also refreshed the architecture page's ingestion, cursor, and stale limitation notes for the WebSocket and `buy_volume` work

### Documentation — 2026-11-28
- Added eight high-priority product features to `docs/roadmap.md` as **Product feature priorities** (HP-1 through HP-8), with scope, reuse points, constraints, and acceptance criteria for each: alert-rule backtesting (Strategy Lab), a cross-venue `BTCUSD`/`BTCUSDT` spread monitor, trade-stream ingestion for real volume and order flow, a relative-strength market screener, multi-series live streams and a live watchlist grid, composite multi-condition rules, per-rule notification routing with digests, and a batched indicator request with overlay charts. The update note and capability list state that none of these are implemented, and the evidence table records them as proposals; no application code was changed.

### Documentation — 2026-11-27
- Added `docs/production-topology.md`: the deployed inventory, ports, replica counts, and secret-delivery mechanism for the Swarm stack and the Kubernetes overlays, taken from the checked-in files and a `kubectl kustomize` render. It records that Swarm satisfies the file-backed production validation while the Kubernetes path delivers secrets as environment variables without `CRYPTOSCOPE_ENV`, that the Kubernetes manifests assume plaintext in-cluster Kafka and in-namespace data-store pods behind default-deny NetworkPolicies, and that neither path terminates TLS; the roadmap gained those gaps as findings under delivery priority 3.

### Documentation review — 2026-11-15
- Rewrote the project guide, agent instructions, architecture, API, deployment, security, testing, contributor, usage, and service-level documentation against the checked-in implementation.
- Recorded confirmed tenant-isolation, ingestion retry, CORS, SSE, export, and local Compose setup findings in `docs/roadmap.md`.
- Clarified that historical ADRs and implementation plans describe intent and may not match current behavior.
- No application code was changed and test suites were not run as part of this review.

### Added
- New technical indicators on the query service: ATR, Stochastic (%K/%D), Williams %R, CCI, OBV, VWAP, and ROC, joining the existing SMA/EMA/volatility/RSI/MACD/Bollinger set behind `GET /v1/indicators?type=...`; the Market Data page now plots all of them
- Persisted alert price history and admin backfill: `candle_updated` closes are upserted into the new `price_history` table (Alembic `0006_price_history`) keyed by tenant, symbol, interval, and open time, pruned to `PRICE_HISTORY_MAXLEN`, and restored on startup so percent-change, crossing, and RSI rules no longer restart warm; a Keycloak `admin`-role user can queue a backfill from the Admin page, which the gateway exposes and the alert service imports through its internal-token boundary
- Asynchronous backfill jobs: `POST /v1/admin/price-history/backfill` now returns `202` with a persisted job (`0007_backfill_jobs`), a SKIP-LOCKED alert-service worker fetches the bounded candle range from query-service and records `pending`/`running`/`succeeded`/`failed` with imported and stored counts, list and detail routes let the Admin page poll progress, stale running jobs are failed after a 15-minute lease, and the query-service NetworkPolicy admits alert-service on port 8001
- Backfill job cancellation: `POST /v1/admin/price-history/backfill/{job_id}/cancel` cancels a queued or running job (`409` for terminal jobs, `404` across tenants), the worker checks the status before fetching and before writing, and a late completion can no longer overwrite a cancellation
- Backfill job retry: `POST /v1/admin/price-history/backfill/{job_id}/retry` resets a failed job to `pending` (clearing its error and counts) and returns `202`; non-failed jobs return `409`, and the conditional update prevents duplicate concurrent retries. The Admin page shows a Retry action on failed jobs
- Ingest-service poll coverage reporting: each provider poll returns a `FetchResult` with the ticks it priced plus a reasoned miss (`not_listed`, `unparsable_price`, `unsupported_symbol`, `request_failed`) for every requested symbol it could not price; the scheduler warns on empty and partial batches with the missing symbols, and the metrics server exports `cryptoscope_ingest_fetch_total{source,outcome}`, `cryptoscope_ingest_ticks_fetched_total{source}`, `cryptoscope_ingest_missing_symbols_total{source,symbol}`, and `cryptoscope_ingest_last_success_timestamp_seconds{source}`
- Stream-processor dead-letter handling: unparseable tick payloads are published to `KAFKA_TOPIC_TICKS_DLQ` (`market.ticks.dlq` by default) with their source topic, partition, offset, key, parse error, and original bytes, and the source offset is committed only after that copy is durable
- Keycloak OIDC login with PKCE, a local demo account, authenticated frontend routes, and token refresh
- Tenant-scoped watchlist list/read/update/delete and alert-rule deletion endpoints, plus a demo tenant migration
- Alert-trigger history clearing and deleted-rule handling in the alert service
- Frontend watchlist CRUD, alert-rule deletion, trigger clearing, responsive navigation, and Vitest coverage
- SSE reconnect backoff for live candle streams

### Changed
- Alert close history is now keyed by tenant as well as symbol and interval, so one tenant's candle events cannot fill another tenant's comparator windows
- Gateway routes watchlist management and trigger clearing through authenticated, rate-limited middleware
- Frontend API requests attach bearer tokens and idempotency keys to create requests
- SSE connections now require a short-lived `POST /v1/candles/stream-token` token (or a bearer token for non-browser clients); the frontend mints one per connection attempt
- `StreamHub` polls each active tenant/symbol/interval subscription once and delivers candles only to clients subscribed to that series

### Fixed
- Ingest polls can no longer look like a healthy empty batch when a provider failed or omitted every requested symbol: Coinbase per-product failures and unsupported symbols, Binance unlisted and unparsable symbols, and empty provider responses are now reported as misses and counted, with `last_success_timestamp_seconds` advancing only on polls that actually returned a tick
- Coinbase ticks no longer blend USD quotes into USDT candle series: a request for `BTCUSDT` is still fetched as the `BTC-USD` product, but the tick is published as `BTCUSD`, so USD and USDT candles aggregate separately instead of corrupting the same bar
- Downstream services no longer trust gateway tenant headers from any caller: the gateway presents a shared `INTERNAL_AUTH_TOKEN` on proxied HTTP requests and gRPC calls, query/command/alert services reject requests without it (leaving `/healthz` open), clients cannot smuggle their own `X-Internal-Auth` value, production requires a mounted token secret of at least 16 characters, Compose binds the internal ports to loopback only, and the Swarm/Kubernetes secret wiring distributes the token
- Corrected local setup documentation to reference the existing `.env.example` and the shared `shared-services-network`/PostgreSQL prerequisites instead of claiming that no environment template exists
- `/v1/candles/export` now honors the requested format instead of always returning JSON: CSV is the default (`text/csv; charset=utf-8`, header `open_time_ms,open_time,open,high,low,close,volume`) and `format=json` returns a flat candle array with an ISO-8601 `open_time`, both as attachments named `<symbol>_<interval>_candles.<format>`; an unsupported format is rejected with `400`, with gateway tests for CSV, JSON, empty results, and tenant-scoped queries
- Gateway `DEV_MODE=true` is now accepted only when the environment is explicitly development (`CRYPTOSCOPE_ENV`/`APP_ENV`/`ENVIRONMENT` set to `development`, `dev`, `local`, or `test`); an unset or any other environment refuses to start with the bypass enabled, and the Kubernetes staging overlay no longer sets `DEV_MODE=true` — it labels the gateway `staging` and inherits `DEV_MODE=false`, so staging requires Keycloak like production
- Live candle streams are tenant-scoped and authenticated: the stream no longer queries an empty tenant or broadcasts hardcoded `BTCUSDT` candles to every connection, stream tokens are bound to one tenant/symbol/interval and expire after 60 seconds by default, mismatched or expired tokens return `401`, the stream route no longer emits a wildcard CORS origin, and the SSE handler clears the server-wide write timeout so long-lived streams keep delivering events
- Ingest dedupe no longer suppresses a tick whose Kafka publish failed: the shared Redis store reserves a dedupe key for a 30-second in-flight window, the pipeline confirms it only after the broker accepts the tick, and a failed publish releases the reservation so the next poll retries, with a publish-failure retry test
- Gateway CORS preflight now allows the frontend's `Idempotency-Key` request header, so cross-origin browser writes from an allowed origin are no longer blocked, with a preflight test using the exact frontend headers
- Alert-service list, rule detail, trigger acknowledgment, and trigger clearing now scope every query and delete to the tenant the gateway forwards; a caller-supplied `tenant_id` filter is no longer accepted, requests without a usable tenant identity are rejected with `401`, and another tenant's record returns `404`, with cross-tenant route tests
- Reuse an `Idempotency-Key` across a token-refresh retry so an authenticated create retry cannot duplicate a resource

### Previous unreleased changes
- Technical indicators in the query service: MACD (line, signal, histogram) and Bollinger Bands (upper, middle, lower) join SMA, EMA and rolling volatility behind `GET /v1/indicators?type=...`; each multi-line indicator is exposed as its own `type` value
- RSI is now computed by the query service too, using the shared Wilder RSI moved into `cryptoscope_shared.indicators` (alert-service imports the same implementation)
- New indicator kinds selectable in the Market Data page

- Alert-service RSI evaluation now imports Wilder's RSI from `cryptoscope_shared.indicators` instead of a local copy; behavior unchanged

## [0.2.0] — 2026-11-15

### Added
- Extended alert-rule comparators — crossing (`crosses_above`/`crosses_below`), percent change (`pct_change_above`/`pct_change_below`) and RSI(14) thresholds (`rsi_above`/`rsi_below`) — defined once in the shared `cryptoscope_shared.comparators` vocabulary module
- Telegram notification channel for alerts (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`)
- Per-rule alert cooldown (`cooldown_seconds`, default 300s) that suppresses repeat triggers of a sustained condition
- Alert rule templates for common patterns ("big drop in 1 hour", "RSI overbought", ...) served by the command service at `GET /v1/alert-templates`
- Trigger acknowledgment: `POST /v1/triggers/{trigger_id}/ack` on the alert service, proxied through the gateway, with an All/Unacknowledged filter in the frontend trigger dashboard
- Alembic migration `0004_alert_rule_params`: `interval`, `window_seconds`, `cooldown_seconds` on `alert_rules`; `interval`, `window_seconds` on `alert_triggers`
- Comprehensive project documentation in `docs/`
- `docs/production.md` — production deployment guide
- `docs/architecture.md` — detailed system architecture with diagrams
- `docs/testing.md` — testing conventions and commands
- `docs/security.md` — security posture and hardening plan
- `docs/roadmap.md` — phased development roadmap
- `docs/contributing.md` — contribution guidelines
- `docs/deployment.md` — deployment and environment variable reference
- `docs/troubleshooting.md` — project-specific troubleshooting guide
- HorizontalPodAutoscalers for api-gateway, query-service and command-service in the production overlay
- Kubernetes manifests for the frontend, a Fluent Bit DaemonSet and a single-node Loki
- Fluent Bit → Loki log shipping: configs in `deploy/fluent-bit/` and `deploy/loki/`, auto-provisioned Grafana Loki datasource, opt-in `logs` profile for local Compose
- `docker-compose.prod.yml` — production stack for Docker Swarm, with `make swarm-deploy`, `swarm-secrets` and `swarm-remove`

### Changed
- Alert rules carry an `interval` (1m, 5m, 1h); the alert engine evaluates each rule only against candles of its own interval
- Percent-change comparators are evaluated over an in-memory rolling close history sized by `PRICE_HISTORY_MAXLEN` (default 480)
- Alert triggers record the interval and window that produced them, and notifications include that context
- Production overlay no longer pins static `replicas` for the HPA-managed services; the HPAs own the replica counts
- Dev compose reads `POSTGRES_DSN` from `.env` instead of embedding it
- Rewrote all existing docs to be project-specific instead of generic

## [0.1.0] — 2026-08-23

### Added
- **ingest-service** (Go): polls Binance and Coinbase public APIs, publishes raw ticks to Kafka
- **stream-processor** (Go): consumes ticks, aggregates OHLC candles, stores in ClickHouse and MongoDB
- **api-gateway** (Go): HTTP edge with JWT auth (Keycloak), rate limiting (Redis), routes to query/command/alert services
- **query-service** (Python/FastAPI): CQRS read side — candles, indicators, symbols via gRPC and REST
- **command-service** (Python/FastAPI): CQRS write side — watchlists, alert rules, emits domain events to Kafka
- **alert-service** (Python/FastAPI): consumes domain events, evaluates alert rules, stores triggers in PostgreSQL
- **frontend** (React/Vite/Tailwind): dashboard, market data charts, watchlists, alert rules, triggers
- Shared Go libraries: config, idempotency, kafka, logging, metrics, ratelimit, tenant, tracing
- Shared Python libraries: cryptoscope_shared (kafka, logging, settings, tenant, tracing), cryptoscope_proto
- Protobuf service contracts in `proto/cryptoscope/v1/`
- Docker Compose local dev stack (13 services)
- Test runner infrastructure via `docker-compose.tests.yml`
- Makefile with full developer command set
- OpenTelemetry tracing, Prometheus metrics, Grafana dashboards
- Architecture decision records in `docs/adr/`
- MIT License
