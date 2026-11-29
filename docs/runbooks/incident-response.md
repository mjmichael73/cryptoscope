# Incident response

Use this when a cryptoscope service is unavailable, returning errors, or not
advancing data. It assumes access to the deployment (Compose or Kubernetes),
Prometheus, and the dashboards listed in [operations](../operations.md).

## Severity

| Level | Definition | Examples |
| --- | --- | --- |
| SEV1 | Client data or writes are unavailable, or tenant isolation is in doubt | Gateway down, cross-tenant data visible, alert triggers lost |
| SEV2 | A major path is degraded with a workaround | Candle reads slow, one venue's ingestion stale, SSE not updating |
| SEV3 | Bounded or cosmetic impact | One symbol missing, notification retries, dashboard gap |

Declare SEV1 immediately for anything involving tenant isolation or credential
exposure. Do not wait for a full diagnosis.

## First five minutes

1. Confirm scope: `make ps` (Compose) or `kubectl -n cryptoscope get pods`.
2. Check gateway health: `curl -s localhost:8080/healthz` and the two proxied
   health routes.
3. Check scrape state: `up{job=~"cryptoscope.*"}` in Prometheus.
4. Check data freshness: `time() - cryptoscope_ingest_last_success_timestamp_seconds`.
5. Look at the last 15 minutes of logs for the affected service:
   `make logs` or `kubectl -n cryptoscope logs deploy/<service> --since=15m`.
6. Write down the timeline start, the affected tenant(s), and the first symptom.
   Correlate with the newest deploy or config change.

## Triage by symptom

### Gateway 5xx or all routes failing

- Is Redis reachable? The rate limiter fails open, so Redis loss should not cause
  5xx, but gateway startup depends on configuration.
- Are downstream health routes failing? `GET /healthz/query-service` is not
  proxied; use `/healthz/command-service` and `/healthz/alert-service`.
- Check `INTERNAL_AUTH_TOKEN` consistency: a rotated token that reached only some
  services makes every proxied call return `401`.
- Check Keycloak reachability when `DEV_MODE=false`; JWKS fetch failures reject
  every authenticated request.

### Candle reads empty or stale

- Query ClickHouse directly (credentials from the deployment secret):
  `SELECT max(open_time) FROM candles WHERE tenant_id = '<tenant>'`.
- If the table is advancing, the read path is the problem: check query-service
  logs and its internal token, then the gateway proxy.
- If it is not advancing, follow the ingestion path: provider reachability,
  Kafka topic lag, then stream-processor logs for write failures.
- Remember `buy_volume = 0` on pre-trade-ingestion candles is expected.

### Ingestion stale for one venue

- `CryptoscopeIngestStale` is per source; check the other source to distinguish a
  provider outage from a shared problem.
- REST mode: inspect `cryptoscope_ingest_fetch_total{outcome="error"}` and the
  scheduler warnings naming missing symbols.
- Stream mode: search ingest logs for `reconnecting` and the backoff attempt
  count. Repeated disconnects with a token/cursor error usually mean the persisted
  cursor is ahead of the provider (for example after a provider rollback).
- A cursor that is stuck at or below a provider's newest id will not double-count
  because of the claim/release protocol, but it can skip trades; see
  `docs/trade-semantics.md` before editing cursor handling.

### Kafka consumer stuck or lag growing

- Check broker reachability from the processor and the consumer group:
  `kafka-consumer-groups --bootstrap-server kafka:9092 --describe --group cryptoscope-processor`.
- A DLQ publish failure leaves the source offset uncommitted by design, so the
  same malformed record is retried. If `market.ticks.dlq` is unavailable, restore
  it first; do not bypass the dead-letter write.
- For a replay, follow [outage drills](outage-drills.md#drill-3-kafka-broker-down).

### Alerts not firing

- Confirm `domain.events` is flowing and that alert-service is consuming it.
- Check `price_history` freshness for the tenant/series; a series with no closes
  cannot evaluate window comparators.
- Check the rule's cooldown and whether a composite rule is waiting on a missing
  series leg. Composite and spread rules suppress rather than fire on a missing
  leg.
- Check that the rule is not soft-deleted.

### Notifications not arriving

- Query `notification_deliveries` and `delivery_attempts` for the last hour.
- `quiet_hours_enabled` defers delivery; confirm the tenant timezone and window.
- A missing or rotated `NOTIFICATION_SECRET_KEY` makes existing channel secrets
  undecryptable — the channel must be re-saved with a secret.
- Provider-side failures are visible as attempts with `last_error`; retries are
  bounded, so an exhausted delivery needs a manual re-send.

## Mitigation and rollback

- Prefer restarting the smallest component: `make restart svc=<service>`.
- Roll back the most recent image or manifest change if the timeline aligns.
- Do not truncate ClickHouse tables or delete Kafka topics to clear an incident
  unless the data is known to be rebuildable and the action is approved.
- Rotating `INTERNAL_AUTH_TOKEN` requires updating the gateway and all downstream
  services together; a partial rotation is itself an outage.

## Communication

Post an initial update within 15 minutes for SEV1/SEV2: impact, affected
tenants, current hypothesis, next update time. Update at least every 30 minutes
until mitigated.

## After the incident

Write a short postmortem covering timeline, root cause, detection gap, and
follow-ups. Add anything that needs code or configuration work to the production
operations section of [the roadmap](../roadmap.md), and add a regression test or
alert where the gap allows it.
