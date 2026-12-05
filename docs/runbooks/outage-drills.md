# Outage and replay drills

Each drill answers one question: what does the platform do when a dependency
disappears, and can it recover without manual data repair? Run them on a scratch
stack, never against production. Record timings and observations in the log at
the end.

## What to record for every drill

- Start and end time, commit, and environment.
- The command that caused the outage and the first visible symptom.
- Whether clients saw an error, stale data, or a silent gap.
- Whether recovery was automatic, and how long it took.
- Any message loss (consumer lag did not drain, candles missing) and whether it
  was expected from the design.
- Alerts that fired, and alerts that should have fired but did not.

## Drill 1 — PostgreSQL down

**Preconditions:** command-service and alert-service running with at least one
watchlist, one alert rule, and trigger history.

1. Stop the PostgreSQL instance (`docker stop <pg>` or the managed equivalent).
2. Attempt a watchlist create and a rule list through the gateway.
3. Observe logs: command-service should fail the write; alert-service should fail
   trigger reads and history writes.
4. Confirm ingestion and candle reads are unaffected.
5. Restart PostgreSQL and retry both requests.

**Expected:** writes fail with a server error, no partial rule is persisted, and
candle data continues. Alert evaluation may lose the event that arrived during
the outage; `candle_updated` consumption is not durable across a long database
outage, so check `price_history` freshness after recovery and backfill if needed.

## Drill 2 — ClickHouse down

**Preconditions:** processor writing candles, query-service serving reads.

1. Stop ClickHouse.
2. Read `GET /v1/candles` and `GET /v1/screener` through the gateway.
3. Watch stream-processor logs; a candle write failure must leave the Kafka
   offset uncommitted and retry rather than drop the tick.
4. Restart ClickHouse and confirm the processor catches up (lag returns to zero).
5. Confirm candles that closed during the outage are present after recovery.

**Expected:** reads return errors (not empty success), the processor retries, and
the backlog drains. If candles are missing, the offset was committed before the
write was durable — file a bug. A failed candle write must also leave the
aggregator at its pre-tick state, so Kafka redelivery cannot move the rollover
tick into the following candle. `TestHandleReturnsErrorWhenCandleStoreFails`
covers this retry path.

## Drill 3 — Kafka broker down

**Preconditions:** ingest publishing, processor consuming, alert-service
consuming `domain.events`.

1. Stop the broker.
2. Confirm ingestion logs publish failures and that dedupe claims are released so
   the next poll retries (no silently skipped ticks).
3. Confirm alert-service stops receiving events.
4. Restart the broker and watch consumer lag drain.
5. Verify a candle that closed during the outage produced exactly one trigger
   evaluation.

**Expected:** producers buffer or fail visibly, consumers catch up from committed
offsets, and a redelivered tick is idempotent (dedupe, ReplacingMergeTree candle
writes, same-key print rows).

### Replay check

On a scratch consumer group, replay the tick topic from the earliest offset:

```sh
kafka-consumer-groups --bootstrap-server kafka:9092 \
  --group cryptoscope-processor-replay --reset-offsets --to-earliest \
  --topic market.ticks.raw --execute
```

Then run a processor instance with `KAFKA_CONSUMER_GROUP=cryptoscope-processor-replay`
and confirm candle closes and volume do not double after the replay. `large_prints`
rows converge on their key; `candles` rows converge through `ReplacingMergeTree`.

## Drill 4 — Redis down

**Preconditions:** gateway rate limiting and ingest dedupe in use.

1. Stop Redis.
2. Send a burst of gateway requests and confirm the limiter fails open (requests
   are served) rather than returning errors.
3. Confirm ingestion still publishes. The dedupe store is unavailable, so
   duplicate protection is degraded but ticks are not dropped; check for
   cursor-store warnings in the poll logs.
4. Restart Redis and confirm rate limiting and dedupe resume.
5. Confirm cursor persistence resumes without skipping trades.

**Expected:** availability is preserved, at the cost of duplicate protection and
rate limiting during the outage. This is a deliberate trade-off, not a bug.

## Drill 5 — Provider outage or stale feed

1. Point one source at an unreachable base URL (`BINANCE_BASE_URL=http://127.0.0.1:1`)
   and restart ingest-service.
2. Confirm `cryptoscope_ingest_fetch_total{outcome="error"}` rises and
   `CryptoscopeIngestStale` would fire at the configured threshold.
3. Confirm the other source continues and candles for its symbols advance.
4. Restore the URL and confirm the last-success timestamp recovers.

**Expected:** the failure is attributed to one source and one set of symbols, not
to the whole pipeline.

## After a drill

Update the table below and fix any gap in code, the runbooks, or the alerts.

| Date | Drill | Result | Gaps found |
| --- | --- | --- | --- |
| 2026-12-06 | PostgreSQL, ClickHouse, and Kafka restart recovery on isolated Compose scratch project | Passed at the datastore/broker layer: PostgreSQL and ClickHouse marker rows survived restart; Kafka recovered and replayed a produced marker message after broker restart. Scratch volumes and containers were removed. | Full application-level checks (gateway errors, processor retry/lag, and consumer-group replay) could not run: Python service image build failed because pip reported a dependency hash mismatch (`89c611…` expected, `4d502c…` received). No application images or live consumer were available. |
