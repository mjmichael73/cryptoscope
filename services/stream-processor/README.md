# Stream processor

Go Kafka consumer that archives raw ticks in MongoDB, aggregates configured intervals, persists candles to ClickHouse, and publishes `candle_updated` events for alert evaluation. Its offset handling aims for at-least-once processing after durable work.

Configuration includes `KAFKA_TOPIC_TICKS`, `KAFKA_TOPIC_TICKS_DLQ`, `KAFKA_CONSUMER_GROUP`, `TENANT_ID`, `INTERVALS`, ClickHouse settings, and MongoDB settings. ClickHouse creates a `ReplacingMergeTree` candle table on startup and adds the `buy_volume` column in place on existing installations.

A tick carries trade volume, its taker-buy split, and a trade count. Candles add those per observation, so `volume` is interval volume (not a rolling provider figure), `buy_volume` is the taker-buy part, taker sell is `volume - buy_volume`, and `trade_count` counts the trades behind the bar. A tick with `trade_count` 0, which is what older producers send, counts as one trade. The `candle_updated` event carries the same fields.

A payload that is not valid JSON is published to `KAFKA_TOPIC_TICKS_DLQ` (default `market.ticks.dlq`) as a JSON record with `source_topic`, `partition`, `offset`, `key`, `error`, `failed_at_ms`, and the original bytes base64-encoded in `payload`. The source offset is committed only after that copy is written; if the dead-letter publish fails, the message is retried rather than dropped. Replay a record by decoding `payload` and publishing it back to `market.ticks.raw`. Run `make test-processor` when validation is requested.
