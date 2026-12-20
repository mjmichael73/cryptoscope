# Operations

This page defines what "healthy" means for Cryptoscope, which signals measure it, how performance is baselined, and the procedures for incidents, backups, and outage drills.

The SLO targets were **adopted on December 5, 2026** from the measured local-stack baseline below (candle read p95 47 ms, batched indicators 41 ms, screener 38 ms at concurrency 8, zero rate-limited responses), with roughly 3× headroom over the local numbers. That baseline is not production capacity: re-measure with `tools/loadtest` in the target environment and tighten or revise the targets there. The gateway exports request counters and latency histograms (December 11, 2026), so the availability objective and the latency targets have Prometheus signals; the 99.9% availability objective is adopted from the same baseline workflow and remains to be confirmed in the target environment.

## Service-level indicators

| SLI | Definition | Signal today |
| --- | --- | --- |
| Gateway availability | Fraction of `/v1/*` requests that return a non-5xx response | `cryptoscope_gateway_http_requests_total{method,route,status}` on the gateway `/metrics` endpoint |
| Candle read latency | Server-side duration of `GET /v1/candles` | `cryptoscope_gateway_http_request_duration_seconds{route="/v1/candles"}` histogram |
| Batched indicator latency | Server-side duration of `GET /v1/indicators/batch` | `cryptoscope_gateway_http_request_duration_seconds{route="/v1/indicators/batch"}` histogram |
| Screener latency | Server-side duration of `GET /v1/screener` | `cryptoscope_gateway_http_request_duration_seconds{route="/v1/screener"}` histogram |
| SSE delivery freshness | Time between a candle write and the matching `candle` SSE event | Client-observed by the load test and the Dashboard's `Live` badge; no server metric |
| Ingestion freshness | Age of the last successful provider poll (REST) or published stream tick (WebSocket) | `cryptoscope_ingest_last_success_timestamp_seconds{source}` |
| Ingestion error rate | Share of provider polls classified `error` | `cryptoscope_ingest_fetch_total{source,outcome}` |
| Ingestion coverage | Requested symbols a poll could not price, and the current covered/missing state per symbol | `cryptoscope_ingest_missing_symbols_total{source,symbol}`, `cryptoscope_ingest_symbol_covered{source,symbol}`, `cryptoscope_ingest_symbol_last_poll_timestamp_seconds{source,symbol}`; REST polls also persist the same snapshot in Redis (`ingest:coverage:<source>:<symbol>`) so it survives restarts |
| Alert evaluation lag | Age of the newest `candle_updated` event processed per tenant/series | Not exported; compare `price_history` row timestamps with candle open times |
| Notification delivery success | Deliveries that reach `sent` within the retry window | `notification_deliveries` and `delivery_attempts` tables (SQL, not metrics) |
| Scrape health | Prometheus can scrape each target | `up{job=~"cryptoscope.*"}` |

Where an SLI has no metric, the gap is listed here on purpose. Do not add an alert that references a metric name nobody exports. Concretely, `deploy/prometheus.yaml` scrapes `command-service:8002/metrics` and `query-service:8001/metrics`, but neither Python service exposes a Prometheus endpoint, so scrape-health alerting is limited to `ingest-service`, `stream-processor`, and `api-gateway`. Fixing that scrape configuration or adding the endpoints is a prerequisite for the availability SLO.

## Objectives

| Objective | Target | Window | Measurement |
| --- | --- | --- | --- |
| Gateway availability | 99.9% non-5xx | 30 days | `cryptoscope_gateway_http_requests_total` (non-5xx ratio over `/v1/*`) |
| Candle read p95 | ≤ 150 ms at concurrency 8 (baseline 47 ms) | 30 days | `tools/loadtest -scenario api`; `cryptoscope_gateway_http_request_duration_seconds` p95 in production |
| Batched indicator p95 | ≤ 150 ms at concurrency 8 (baseline 41 ms) | 30 days | `tools/loadtest -scenario api`; `cryptoscope_gateway_http_request_duration_seconds` p95 in production |
| Screener p95 | ≤ 150 ms at concurrency 8 (baseline 38 ms) | 30 days | `tools/loadtest -scenario api`; `cryptoscope_gateway_http_request_duration_seconds` p95 in production |
| SSE event p95 end-to-end | ≤ 2 s from candle write to client receipt | 30 days | `tools/loadtest -scenario stream` plus server logs |
| Ingestion freshness | Last success < 2× poll interval (REST) or last stream tick < 60 s (WebSocket) | 1 hour | `CryptoscopeIngestStale` alert (threshold tuned to the configured interval) |
| Ingestion error rate | < 1% of polls over 1 hour | 1 hour | `cryptoscope:ingest_fetch_error_ratio:rate5m` |
| Alert evaluation lag | < 60 s behind the newest candle | 1 hour | SQL against `price_history` |
| Backup restore drill | Restore verified within RTO (proposed 4 h) | per drill | [Backup and restore](#backup-and-restore) below |

The latency targets are adopted from the recorded local baseline with about 3× headroom. That baseline was measured on one Compose host with the gateway rate limit raised and no production data volume, so the targets must be re-confirmed in the target environment and they do not claim production capacity or availability.

## Alert thresholds

Encoded in `deploy/prometheus/alerts.yaml` and loaded by `deploy/prometheus.yaml`:

| Alert | Condition | Severity | Why this threshold |
| --- | --- | --- | --- |
| `CryptoscopeScrapeTargetDown` | `up == 0` for 2m | critical | Two missed 15s scrapes |
| `CryptoscopeIngestStale` | No successful poll for 300s, sustained 5m | critical | 20 missed 15s polls; raise with `INGEST_POLL_INTERVAL_SECONDS` |
| `CryptoscopeIngestFetchErrors` | Error ratio > 10% over 5m, sustained 10m | warning | Provider/transport failure, not one unlisted symbol |
| `CryptoscopeIngestMissingSymbols` | Any missing-symbol increase over 15m | warning | Delisting, mapping change, or per-symbol outage |
| `CryptoscopeGatewayErrorRate` | 5xx ratio over `/v1/*` > 1% for 10m | warning | Well above the 0.1% error budget; catches a sustained backend failure without alerting on one 502 |

Not yet alertable, because the metric does not exist: SSE lag, alert evaluation lag, notification delivery failures. Gateway p95 latency is now measurable but has no alert rule; the concurrency-8 load-test target is not a fair threshold for arbitrary production traffic. The runbooks below describe the manual checks that stand in for the missing alerts.

## Dashboards

- `deploy/grafana-dashboards/cryptoscope-overview.json`
- `deploy/grafana-dashboards/cryptoscope-gateway.json`
- `deploy/grafana-dashboards/cryptoscope-ingest.json`

Dashboard presence does not prove that a panel's metric is exported; check the query against a live Prometheus before relying on it.

## Error budget policy

When a proposed objective is missed for a 30-day window:

1. Freeze feature work on the owning service until the cause is understood.
2. Record the incident in the roadmap or its delivered-history notes.
3. Add a regression test or alert that would have caught it earlier.
4. Re-baseline the objective with the load test rather than loosening it silently.

## Review cadence

Review this page whenever a service adds or removes a metric, when the poll interval or rate limits change, and after every drill or incident. SLO targets without a matching measurement are placeholders and must be labelled as such.

## Verification status

- The alert rules load through Prometheus configuration, but they were not evaluated against a running Prometheus.
- The load-test harness has unit tests and two recorded runs against a local Compose stack ([measurements/2026-11-30-api.json](measurements/2026-11-30-api.json) and [measurements/2026-11-30-stream.json](measurements/2026-11-30-stream.json), summarized below). The stream run is a 150 s smoke baseline, and neither report records the symbol set, candle interval, per-service resource limits, or the rate limit in force.
- The backup and restore drill was executed on 2026-12-01 against a local Compose stack and a scratch project/database: every restored count matched the backup, and it took 6 s to back up and 3 s to restore a 33 KB PostgreSQL dump, 379 candles, 75 prints, and 1,416 raw documents. That is a procedure check on a tiny dataset, not a measured production RTO; Prometheus, Loki, and Grafana state remain unbacked-up. Details are under [backup and restore](#backup-and-restore).
- The outage drill has not been completed end to end (see [outage drills](#outage-and-replay-drills)).

---

## Load testing and latency baselines

`tools/loadtest` measures the gateway read path and SSE delivery using only the Go standard library. It exists so API and streaming latency/throughput numbers are recorded from a run instead of inferred from code.

### What it measures

| Scenario | Requests | Reported |
| --- | --- | --- |
| `api` | `GET /v1/candles`, `GET /v1/indicators/batch`, `GET /v1/screener` | requests, errors, rate-limited (`429`) responses, status codes, p50/p95/p99 latency, requests/second |
| `stream` | `POST /v1/candles/stream-token`, then one SSE connection per worker | connections, `data:` lines (events), errors, connect p50/p95, events/second |
| `all` | Both of the above | Both result blocks |

A `5xx` response or a transport failure counts as an error. A `429` is counted separately as `rate_limited`, because a run that trips the gateway limiter is measuring the limiter rather than the read path; a baseline is only meaningful when that counter is zero. Latency is measured client-side, so it includes network and TLS time between the harness and the gateway.

### Run it

Against a local Compose stack:

```sh
make loadtest LOADTEST_ARGS="-base http://localhost:8080 -tenant 11111111-2222-3333-4444-555555555555 -duration 60s -concurrency 8"
```

Against an authenticated environment:

```sh
make loadtest LOADTEST_ARGS="-base https://staging.example -bearer \"$TOKEN\" -duration 120s -concurrency 16 -scenario all"
```

Directly:

```sh
cd tools/loadtest
go run . -base http://localhost:8080 -scenario stream -duration 60s
```

The report is written to `loadtest-<scenario>.json` unless `-out` is given. Keep the JSON with the run notes; that file is the measurement.

### Recorded baselines

Each row names the JSON report so the raw measurement travels with the summary.

| Date | Commit | Environment | Scenario | Concurrency | Requests | Errors | p50 | p95 | p99 | Throughput | Report |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-11-30 | `5d6ef60` + working-tree fixes | local Compose, gateway on `localhost:8080` | `api` / `candles` | 8 | 6011 | 0 | 27.1 ms | 47.1 ms | 60.3 ms | 100.2 rps | [2026-11-30-api.json](measurements/2026-11-30-api.json) |
| 2026-11-30 | `5d6ef60` + working-tree fixes | local Compose, gateway on `localhost:8080` | `api` / `indicators_batch` | 8 | 6011 | 0 | 24.4 ms | 41.3 ms | 54.9 ms | 100.2 rps | [2026-11-30-api.json](measurements/2026-11-30-api.json) |
| 2026-11-30 | `5d6ef60` + working-tree fixes | local Compose, gateway on `localhost:8080` | `api` / `screener` | 8 | 6011 | 0 | 22.6 ms | 38.0 ms | 52.0 ms | 100.2 rps | [2026-11-30-api.json](measurements/2026-11-30-api.json) |
| 2026-11-30 | `5d6ef60` + working-tree fixes | local Compose, gateway on `localhost:8080` | `stream`, 150 s | 3 | 3 connections / 6 events | 0 | 0.52 ms connect | 0.52 ms connect | — | 0.04 events/s | [2026-11-30-stream.json](measurements/2026-11-30-stream.json) |

When recording a run, also state:

- hardware or cluster shape (CPU/memory limits per service),
- datastore and broker placement (local containers vs managed services),
- whether alert-service workers and notifications were running,
- the symbol set and candle interval, because response size drives latency,
- whether the run used REST polling or WebSocket ingestion.

#### Baseline run context

Both reports come from a local Compose stack, started 2026-11-29 at 21:44 and 21:58 UTC (the file names carry the following day), measured on `5d6ef60` plus stream, ingest, and harness fixes from that period. What the reports record themselves:

- The API run made 6,011 requests per endpoint over 60 s at concurrency 8, all `200`, with zero errors and zero rate-limited responses. The three endpoints share one client pool, so ~100 rps each is ~300 rps aggregate.
- The stream run held 3 connections for 150 s, saw 6 `candle` events, and had no errors. Connect p50 and p95 are both 0.52 ms; with only three samples the percentiles land on the same value, so neither says much about connect cost.

Not recorded, and therefore **unknown** for these rows: the gateway rate limit in force (the ~300 rps aggregate with no `429` implies it was raised above the default 120/min), the symbol set and candle interval, per-service CPU and memory limits, and whether alert workers or notification delivery were running. Treat the API numbers as a regression baseline for this harness and stack shape rather than a capacity claim, and record those fields before the next run.

The stream row is a smoke baseline only: 150 s at 1m bars yields about two closed bars per connection, hence 6 events. Re-run the stream scenario over several bar intervals before quoting event throughput or SSE lag.

### Interpretation

- Compare runs only at the same concurrency, symbol set, and interval.
- A screener baseline at `interval=1m` over seven days is rejected by design (`422`); use `1h` for the default scenario.
- SSE event rate is bounded by the candle write cadence and the hub poll interval, not by client count. Many connections with few events means the stream is healthy but the pipeline is quiet; check candle freshness before concluding the stream is slow.
- Stream tokens expire after 60 seconds, so a long stream run reconnects. The harness mints a fresh token per attempt, so that churn is realistic and shows up as additional connections, not errors.
- Rates from a laptop-class Compose stack are not production capacity. Use them to detect regressions between commits, and re-run in the target environment before quoting capacity numbers. The SLO targets above are derived from the baseline table with about 3× headroom and must be re-confirmed where production runs.

### Known limitations

- The gateway exports HTTP latency histograms now, but these client-side harness numbers come from a different instrument; do not treat one as the other.
- The harness does not record server CPU or datastore load. Pair a run with `docker stats` or cluster metrics.
- Failure injection, rate-limit tuning, and soak tests beyond a few minutes are not covered. The outage drills below describe manual procedures instead.

---

## Runbooks

### Incident response

Use this when a Cryptoscope service is unavailable, returning errors, or not advancing data. It assumes access to the deployment (Compose or Kubernetes), Prometheus, and the dashboards above.

#### Severity

| Level | Definition | Examples |
| --- | --- | --- |
| SEV1 | Client data or writes are unavailable, or tenant isolation is in doubt | Gateway down, cross-tenant data visible, alert triggers lost |
| SEV2 | A major path is degraded with a workaround | Candle reads slow, one venue's ingestion stale, SSE not updating |
| SEV3 | Bounded or cosmetic impact | One symbol missing, notification retries, dashboard gap |

Declare SEV1 immediately for anything involving tenant isolation or credential exposure. Do not wait for a full diagnosis.

#### First five minutes

1. Confirm scope: `make ps` (Compose) or `kubectl -n cryptoscope get pods`.
2. Check gateway health: `curl -s localhost:8080/healthz` and the two proxied health routes.
3. Check scrape state: `up{job=~"cryptoscope.*"}` in Prometheus.
4. Check data freshness: `time() - cryptoscope_ingest_last_success_timestamp_seconds`.
5. Look at the last 15 minutes of logs for the affected service: `make logs` or `kubectl -n cryptoscope logs deploy/<service> --since=15m`.
6. Write down the timeline start, the affected tenant(s), and the first symptom. Correlate with the newest deploy or config change.

#### Triage by symptom

##### Gateway 5xx or all routes failing

- Is Redis reachable? The rate limiter fails open, so Redis loss should not cause 5xx, but gateway startup depends on configuration.
- Are downstream health routes failing? `GET /healthz/query-service` is not proxied; use `/healthz/command-service` and `/healthz/alert-service`.
- Check `INTERNAL_AUTH_TOKEN` consistency: a rotated token that reached only some services makes every proxied call return `401`.
- Check Keycloak reachability when `DEV_MODE=false`; JWKS fetch failures reject every authenticated request.

##### Candle reads empty or stale

- Query ClickHouse directly (credentials from the deployment secret): `SELECT max(open_time) FROM candles WHERE tenant_id = '<tenant>'`.
- If the table is advancing, the read path is the problem: check query-service logs and its internal token, then the gateway proxy.
- If it is not advancing, follow the ingestion path: provider reachability, Kafka topic lag, then stream-processor logs for write failures.
- Remember `buy_volume = 0` on pre-trade-ingestion candles is expected.

##### Ingestion stale for one venue

- `CryptoscopeIngestStale` is per source; check the other source to distinguish a provider outage from a shared problem.
- REST mode: inspect `cryptoscope_ingest_fetch_total{outcome="error"}` and the scheduler warnings naming missing symbols.
- Stream mode: search ingest logs for `reconnecting` and the backoff attempt count. Repeated disconnects with a token/cursor error usually mean the persisted cursor is ahead of the provider (for example after a provider rollback).
- A cursor that is stuck at or below a provider's newest id will not double-count because of the claim/release protocol, but it can skip trades; see [trade semantics](trade-semantics.md) before editing cursor handling.

##### Kafka consumer stuck or lag growing

- Check broker reachability from the processor and the consumer group: `kafka-consumer-groups --bootstrap-server kafka:9092 --describe --group cryptoscope-processor`.
- A DLQ publish failure leaves the source offset uncommitted by design, so the same malformed record is retried. If `market.ticks.dlq` is unavailable, restore it first; do not bypass the dead-letter write.
- For a replay, follow [drill 3](#drill-3--kafka-broker-down).

##### Alerts not firing

- Confirm `domain.events` is flowing and that alert-service is consuming it.
- Check `price_history` freshness for the tenant/series; a series with no closes cannot evaluate window comparators.
- Check the rule's cooldown and whether a composite rule is waiting on a missing series leg. Composite and spread rules suppress rather than fire on a missing leg.
- Check that the rule is not soft-deleted.

##### Notifications not arriving

- Query `notification_deliveries` and `delivery_attempts` for the last hour.
- `quiet_hours_enabled` defers delivery; confirm the tenant timezone and window.
- A missing or rotated `NOTIFICATION_SECRET_KEY` makes existing channel secrets undecryptable — the channel must be re-saved with a secret.
- Provider-side failures are visible as attempts with `last_error`; retries are bounded, so an exhausted delivery needs a manual re-send.

#### Mitigation and rollback

- Prefer restarting the smallest component: `make restart svc=<service>`.
- Roll back the most recent image or manifest change if the timeline aligns.
- Do not truncate ClickHouse tables or delete Kafka topics to clear an incident unless the data is known to be rebuildable and the action is approved.
- Rotating `INTERNAL_AUTH_TOKEN` requires updating the gateway and all downstream services together; a partial rotation is itself an outage.

#### Communication

Post an initial update within 15 minutes for SEV1/SEV2: impact, affected tenants, current hypothesis, next update time. Update at least every 30 minutes until mitigated.

#### After the incident

Write a short postmortem covering timeline, root cause, detection gap, and follow-ups. Add anything that needs code or configuration work to [the roadmap](roadmap.md), and add a regression test or alert where the gap allows it.

### Backup and restore

Covers PostgreSQL (watchlists, alert rules, triggers, `price_history`, `backfill_jobs`, `backtest_runs`, notification routing), ClickHouse (`candles`, `large_prints`), MongoDB (`raw_ticks`), and Kafka topic configuration.

#### Scope and objectives

| Store | Backup method | Restore method | Proposed RPO | Proposed RTO |
| --- | --- | --- | --- | --- |
| PostgreSQL | `pg_dump -Fc` | `pg_restore --clean` | 24 h | 1 h |
| ClickHouse | Native-format export per table | truncate + `INSERT … FORMAT Native` | 24 h (rebuildable from Kafka + archive) | 2 h |
| MongoDB | `mongodump --archive --gzip` | `mongorestore --archive --gzip --drop` | 24 h | 2 h |
| Kafka | topic list and topic configs only | recreate topics manually | n/a (stream) | 30 min |
| Redis | not backed up | not restored | n/a | immediate |

Redis holds rate-limit buckets and 24-hour ingest dedupe keys. Losing Redis means a small window of duplicate protection is lost, not data loss. Kafka messages are not copied; candles and the raw archive are the durable record.

These RPO/RTO values are proposals, not measured capabilities.

#### Prerequisites

- `POSTGRES_DSN`, `MONGO_URI`, `CLICKHOUSE_USER`, `CLICKHOUSE_PASSWORD` set for the environment being backed up.
- `pg_dump`/`pg_restore` on the host, or `PG_CONTAINER` pointing at a container that has them.
- Compose service names `clickhouse`, `mongo`, and `kafka`, or a `COMPOSE` override for another project name.
- A backup destination outside the datastore volumes, encrypted at rest. The scripts do not encrypt; use the storage layer or `age`/`gpg` around the directory.
- Never place backups in source control.

#### Take a backup

```sh
BACKUP_DIR=/secure/backups/$(date -u +%Y%m%dT%H%M%SZ) ./scripts/backup.sh
```

or `make backup BACKUP_DIR=...`.

Dry-run first when changing the script or the environment:

```sh
DRY_RUN=1 POSTGRES_DSN=... MONGO_URI=... CLICKHOUSE_USER=... CLICKHOUSE_PASSWORD=... \
  ./scripts/backup.sh
```

The script writes:

```
postgres.dump
clickhouse-candles.native        (only when the table exists)
clickhouse-large_prints.native   (only when the table exists)
mongo-cryptoscope.archive.gz
kafka-topics.txt
kafka-topic-configs.txt
counts.txt
manifest.txt
```

`manifest.txt` records the timestamp, git commit, and target hosts. It does not contain credentials. `counts.txt` records the source row counts per store (`store|table|count`), which `scripts/restore.sh` compares against the restored target. The script fails if the PostgreSQL dump or MongoDB archive is empty.

#### Verify a backup

1. Confirm file sizes are non-trivial: `ls -lh "$BACKUP_DIR"`. `backup.sh` already fails on an empty dump, so a zero-byte artifact means it was deleted or truncated after the run.
2. List the PostgreSQL archive contents without restoring: `pg_restore --list "$BACKUP_DIR/postgres.dump" | head`.
3. Check `counts.txt` against the source: each line is the row count the dump was taken with, and the restore compares against it.
4. Count ClickHouse rows in the backup by restoring into a scratch database, or compare file size against the previous run for an obvious drop.
5. Confirm `kafka-topics.txt` names the expected topics (`market.ticks.raw`, `market.ticks.dlq`, `domain.events`, `alerts.triggers`).
6. Copy the directory to off-host storage and record where it went.

#### Restore

Restoring is destructive. Always rehearse on a scratch stack first.

`restore.sh` preflights everything it can before touching a datastore: the backup artifacts, `pg_restore`/`psql` (host or `PG_CONTAINER`), the ClickHouse credentials, and the presence of `candles` and `large_prints` on the target. A missing table aborts before PostgreSQL is replaced. A brand-new ClickHouse has no schema, so start `stream-processor` once against that stack before restoring — it creates both tables at startup.

The run ends by comparing PostgreSQL, ClickHouse, and MongoDB row counts with `counts.txt` and exits non-zero on any mismatch, so "restore complete" means the target matches the backup's counts rather than merely that the commands exited 0. A backup taken before `counts.txt` existed still restores, with a warning that its counts were not compared.

```sh
BACKUP_DIR=/secure/backups/20261130T000000Z \
POSTGRES_DSN=postgresql://... MONGO_URI=mongodb://... \
CLICKHOUSE_USER=... CLICKHOUSE_PASSWORD=... \
RESTORE_CONFIRM=yes ./scripts/restore.sh
```

`RESTORE_MODE=append` skips the ClickHouse truncate and appends instead; use it only when the target tables are known to be empty or the duplicates are acceptable (the engine merges identical candle keys, but `large_prints` uses the print identity as its key).

After restoring:

- Run `alembic upgrade head` for command-service if the backup predates a migration.
- Start stream-processor once so it creates the ClickHouse schema. This is required *before* a restore into a new stack; the preflight refuses to run without `candles` and `large_prints`.
- Restart command-service, query-service, alert-service, and the gateway.
- Check `GET /v1/symbols` and one candle read with the gateway credentials.
- Check `price_history` row counts against the backup's tenant/series list.

#### Drill schedule

Run a restore drill at least quarterly and after any schema migration:

1. Provision a scratch stack with no production credentials, and start `stream-processor` once so ClickHouse has its `candles`/`large_prints` schema.
2. Restore the newest backup.
3. Record wall-clock restore time per store (this is the measured RTO).
4. Check the counts the restore prints against `counts.txt`, then compare a sample of candle closes, triggers, and rules by hand.
5. Delete the scratch stack and record the result in the table below.

| Date | Backup | PostgreSQL | ClickHouse | MongoDB | Measured RTO | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| 2026-12-01 | `backup-20261201T001731Z` (local Compose) | 1 rule, 1 watchlist, 2 triggers, 227 closes | 379 candles, 75 prints | 1,416 raw ticks | 3 s (backup 6 s) | Restored into scratch project `cryptoscope-drill` and database `cryptoscope_drill`; all seven counts matched `counts.txt`, `large_prints` and `raw_ticks` included. 33 KB PostgreSQL dump, so this validates the procedure, not a production RTO |

**What the drill found (all fixed):** `docker compose` could not be parsed without `--profile dev` because `frontend` depended on the profiled `keycloak`, and `make up-all` listed a `postgres` service the file does not define. The restore's post-check ran host `psql` under `|| true`, so a host without the client printed `psql: command not found` and still ended with "restore complete". Restoring into a ClickHouse without tables truncated *after* PostgreSQL had already been replaced, leaving a half-restored target. And the script never required `CLICKHOUSE_USER`/`CLICKHOUSE_PASSWORD` even though it needs them for every ClickHouse step.

#### Known gaps

- Kafka topic recreation is manual; there is no scripted restore of topic configuration.
- Redis is intentionally excluded, so rate-limit and dedupe state reset.
- The scripts assume the Compose service names; adapt `COMPOSE` for another deployment.
- Backups are not encrypted by the scripts.
- A new ClickHouse needs `stream-processor` to run once before a restore so the tables exist; the restore refuses to start without them.
- Prometheus TSDB, Loki chunks, and Grafana's database are not backed up. Dashboards and provisioning are in git, so only alert state and history are lost.
- Verification compares row counts, not contents; the sample close comparison in the drill steps stays manual.
- The measured RTO above used a 33 KB PostgreSQL dump and a few hundred rows. Re-measure with production-sized data before relying on the proposed 1–2 h RTOs.

### Outage and replay drills

Each drill answers one question: what does the platform do when a dependency disappears, and can it recover without manual data repair? Run them on a scratch stack, never against production. Record timings and observations in the log at the end.

#### What to record for every drill

- Start and end time, commit, and environment.
- The command that caused the outage and the first visible symptom.
- Whether clients saw an error, stale data, or a silent gap.
- Whether recovery was automatic, and how long it took.
- Any message loss (consumer lag did not drain, candles missing) and whether it was expected from the design.
- Alerts that fired, and alerts that should have fired but did not.

#### Drill 1 — PostgreSQL down

**Preconditions:** command-service and alert-service running with at least one watchlist, one alert rule, and trigger history.

1. Stop the PostgreSQL instance (`docker stop <pg>` or the managed equivalent).
2. Attempt a watchlist create and a rule list through the gateway.
3. Observe logs: command-service should fail the write; alert-service should fail trigger reads and history writes.
4. Confirm ingestion and candle reads are unaffected.
5. Restart PostgreSQL and retry both requests.

**Expected:** writes fail with a server error, no partial rule is persisted, and candle data continues. Alert evaluation may lose the event that arrived during the outage; `candle_updated` consumption is not durable across a long database outage, so check `price_history` freshness after recovery and backfill if needed.

#### Drill 2 — ClickHouse down

**Preconditions:** processor writing candles, query-service serving reads.

1. Stop ClickHouse.
2. Read `GET /v1/candles` and `GET /v1/screener` through the gateway.
3. Watch stream-processor logs; a candle write failure must leave the Kafka offset uncommitted and retry rather than drop the tick.
4. Restart ClickHouse and confirm the processor catches up (lag returns to zero).
5. Confirm candles that closed during the outage are present after recovery.

**Expected:** reads return errors (not empty success), the processor retries, and the backlog drains. If candles are missing, the offset was committed before the write was durable — file a bug. A failed candle write must also leave the aggregator at its pre-tick state, so Kafka redelivery cannot move the rollover tick into the following candle. `TestHandleReturnsErrorWhenCandleStoreFails` covers this retry path.

#### Drill 3 — Kafka broker down

**Preconditions:** ingest publishing, processor consuming, alert-service consuming `domain.events`.

1. Stop the broker.
2. Confirm ingestion logs publish failures and that dedupe claims are released so the next poll retries (no silently skipped ticks).
3. Confirm alert-service stops receiving events.
4. Restart the broker and watch consumer lag drain.
5. Verify a candle that closed during the outage produced exactly one trigger evaluation.

**Expected:** producers buffer or fail visibly, consumers catch up from committed offsets, and a redelivered tick is idempotent (dedupe, ReplacingMergeTree candle writes, same-key print rows).

##### Replay check

On a scratch consumer group, replay the tick topic from the earliest offset:

```sh
kafka-consumer-groups --bootstrap-server kafka:9092 \
  --group cryptoscope-processor-replay --reset-offsets --to-earliest \
  --topic market.ticks.raw --execute
```

Then run a processor instance with `KAFKA_CONSUMER_GROUP=cryptoscope-processor-replay` and confirm candle closes and volume do not double after the replay. `large_prints` rows converge on their key; `candles` rows converge through `ReplacingMergeTree`.

#### Drill 4 — Redis down

**Preconditions:** gateway rate limiting and ingest dedupe in use.

1. Stop Redis.
2. Send a burst of gateway requests and confirm the limiter fails open (requests are served) rather than returning errors.
3. Confirm ingestion still publishes. The dedupe store is unavailable, so duplicate protection is degraded but ticks are not dropped; check for cursor-store warnings in the poll logs.
4. Restart Redis and confirm rate limiting and dedupe resume.
5. Confirm cursor persistence resumes without skipping trades.

**Expected:** availability is preserved, at the cost of duplicate protection and rate limiting during the outage. This is a deliberate trade-off, not a bug.

#### Drill 5 — Provider outage or stale feed

1. Point one source at an unreachable base URL (`BINANCE_BASE_URL=http://127.0.0.1:1`) and restart ingest-service.
2. Confirm `cryptoscope_ingest_fetch_total{outcome="error"}` rises and `CryptoscopeIngestStale` would fire at the configured threshold.
3. Confirm the other source continues and candles for its symbols advance.
4. Restore the URL and confirm the last-success timestamp recovers.

**Expected:** the failure is attributed to one source and one set of symbols, not to the whole pipeline.

#### Drill log

| Date | Drill | Result | Gaps found |
| --- | --- | --- | --- |
| 2026-12-06 | PostgreSQL, ClickHouse, and Kafka restart recovery on isolated Compose scratch project | Passed at the datastore/broker layer: PostgreSQL and ClickHouse marker rows survived restart; Kafka recovered and replayed a produced marker message after broker restart. Scratch volumes and containers were removed. | Full application-level checks (gateway errors, processor retry/lag, and consumer-group replay) could not run: Python service image build failed because pip reported a dependency hash mismatch (`89c611…` expected, `4d502c…` received). No application images or live consumer were available. |
