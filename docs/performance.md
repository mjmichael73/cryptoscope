# Load testing and latency baselines

`tools/loadtest` measures the gateway read path and SSE delivery using only the
Go standard library. It exists so API and streaming latency/throughput numbers
are recorded from a run instead of inferred from code.

## What it measures

| Scenario | Requests | Reported |
| --- | --- | --- |
| `api` | `GET /v1/candles`, `GET /v1/indicators/batch`, `GET /v1/screener` | requests, errors, status codes, p50/p95/p99 latency, requests/second |
| `stream` | `POST /v1/candles/stream-token`, then one SSE connection per worker | connections, `data:` lines (events), errors, connect p50/p95, events/second |
| `all` | Both of the above | Both result blocks |

A 5xx or `429` response counts as an error. Latency is measured client-side, so
it includes network and TLS time between the harness and the gateway.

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

Fill this table from actual reports. It is **empty on purpose**: no run has been
recorded yet.

| Date | Commit | Environment | Scenario | Concurrency | Requests | Errors | p50 | p95 | p99 | Throughput | Report |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| — | — | — | — | — | — | — | — | — | — | — | not measured |

When recording a run, also state:

- hardware or cluster shape (CPU/memory limits per service),
- datastore and broker placement (local containers vs managed services),
- whether alert-service workers and notifications were running,
- the symbol set and candle interval, because response size drives latency,
- whether the run used REST polling or WebSocket ingestion.

## Interpretation

- Compare runs only at the same concurrency, symbol set, and interval.
- A screener baseline at `interval=1m` over seven days is rejected by design
  (`422`); use `1h` for the default scenario.
- SSE event rate is bounded by the candle write cadence and the hub poll
  interval, not by client count. Many connections with few events means the
  stream is healthy but the pipeline is quiet; check candle freshness before
  concluding the stream is slow.
- Stream tokens expire after 60 seconds, so a long stream run reconnects. That
  churn is realistic and shows up as additional connections, not errors.
- Rates from a laptop-class Compose stack are not production capacity. Use them
  to detect regressions between commits, and re-run in the target environment
  before quoting capacity numbers.

## Known limitations

- No Prometheus histogram exists for HTTP latency; these numbers do not feed
  dashboards or alerts automatically.
- The harness does not record server CPU or datastore load. Pair a run with
  `docker stats` or cluster metrics.
- Failure injection, rate-limit tuning, and soak tests beyond a few minutes are
  not covered. The outage runbook describes manual drills instead.
