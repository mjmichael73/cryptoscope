# Ingest service

Go polling service that reads recent trades from Binance and Coinbase public REST endpoints, validates and deduplicates ticks through Redis, and publishes normalized records to Kafka (`market.ticks.raw` by default).

Symbols and poll interval are configured with `INGEST_SYMBOLS` and `INGEST_POLL_INTERVAL_SECONDS`; endpoints are configured with `BINANCE_BASE_URL` and `COINBASE_BASE_URL`. The Coinbase adapter resolves `BTCUSDT` to the `BTC-USD` product but publishes the tick as `BTCUSD`, so USD and USDT quotes aggregate into separate candle series instead of blending.

## Volume and order flow

Each poll folds the trades that appeared since the previous poll into one tick per symbol: `volume` is the base-asset quantity traded, `buy_volume` is the part where the taker was the buyer, and `trade_count` is how many trades the tick represents. One tick per poll keeps the per-second Redis dedupe key meaningful, and the stream processor adds `volume` to the current candle, so a candle's volume is real interval volume rather than a rolling provider figure. Taker sell volume is `volume - buy_volume`.

- **Binance** reads `/api/v3/aggTrades`, following the last aggregate-trade id with `fromId` and reading up to five 1,000-trade pages per poll. A page that would exceed that cap is not lost: the cursor stops at the last trade read, so the next poll continues from there. A buyer-is-maker (`m`) trade is taker sell; the rest are taker buy.
- **Coinbase** reads `/products/{id}/trades`, keeping the highest `trade_id` seen per product. The page is newest first and capped at 1,000 trades, so a burst larger than that is under-counted; the scheduler logs `trade burst exceeded one page` with the missed count instead of hiding it. Coinbase's ticker `volume` is a rolling 24-hour figure and is deliberately not used.

A fresh process seeds each cursor from the newest trade and counts from the next one, so a restart never re-counts trades that already produced candles. Trades that occur while the service is down are not backfilled; use the stream processor's raw-tick archive and candle replay for gaps, not the poller.

A dedupe key is claimed in Redis before Kafka publication and only marked completed after the broker accepts the tick. If publishing fails, the claim is released so the next poll retries the tick; an abandoned claim also expires after 30 seconds. Completed keys are retained for 24 hours in the current main configuration. Run `make test-ingest` when validation is requested.

## Fetch coverage

Every provider poll returns the ticks it priced plus one miss per requested symbol it could not price, with a reason: `not_listed`, `unparsable_price`, `unsupported_symbol`, or `request_failed`. The scheduler logs a warning for empty and partial batches, naming the missing symbols, so a provider outage or an unlisted symbol does not look like a healthy empty poll.

The metrics server (`PROMETHEUS_METRICS_PORT`, default `9100`) exposes:

| Metric | Meaning |
| --- | --- |
| `cryptoscope_ingest_fetch_total{source,outcome}` | Polls by source, classified `success`, `partial`, `empty`, or `error` |
| `cryptoscope_ingest_ticks_fetched_total{source}` | Ticks returned per provider |
| `cryptoscope_ingest_missing_symbols_total{source,symbol}` | Requested symbols a provider did not price |
| `cryptoscope_ingest_last_success_timestamp_seconds{source}` | Unix time of the last poll that returned at least one tick |

`last_success_timestamp_seconds` does not advance on empty or failed polls, so a stalled provider is visible as a growing gap from the current time.
