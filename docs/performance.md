# Load testing and latency baselines

`tools/loadtest` measures the gateway read path and SSE delivery using only the
Go standard library. It exists so API and streaming latency/throughput numbers
are recorded from a run instead of inferred from code.

## What it measures

| Scenario | Requests | Reported |
| --- | --- | --- |
| `api` | `GET /v1/candles`, `GET /v1/indicators/batch`, `GET /v1/screener` | requests, errors, rate-limited (`429`) responses, status codes, p50/p95/p99 latency, requests/second |
| `stream` | `POST /v1/candles/stream-token`, then one SSE connection per worker | connections, `data:` lines (events), errors, connect p50/p95, events/second |
| `all` | Both of the above | Both result blocks |

A `5xx` response or a transport failure counts as an error. A `429` is counted
separately as `rate_limited`, because a run that trips the gateway limiter is
measuring the limiter rather than the read path; a baseline is only meaningful
when that counter is zero. Latency is measured client-side, so it includes
network and TLS time between the harness and the gateway.

## Run it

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

The report is written to `loadtest-<scenario>.json` unless `-out` is given. Keep
the JSON with the run notes; that file is the measurement.

## Recording a baseline

Fill this table from actual reports. Each row names the JSON report so the raw
measurement travels with the summary.

| Date | Commit | Environment | Scenario | Concurrency | Requests | Errors | p50 | p95 | p99 | Throughput | Report |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-11-30 | `5d6ef60` + working-tree fixes | local Compose, gateway on `localhost:8080` | `api` / `candles` | 8 | 6011 | 0 | 27.1 ms | 47.1 ms | 60.3 ms | 100.2 rps | [2026-11-30-api.json](perf-reports/2026-11-30-api.json) |
| 2026-11-30 | `5d6ef60` + working-tree fixes | local Compose, gateway on `localhost:8080` | `api` / `indicators_batch` | 8 | 6011 | 0 | 24.4 ms | 41.3 ms | 54.9 ms | 100.2 rps | [2026-11-30-api.json](perf-reports/2026-11-30-api.json) |
| 2026-11-30 | `5d6ef60` + working-tree fixes | local Compose, gateway on `localhost:8080` | `api` / `screener` | 8 | 6011 | 0 | 22.6 ms | 38.0 ms | 52.0 ms | 100.2 rps | [2026-11-30-api.json](perf-reports/2026-11-30-api.json) |
| 2026-11-30 | `5d6ef60` + working-tree fixes | local Compose, gateway on `localhost:8080` | `stream`, 150 s | 3 | 3 connections / 6 events | 0 | 0.52 ms connect | 0.52 ms connect | — | 0.04 events/s | [2026-11-30-stream.json](perf-reports/2026-11-30-stream.json) |

When recording a run, also state:

- hardware or cluster shape (CPU/memory limits per service),
- datastore and broker placement (local containers vs managed services),
- whether alert-service workers and notifications were running,
- the symbol set and candle interval, because response size drives latency,
- whether the run used REST polling or WebSocket ingestion.

### Baseline run context

Both reports come from a local Compose stack, started 2026-11-29 at 21:44 and
21:58 UTC (the file names carry the following day), measured on `5d6ef60` plus
the stream, ingest, and harness fixes recorded in the changelog alongside this
page. What the reports record themselves:

- The API run made 6,011 requests per endpoint over 60 s at concurrency 8, all
  `200`, with zero errors and zero rate-limited responses. The three endpoints
  share one client pool, so ~100 rps each is ~300 rps aggregate.
- The stream run held 3 connections for 150 s, saw 6 `candle` events, and had no
  errors. Connect p50 and p95 are both 0.52 ms; with only three samples the
  percentiles land on the same value, so neither says much about connect cost.

Not recorded, and therefore **unknown** for these rows: the gateway rate limit in
force (the ~300 rps aggregate with no `429` implies it was raised above the
default 120/min), the symbol set and candle interval, per-service CPU and memory
limits, and whether alert workers or notification delivery were running. Treat
the API numbers as a regression baseline for this harness and stack shape rather
than a capacity claim, and record those fields before the next run.

The stream row is a smoke baseline only: 150 s at 1m bars yields about two
closed bars per connection, hence 6 events. Re-run the stream scenario over
several bar intervals before quoting event throughput or SSE lag.

## Interpretation

- Compare runs only at the same concurrency, symbol set, and interval.
- A screener baseline at `interval=1m` over seven days is rejected by design
  (`422`); use `1h` for the default scenario.
- SSE event rate is bounded by the candle write cadence and the hub poll
  interval, not by client count. Many connections with few events means the
  stream is healthy but the pipeline is quiet; check candle freshness before
  concluding the stream is slow.
- Stream tokens expire after 60 seconds, so a long stream run reconnects. The
  harness mints a fresh token per attempt, so that churn is realistic and shows
  up as additional connections, not errors.
- Rates from a laptop-class Compose stack are not production capacity. Use them
  to detect regressions between commits, and re-run in the target environment
  before quoting capacity numbers. The SLO targets in
  [operations](operations.md) (p95 ≤ 150 ms for `candles`, `indicators/batch`,
  and `screener` at concurrency 8) are derived from the baseline table above
  with about 3× headroom and must be re-confirmed where production runs.

## Known limitations

- The gateway exports HTTP latency histograms now, but these client-side harness numbers come from a different instrument; do not treat one as the other.
- The harness does not record server CPU or datastore load. Pair a run with
  `docker stats` or cluster metrics.
- Failure injection, rate-limit tuning, and soak tests beyond a few minutes are
  not covered. The outage runbook describes manual drills instead.
