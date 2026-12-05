# Service levels and operations

This page defines what "healthy" means for cryptoscope, which signals measure
it, and where the operational procedures live. The SLO targets below were
**adopted on December 5, 2026** from the measured local-stack baseline in
`docs/performance.md` (candle read p95 47 ms, batched indicators 41 ms,
screener 38 ms at concurrency 8, zero rate-limited responses), with roughly
3× headroom over the local numbers. That baseline is not production capacity:
re-measure with `tools/loadtest` in the target environment and tighten or
revise the targets there. The availability objective stays a proposal until
the gateway exports a request histogram.

## Service-level indicators

| SLI | Definition | Signal today |
| --- | --- | --- |
| Gateway availability | Fraction of `/v1/*` requests that return a non-5xx response | Not exported as a Prometheus metric; derive from gateway logs and traces, or add a histogram before adopting an availability SLO |
| Candle read latency | Server-side duration of `GET /v1/candles` | OpenTelemetry traces; no Prometheus histogram |
| Batched indicator latency | Server-side duration of `GET /v1/indicators/batch` | OpenTelemetry traces; no Prometheus histogram |
| Screener latency | Server-side duration of `GET /v1/screener` | OpenTelemetry traces; no Prometheus histogram |
| SSE delivery freshness | Time between a candle write and the matching `candle` SSE event | Client-observed by the load test and the Dashboard's `Live` badge; no server metric |
| Ingestion freshness | Age of the last successful provider poll (REST) or published stream tick (WebSocket) | `cryptoscope_ingest_last_success_timestamp_seconds{source}` |
| Ingestion error rate | Share of provider polls classified `error` | `cryptoscope_ingest_fetch_total{source,outcome}` |
| Ingestion coverage | Requested symbols a poll could not price, and the current covered/missing state per symbol | `cryptoscope_ingest_missing_symbols_total{source,symbol}`, `cryptoscope_ingest_symbol_covered{source,symbol}`, `cryptoscope_ingest_symbol_last_poll_timestamp_seconds{source,symbol}`; REST polls also persist the same snapshot in Redis (`ingest:coverage:<source>:<symbol>`) so it survives restarts |
| Alert evaluation lag | Age of the newest `candle_updated` event processed per tenant/series | Not exported; compare `price_history` row timestamps with candle open times |
| Notification delivery success | Deliveries that reach `sent` within the retry window | `notification_deliveries` and `delivery_attempts` tables (SQL, not metrics) |
| Scrape health | Prometheus can scrape each target | `up{job=~"cryptoscope.*"}` |

Where an SLI has no metric, the gap is listed here on purpose. Do not add an
alert that references a metric name that no service exports. Concretely,
`deploy/prometheus.yaml` scrapes `command-service:8002/metrics` and
`query-service:8001/metrics`, but neither Python service exposes a Prometheus
endpoint, so scrape-health alerting is limited to `ingest-service`,
`stream-processor`, and `api-gateway`. Fixing that scrape configuration or
adding the endpoints is a prerequisite for the availability SLO.

## Objectives

| Objective | Target | Window | Measurement |
| --- | --- | --- | --- |
| Gateway availability (proposed) | 99.9% non-5xx | 30 days | HTTP access logs until a histogram exists |
| Candle read p95 | ≤ 150 ms at concurrency 8 (baseline 47 ms) | 30 days | `tools/loadtest -scenario api` |
| Batched indicator p95 | ≤ 150 ms at concurrency 8 (baseline 41 ms) | 30 days | `tools/loadtest -scenario api` |
| Screener p95 | ≤ 150 ms at concurrency 8 (baseline 38 ms) | 30 days | `tools/loadtest -scenario api` |
| SSE event p95 end-to-end | ≤ 2 s from candle write to client receipt | 30 days | `tools/loadtest -scenario stream` plus server logs |
| Ingestion freshness | Last success < 2× poll interval (REST) or last stream tick < 60 s (WebSocket) | 1 hour | `CryptoscopeIngestStale` alert (threshold tuned to the configured interval) |
| Ingestion error rate | < 1% of polls over 1 hour | 1 hour | `cryptoscope:ingest_fetch_error_ratio:rate5m` |
| Alert evaluation lag | < 60 s behind the newest candle | 1 hour | SQL against `price_history` |
| Backup restore drill | Restore verified within RTO (proposed 4 h) | per drill | `docs/runbooks/backup-restore.md` |

The latency targets are adopted from the recorded local baseline with about
3× headroom. That baseline was measured on one Compose host with the gateway
rate limit raised and no production data volume, so the targets must be
re-confirmed in the target environment (and alerted on once the gateway
exports latency histograms); they do not claim production capacity or
availability.

## Alert thresholds

Encoded in `deploy/prometheus/alerts.yaml` and loaded by
`deploy/prometheus.yaml`:

| Alert | Condition | Severity | Why this threshold |
| --- | --- | --- | --- |
| `CryptoscopeScrapeTargetDown` | `up == 0` for 2m | critical | Two missed 15s scrapes |
| `CryptoscopeIngestStale` | No successful poll for 300s, sustained 5m | critical | 20 missed 15s polls; raise with `INGEST_POLL_INTERVAL_SECONDS` |
| `CryptoscopeIngestFetchErrors` | Error ratio > 10% over 5m, sustained 10m | warning | Provider/transport failure, not one unlisted symbol |
| `CryptoscopeIngestMissingSymbols` | Any missing-symbol increase over 15m | warning | Delisting, mapping change, or per-symbol outage |

Not yet alertable, because the metric does not exist: gateway 5xx rate, API p95
latency, SSE lag, alert evaluation lag, notification delivery failures. The
runbooks describe the manual checks that stand in for them.

## Dashboards

- `deploy/grafana-dashboards/cryptoscope-overview.json`
- `deploy/grafana-dashboards/cryptoscope-gateway.json`
- `deploy/grafana-dashboards/cryptoscope-ingest.json`

Dashboard presence does not prove that a panel's metric is exported; check the
query against a live Prometheus before relying on it.

## Runbooks

- [Incident response](runbooks/incident-response.md)
- [Backup and restore](runbooks/backup-restore.md)
- [Outage and replay drills](runbooks/outage-drills.md)
- [Troubleshooting](../docs/TROUBLESHOOTING.md) for symptom-first checks

## Error budget policy

When a proposed objective is missed for a 30-day window:

1. Freeze feature work on the owning service until the cause is understood.
2. Record the incident in the roadmap's production-operations section.
3. Add a regression test or alert that would have caught it earlier.
4. Re-baseline the objective with the load test rather than loosening it
   silently.

## Review cadence

Review this page whenever a service adds or removes a metric, when the poll
interval or rate limits change, and after every drill or incident. SLO targets
without a matching measurement are placeholders and must be labelled as such.

## Verification status

- The alert rules load through Prometheus configuration, but they were not
  evaluated against a running Prometheus for this change.
- The load-test harness has unit tests and two recorded runs against a local
  Compose stack (`docs/perf-reports/2026-11-30-api.json` and
  `2026-11-30-stream.json`, summarized in `docs/performance.md`). The stream run
  is a 150 s smoke baseline, and neither report records the symbol set, candle
  interval, per-service resource limits, or the rate limit in force.
- The backup and restore drill was executed on 2026-12-01 against a local
  Compose stack and a scratch project/database: every restored count matched the
  backup, and it took 6 s to back up and 3 s to restore a 33 KB PostgreSQL dump,
  379 candles, 75 prints, and 1,416 raw documents. That is a procedure check on
  a tiny dataset, not a measured production RTO; Prometheus, Loki, and Grafana
  state remain unbacked-up. Details are in
  `docs/runbooks/backup-restore.md`.
