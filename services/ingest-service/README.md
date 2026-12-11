# Ingest service

Go market-data ingestion service. By default it consumes the Binance and Coinbase WebSocket trade streams; with `INGEST_WEBSOCKET_ENABLED=false` it polls recent trades from the public REST endpoints instead. Either way it validates and deduplicates ticks through Redis and publishes normalized records to Kafka (`market.ticks.raw` by default). REST polls also persist a per-(source, symbol) coverage snapshot in Redis (`ingest:coverage:...`) so the last covered/missing state per series survives a restart; both modes export the same state as Prometheus gauges.

Symbols are configured initially with `INGEST_SYMBOLS`. The service also reads `cryptoscope:ingest:registered_symbols` from Redis and refreshes the set every five seconds; an Admin addition restarts the polling worker or WebSocket subscriptions with the updated symbols. REST endpoints use `BINANCE_BASE_URL` and `COINBASE_BASE_URL`, and streams use `BINANCE_STREAM_URL` and `COINBASE_STREAM_URL`. The Coinbase adapter resolves `BTCUSDT` to the `BTC-USD` product but publishes the tick as `BTCUSD`, so USD and USDT quotes aggregate into separate candle series instead of blending.

## Volume and order flow

Each tick describes the trades that appeared since the previous one: `volume` is the base-asset quantity traded, `buy_volume` is the part where the taker was the buyer, and `trade_count` is how many trades the tick represents. The stream processor adds `volume` to the current candle, so a candle's volume is real interval volume rather than a rolling provider figure. Taker sell volume is `volume - buy_volume`.

Coinbase reports the **maker** order side in both `/products/{id}/trades` and the `matches` channel, so a maker sell is a taker buy. The adapters derive taker buy as `side == "sell"`; treating `buy` as a taker buy inverts taker-buy volume and every volume-delta indicator. Binance reports `m` (buyer is maker), so its taker buy is `!m`. The full mapping is in [docs/trade-semantics.md](../../docs/trade-semantics.md).

A tick is published at most once per symbol per second, because the Redis dedupe key includes the second. Both transports respect that: the REST poller runs on `INGEST_POLL_INTERVAL_SECONDS` (15 seconds by default), and the stream runner folds each second's trades into one tick.

## Large prints

`INGEST_LARGE_PRINT_NOTIONAL` (default `100000`, `0` disables) sets the notional threshold at which an individual trade is attached to its tick as a large print. Notional is `price * size` in the quote currency, so `BTCUSDT` and `BTCUSD` are measured in their own quotes. At most the 20 largest prints per tick are forwarded, so a busy second is sampled rather than complete; the raw-tick archive stores exactly what the tick carried. Prints reach ClickHouse `large_prints` through the stream processor and are served by `GET /v1/large-prints`.

## Transports

### REST polling (`INGEST_WEBSOCKET_ENABLED=false`)

- **Binance** reads `/api/v3/aggTrades`, following the last aggregate-trade id with `fromId` and reading up to five 1,000-trade pages per poll. A page that would exceed that cap is not lost: the cursor stops at the last trade read, so the next poll continues from there. A buyer-is-maker (`m`) trade is taker sell; the rest are taker buy.
- **Coinbase** reads `/products/{id}/trades` (whose `side` is the maker side), keeping the highest `trade_id` seen per product. The page is newest first and capped at 1,000 trades, so a burst larger than that is under-counted; the scheduler logs `trade burst exceeded one page` with the missed count instead of hiding it. Coinbase's ticker `volume` is a rolling 24-hour figure and is deliberately not used.

### WebSocket streams (default; `INGEST_WEBSOCKET_ENABLED=false` disables)

Streams replace REST polling rather than running beside it; running both would publish two ticks for the same second and the dedupe key would keep only one of them.

- **Binance** subscribes to `<symbol>@aggTrade` on the combined stream endpoint (`BINANCE_STREAM_URL`). A symbol set above 100 is split across connections, each with its own reconnect loop, so one failed connection only affects its chunk.
- **Coinbase** subscribes to the `matches` channel for each configured product. If no configured symbol maps to a Coinbase product the stream refuses to start instead of idling silently.
- Trades are folded into one tick per symbol per second by `TradeBatcher`; the runner publishes completed seconds one flush behind the wall clock (`INGEST_STREAM_FLUSH_SECONDS`, minimum 1) and drains the open second on shutdown.
- A connection reconnects with exponential backoff from one second to 30 seconds plus up to 25% jitter. The read deadline is refreshed on every message (8 minutes for Binance, 90 seconds for Coinbase, which heartbeats every second), so a silent socket is detected instead of hanging.
- A malformed frame is logged and skipped; a Coinbase `error` frame ends that connection and the reconnect loop starts a fresh subscription.

## Durable trade cursors

The last counted trade id per provider and series is stored in Redis at `ingest:cursors:<provider>:<series>` (seven-day TTL, provider series key is a Binance symbol or a Coinbase product id). Both transports load and advance it:

- A restart resumes instead of re-seeding from the provider's newest trade. With REST polling that means trades that happened while the service was down are read on the next poll and therefore recovered; a WebSocket stream resumes at the stored id and does not replay exchange history.
- A replayed or reconnected trade at or below the cursor is skipped, so volume is never counted twice.
- A missing cursor seeds from the newest trade, and an unreadable cursor is treated as missing rather than trusted.
- Cursor writes are throttled and best effort: a Redis failure is logged as a poll warning (REST) or a stream warning and never drops a tick.

A dedupe key is claimed before Kafka publication and only marked completed after the broker accepts the tick. If publishing fails, the claim is released so the next poll retries the tick; an abandoned claim also expires after 30 seconds. Completed keys are retained for 24 hours in the current main configuration. Run `make test-ingest` when validation is requested.

## Fetch coverage

Every REST provider poll returns the ticks it priced plus one miss per requested symbol it could not price, with a reason: `not_listed`, `unparsable_price`, `unsupported_symbol`, or `request_failed`. The scheduler logs a warning for empty and partial batches, naming the missing symbols, so a provider outage or an unlisted symbol does not look like a healthy empty poll. Stream mode reports disconnects and reconnects instead; it does not emulate per-symbol misses.

The metrics server (`PROMETHEUS_METRICS_PORT`, default `9100`) exposes:

| Metric | Meaning |
| --- | --- |
| `cryptoscope_ingest_fetch_total{source,outcome}` | REST polls by source, classified `success`, `partial`, `empty`, or `error` |
| `cryptoscope_ingest_ticks_fetched_total{source}` | Ticks returned per REST poll |
| `cryptoscope_ingest_missing_symbols_total{source,symbol}` | Requested symbols a REST poll did not price |
| `cryptoscope_ingest_last_success_timestamp_seconds{source}` | Unix time of the last REST poll that returned at least one tick |

`last_success_timestamp_seconds` does not advance on empty or failed polls, so a stalled REST provider is visible as a growing gap from the current time. The coverage metrics describe the REST transport; stream mode is observable through its reconnect warnings, the tick counters on the Kafka side, and candle volume.
