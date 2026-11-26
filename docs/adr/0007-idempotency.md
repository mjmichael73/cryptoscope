# 7. Make ingestion and commands idempotent

Date: 2026-05-27

## Status

Accepted

Implementation note (November 15, 2026): ingestion recorded the Redis dedupe key before publishing to Kafka. A publish failure could therefore suppress a retry until the key expired (24 hours in the service configuration). This violated the intended retry guarantee; see [roadmap](../roadmap.md).

Update (November 26, 2026): resolved. Ingestion now reserves the key while publishing, confirms it only after Kafka accepts the tick, and releases the reservation on publish failure, with a retry-path test. The consequences below describe the original gap.

## Context

At-least-once delivery is the realistic guarantee for our HTTP polling and
Kafka consumers. Without care, retries would create duplicate ticks, duplicate
candles, and duplicate command effects.

## Decision

Give every ingested tick a deterministic key derived from source, symbol, and
timestamp, and deduplicate on it in Redis. Require an idempotency key on write
commands and store the result so a replay returns the original outcome.
ClickHouse and PostgreSQL writes use upserts so a retry converges rather than
duplicates.

## Consequences

This approach is intended to tolerate retries and redeliveries. The original
ingestion ordering had a failure window between dedupe reservation and Kafka
publication, which the claim/confirm/release protocol now closes (see the
update note above).
