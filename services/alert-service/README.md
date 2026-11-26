# Alert service

Python/FastAPI consumer that reads `domain.events`, evaluates active PostgreSQL alert rules on `candle_updated` events, persists trigger history, publishes alert events, and sends optional notifications.

The service shares `alert_rules` and `alert_triggers` with command-service migrations. Notification adapters currently support SMTP email, Slack incoming webhooks, Telegram bots, and a generic webhook. Rolling close history is process-local and is lost on restart.

HTTP routes are listed in [the API reference](../../docs/API.md). Every route except `/healthz` requires the gateway-forwarded `X-Tenant-Id` header: list, detail, acknowledge, and clear all filter on that tenant, and another tenant's record is reported as `404`. The header is trusted as the service's internal contract, so keep this service reachable only through the gateway; tests in `tests/test_routes.py` cover the cross-tenant cases.

Run `make test-alert` and `make lint-python` from the repository root when validation is requested. Configuration is defined in `app/settings.py`.
