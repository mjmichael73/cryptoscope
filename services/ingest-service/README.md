# Ingest service

Go polling service that fetches current prices from Binance and Coinbase public REST endpoints, validates and deduplicates ticks through Redis, and publishes normalized records to Kafka (`market.ticks.raw` by default).

Symbols and poll interval are configured with `INGEST_SYMBOLS` and `INGEST_POLL_INTERVAL_SECONDS`; endpoints are configured with `BINANCE_BASE_URL` and `COINBASE_BASE_URL`. The current Coinbase adapter maps `BTCUSDT` to `BTC-USD` but retains the `BTCUSDT` label, mixing quote currencies in downstream aggregation; see the [roadmap](../../docs/roadmap.md).

A dedupe key is claimed in Redis before Kafka publication and only marked completed after the broker accepts the tick. If publishing fails, the claim is released so the next poll retries the tick; an abandoned claim also expires after 30 seconds. Completed keys are retained for 24 hours in the current main configuration. Run `make test-ingest` when validation is requested.
