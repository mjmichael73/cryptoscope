# Alert service

Python/FastAPI consumer that reads `domain.events`, evaluates active PostgreSQL alert rules on `candle_updated` events, persists trigger history, publishes alert events, and sends optional notifications.

The service shares `alert_rules`, `alert_triggers`, and `price_history` with command-service migrations. Notification adapters currently support SMTP email, Slack incoming webhooks, Telegram bots, and a generic webhook.

Rolling closes are kept in memory for evaluation and written to the `price_history` table on every `candle_updated` event, keyed by tenant, symbol, interval, and candle open time. Startup hydrates the in-memory windows from that table, so percent-change, crossing, and RSI rules do not restart warm; if the table cannot be read the service logs the failure and starts with empty windows. Each write prunes a series to `PRICE_HISTORY_MAXLEN` rows (default 480).

Administrators can repopulate one series from historical ClickHouse candles through the gateway's `POST /v1/admin/price-history/backfill`. The Admin page loads the tenant's registered symbols into a dropdown and can queue a job for one symbol or every registered symbol. With the default `PRICE_HISTORY_MAXLEN=480`, the lookback field accepts 1–1 days for `1m`, 1–2 for `5m`, 1–21 for `1h`, and 1–481 for `1d`; the worker clamps each request to 481 candles. The request only queues a job (the gateway returns `202`), which a background worker then claims from the `backfill_jobs` table. The worker reads the candle range from query-service over `QUERY_SERVICE_URL` (default `http://query-service:8001`) using the shared internal token, writes `price_history`, refreshes the in-memory series, and records `pending` → `running` → `succeeded`/`failed`/`cancelled` with imported/stored counts and any error. Jobs are claimed with `FOR UPDATE SKIP LOCKED`, so multiple replicas do not run the same job, and a `running` job whose worker disappeared is failed after a 15-minute lease.

Admins can cancel a queued or running job through `POST /v1/admin/price-history/backfill/{job_id}/cancel`, proxied by the gateway. A pending job is never claimed; a running one is marked cancelled and the worker stops at its next checkpoint (before the fetch or before the write), and completion cannot overwrite a cancellation. Cancelling a terminal job returns `409`.

A failed job can be retried with `POST /v1/admin/price-history/backfill/{job_id}/retry`, which resets that job to `pending`, clears its error and counts, and lets the next worker pass re-run it. Only `failed` jobs can be retried; concurrent retries are resolved by the conditional update, so the job is queued at most once.

The gateway enforces the `admin` realm role on the job routes and the alert service only accepts them from the gateway's shared internal token; every job list and lookup is scoped to the forwarded tenant.

HTTP routes are listed in [the API reference](../../docs/api.md). Every route except `/healthz` requires the gateway-forwarded `X-Tenant-Id` header: list, detail, acknowledge, and clear all filter on that tenant, and another tenant's record is reported as `404`. The header is trusted as the service's internal contract, so keep this service reachable only through the gateway; tests in `tests/test_routes.py` cover the cross-tenant cases.

Run `make test-alert` and `make lint-python` from the repository root when validation is requested. Configuration is defined in `app/settings.py`.
