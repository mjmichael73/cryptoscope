# Ingest service

Go polling service that fetches current prices from Binance and Coinbase public REST endpoints, validates and deduplicates ticks through Redis, and publishes normalized records to Kafka (`market.ticks.raw` by default).

Symbols and poll interval are configured with `INGEST_SYMBOLS` and `INGEST_POLL_INTERVAL_SECONDS`; endpoints are configured with `BINANCE_BASE_URL` and `COINBASE_BASE_URL`. The Coinbase adapter resolves `BTCUSDT` to the `BTC-USD` product but publishes the tick as `BTCUSD`, so USD and USDT quotes aggregate into separate candle series instead of blending.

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
