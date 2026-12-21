# Architecture

Cryptoscope is a multi-tenant cryptocurrency market-analytics platform. It separates market-data ingestion and analytics from client reads and user-managed configuration. The repository is a monorepo containing Go services, Python/FastAPI services, shared libraries, protobuf contracts, a React SPA, and the deployment assets.

For what exists at feature level, see the [capability inventory](capabilities.md); this page describes how the pieces fit together.

## Runtime flow

```text
Binance REST/WS ─┐
                 ├─ ingest-service ── market.ticks.raw ── stream-processor
Coinbase REST/WS┘                     ── market.depth.raw ── stream-processor     ├─ MongoDB raw_ticks
                                     ── market.liquidations.raw ─ stream-processor ├─ ClickHouse candles
                                                        ├─ ClickHouse large_prints
                                                        ├─ ClickHouse order_book_snapshots
                                                        ├─ ClickHouse liquidations
                                                        ├─ market.ticks.dlq (unparseable payloads)
                                                        └─ domain.events
                                                             └─ alert-service
                                                                ├─ PostgreSQL triggers
                                                                └─ optional notifications

Browser ── HTTP/SSE ── api-gateway ──┬─ gRPC ── query-service ──┬─ ClickHouse
                                     │                         └─ MongoDB raw_ticks (footprint)
                                     ├─ HTTP ── command-service ── PostgreSQL
                                     └─ HTTP ── alert-service ──── PostgreSQL
```

The gateway is the client edge. In non-development mode it validates Keycloak RS256 JWTs, takes the tenant ID from the validated `tenant_id` claim, and forwards tenant headers to downstream services along with a shared internal token (`X-Internal-Auth` for HTTP, gRPC metadata for query-service) that the services verify before trusting those headers. Browser SSE connections cannot send headers, so the frontend exchanges its bearer token for a short-lived stream token bound to the tenant, one interval, and a set of up to 20 symbols; the gateway's stream hub polls each subscribed series once and delivers candles (and, on the depth channel, order-book snapshots) only to the clients that requested it. Development mode bypasses JWT validation and supplies the fixed `demo-tenant` identity when none is provided; the demo UI uses a seeded demo tenant UUID through the local proxy. These development paths are not equivalent identity models. See [security](security.md).

## Service responsibilities

| Service | Inputs | Work and outputs |
| --- | --- | --- |
| `ingest-service` | Binance and Coinbase WebSocket trade streams by default, or REST trade polling when `INGEST_WEBSOCKET_ENABLED=false`; Binance partial book depth and Coinbase level2 depth when `INGEST_DEPTH_ENABLED` is set | Folds new trades into one tick per symbol per second with volume, taker-buy split, trade count, and any prints above the notional threshold; refreshes its tracked symbol set from Redis, persists trade cursors and per-symbol coverage snapshots there, dedupes in Redis, and publishes to Kafka; publishes top-20 order-book snapshots to `market.depth.raw` and Binance USD-M forced orders to `market.liquidations.raw`, filtered to the tracked symbol set |
| `stream-processor` | Raw tick topic, the depth topic, and the liquidation topic | Archives ticks in MongoDB, aggregates configured intervals, writes candles and depth snapshots to ClickHouse, emits `candle_updated`, `depth_updated`, and `liquidation_updated` events, writes large prints and liquidations, and copies unparseable payloads to the dead-letter topic |
| `query-service` | REST and gRPC requests | Tenant-scoped candle, indicator, analytics-study, large-print, depth, liquidation, symbol-search, and export reads from ClickHouse; footprint reads join candles with the raw-tick archive in MongoDB; resolves watchlist asset names through CoinGecko and matches them to tenant-available pairs; also serves the stateless portfolio valuation |
| `command-service` | Gateway HTTP proxy | Tenant-scoped watchlist, alert-rule, chart-workspace, chart-note, share-link, strategy, portfolio, copilot, and chart-analysis writes in PostgreSQL; publishes domain events |
| `alert-service` | Domain-event topic, PostgreSQL, and query-service HTTP | Evaluates alert rules against persisted rolling closes, applies candle events to paper-trading portfolios (persisting positions and fills), stores trigger history, runs asynchronous backfill jobs, rule backtests, and walk-forward optimizations, polls derivatives samples, sends scheduled market digests, dispatches configured notification channels, and publishes alert events |
| `api-gateway` | Browser HTTP/SSE | JWT checks, tenant propagation, Redis rate limiting, REST proxying, gRPC translation, SSE fanout |
| `frontend` | Gateway HTTP/SSE | React SPA: dashboard, market views, screener, radar, replay, strategy lab, portfolio, copilot, watchlists, alert rules, triggers, notifications, admin, health, and public share views |

The API gateway serves client REST and SSE; query-service also has its own HTTP and gRPC listeners for internal service communication, and alert-service calls its HTTP API to run backfill jobs and to replay a rule over a historical candle range. Backend listeners require the shared internal token and must still be network-restricted: the Kubernetes NetworkPolicies allow the gateway (plus alert-service to query-service for backfills), and the Compose stack publishes the internal ports on loopback.

## Storage and messaging

- **Kafka** carries `market.ticks.raw`, `market.depth.raw`, `market.liquidations.raw`, and `domain.events`; `alerts.triggers` is the configured notification event topic. `market.ticks.dlq` holds ticks the stream processor could not parse, with the source topic, partition, offset, key, error, and the original bytes (base64 in JSON) so a record can be inspected and replayed. A dead-letter write must succeed before the source offset is committed, so a broker outage retries the message instead of losing it.
- **ClickHouse** stores candle rows keyed by tenant, symbol, interval, and open time, including `volume`, `buy_volume`, and `trade_count`, plus a `large_prints` table keyed by tenant, symbol, trade time, price, size, and taker side. The stream processor uses `ReplacingMergeTree` for repeated writes and adds `buy_volume` to older tables in place. `order_book_snapshots` holds one row per captured top-of-book observation (tenant, symbol, source, time, and parallel bid/ask price and size arrays); ingest captures Binance partial-depth and Coinbase level2 snapshots, so each row is a complete book rather than a delta. The Coinbase stream maintains a per-product book from its snapshot/update feed, resets it on every reconnect (the exchange resends a snapshot), throttles emissions to one per second, and publishes updates under the quote they are priced in (`BTCUSD` for `BTC-USD`), matching its trade series. `liquidations` holds one row per forced order (tenant, symbol, source, side, price, size, time), written from Binance USD-M's all-market forced-order feed and filtered to tracked symbols at ingest; `side` names the liquidated position, and the read returns rows oldest first.
- **MongoDB** stores individual raw tick documents in `raw_ticks` for audit/replay use, including the prints attached to a tick. Query-service reads this archive for footprint reconstruction when `MONGO_URI` is configured.
- **PostgreSQL** holds tenants, watchlists, alert rules, alert triggers, the alert engine's rolling `price_history` closes, `backfill_jobs`, `backtest_runs`, `optimization_runs`, strategies, paper and manual portfolios, copilot conversations and drafts, the daily LLM usage ledger, derivatives samples, saved chart workspaces, chart notes, share links, market digests, and notification routing. Command-service migrations define the shared command tables; alert-service reads and writes the alert-owned rows.
- **Redis** stores gateway rate-limit state, short-lived ingestion dedupe keys, durable trade cursors, the registered-symbol set, and ingestion coverage snapshots.

Volume semantics: both ingestion sources read trades (`/api/v3/aggTrades` and `/products/{id}/trades`), so candle volume is the base-asset quantity traded during that interval rather than a provider's rolling 24-hour figure. `buy_volume` is the taker-buy share; taker sell is `volume - buy_volume`. Binance is read by aggregate-trade id with up to five pages per poll (leftover trades continue next poll), while Coinbase reads one newest-first page, so a Coinbase burst above 1,000 trades per poll under-counts that interval and is logged. Trade cursors are persisted in Redis under a provider and series key, so a restart resumes instead of re-seeding: the REST poller continues from the last counted id and therefore recovers trades that happened while it was down, while a WebSocket stream resumes at the stored id and does not replay exchange history. A missing cursor seeds from the provider's newest trade, and exchange trade ids are additionally deduped per second by the pipeline. Coinbase reports the maker order side, so taker buy is a maker sell; Binance reports buyer-is-maker, so taker buy is `!m`. Large prints are collected only from trade-level data (never from a rolling ticker), capped at the 20 largest prints per tick, archived with the tick, and written to `large_prints` per observation so each marker keeps its own time and price. [Trade semantics](trade-semantics.md) records the full field mapping and the limits of comparing the venues.

## Contracts and shared code

`proto/cryptoscope/v1/` is the source for query and command gRPC contracts (`common.proto`, `query.proto`, `command.proto`). Generated Go bindings live beside the `.proto` files; Python bindings are under `libs/python/cryptoscope_proto/`. Shared Go modules are under `libs/go/` (config, healthcheck, idempotency, kafka, logging, metrics, ratelimit, tenant, tracing); shared Python code is under `libs/python/cryptoscope_shared/`. Regenerate bindings with `make proto` after changing a contract.

## Observability

Services use shared structured logging, OpenTelemetry tracing, and Prometheus metrics where configured. The repository includes an OpenTelemetry Collector, Prometheus with alert rules, Grafana dashboards and provisioning, Loki, and Fluent Bit shipping configuration. The Go services (`ingest-service`, `stream-processor`, `api-gateway`) expose metrics; the Python services currently do not expose a Prometheus endpoint, so some dashboards and SLO signals have gaps. Verify each service's actual instrumentation and target configuration before relying on a dashboard; configuration presence alone does not prove metrics are scraped or traces exported. [Operations](operations.md) records which signals exist.

## Important limitations

- Ingestion uses WebSocket trade streams by default (Binance `aggTrade`, Coinbase `matches`): they deliver every trade, batch to one tick per symbol per second, and reconnect with backoff from a persisted cursor. Setting `INGEST_WEBSOCKET_ENABLED=false` falls back to REST trade polling. The two modes are exclusive, because running both would double-count volume for the same second. REST polls also persist a per-(source, symbol) coverage snapshot in Redis (`ingest:coverage:<source>:<symbol>`: covered/missing, miss reason, poll time, 7-day TTL) so the current dark/covered state survives a restart; the same state is exported as `cryptoscope_ingest_symbol_covered` / `cryptoscope_ingest_symbol_last_poll_timestamp_seconds` gauges, which WebSocket mode advances per published tick.
- Coinbase trades USD pairs, so a request for `BTCUSDT` is fetched as the `BTC-USD` product and published as `BTCUSD`. USD and USDT quotes therefore form separate candle series and never blend into one bar; clients that need a USDT series get it from Binance.
- Alert-service rolling closes are persisted in PostgreSQL and restored on startup; the HTTP routes scope every read and write to the gateway-forwarded tenant.
- Large-print markers are a bounded sample: a second with more than 20 qualifying prints keeps the largest 20, and the chart draws at most the largest buy and largest sell per candle. They are markers for reading order flow, not a complete trade log; the raw exchange history remains at the venue.
- SSE is the implemented live update transport. There is no WebSocket endpoint.
- Candles are written only when their interval closes, so the SSE stream delivers completed bars, not in-progress ones.
- Deployment topologies exist for Docker Swarm and Kubernetes, but neither has been validated against a live production cluster. See [deployment](deployment.md) and [roadmap](roadmap.md).

See [ADRs](adr/README.md) for recorded design choices and [API](api.md) for current public routes.
