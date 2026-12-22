from __future__ import annotations

from cryptoscope_shared.settings import BaseServiceSettings
from pydantic import Field, model_validator


class Settings(BaseServiceSettings):
    service_name: str = "alert-service"

    postgres_dsn: str = Field(
        default="postgresql+asyncpg://cryptoscope:cryptoscope@postgres:5432/cryptoscope",
        alias="POSTGRES_DSN",
    )

    events_topic: str = Field(default="domain.events", alias="KAFKA_TOPIC_EVENTS")
    alerts_topic: str = Field(default="alerts.triggers", alias="KAFKA_TOPIC_ALERTS")

    http_port: int = Field(default=8003, alias="ALERT_SERVICE_HTTP_PORT")

    # Read side used by asynchronous price-history backfill jobs. The alert
    # service fetches candles through query-service with the shared internal
    # token rather than reading ClickHouse directly.
    query_service_url: str = Field(
        default="http://query-service:8001", alias="QUERY_SERVICE_URL"
    )
    backfill_poll_interval_seconds: float = Field(
        default=2.0, alias="BACKFILL_POLL_INTERVAL_SECONDS"
    )
    # How often the backtest worker looks for a queued run.
    backtest_poll_interval_seconds: float = Field(
        default=2.0, alias="BACKTEST_POLL_INTERVAL_SECONDS"
    )

    # Notification channels (all optional — empty means notifications disabled)
    smtp_host: str = Field(default="", alias="SMTP_HOST")
    smtp_port: int = Field(default=587, alias="SMTP_PORT")
    smtp_username: str = Field(default="", alias="SMTP_USERNAME")
    smtp_password: str = Field(default="", alias="SMTP_PASSWORD")
    smtp_from: str = Field(default="", alias="SMTP_FROM")
    smtp_to: str = Field(default="", alias="SMTP_TO")  # comma-separated

    slack_webhook_url: str = Field(default="", alias="SLACK_WEBHOOK_URL")

    telegram_bot_token: str = Field(default="", alias="TELEGRAM_BOT_TOKEN")
    telegram_chat_id: str = Field(default="", alias="TELEGRAM_CHAT_ID")

    # Tenant channel secrets are encrypted with this key before storage. When
    # empty, creating a channel that needs a secret is rejected; the legacy
    # environment channels keep working.
    notification_secret_key: str = Field(
        default="", alias="NOTIFICATION_SECRET_KEY"
    )
    notification_poll_interval_seconds: float = Field(
        default=1.0, alias="NOTIFICATION_POLL_INTERVAL_SECONDS"
    )

    # Rolling close history per (tenant, symbol, interval) used by crossing,
    # percent change and RSI comparators. 480 closes of 1m candles ≈ 8 hours.
    # Backfill jobs also use it to bound how many candles they request.
    price_history_maxlen: int = Field(default=480, alias="PRICE_HISTORY_MAXLEN")

    # Retained closes per series, in memory and in PostgreSQL. Spread rules
    # baseline their z-score/percentile against the full retained pair history,
    # so this is deliberately longer than the evaluation window above: the
    # default covers about a week of 1m candles (or 70 days of 1h candles).
    price_history_retention_maxlen: int = Field(
        default=10080, alias="PRICE_HISTORY_RETENTION_MAXLEN"
    )

    # Forced orders retained per (tenant, symbol) for the liquidation
    # comparators, in memory and in PostgreSQL. A cascade emits many orders,
    # so this is deliberately larger than the close history.
    liquidation_history_maxlen: int = Field(
        default=10000, alias="LIQUIDATION_HISTORY_MAXLEN"
    )

    # Depth observations retained per (tenant, symbol) for the book-imbalance
    # comparators, in memory and in PostgreSQL.
    imbalance_history_maxlen: int = Field(
        default=5000, alias="IMBALANCE_HISTORY_MAXLEN"
    )

    # Large prints retained per (tenant, symbol) for the large-print
    # comparators, in memory and in PostgreSQL.
    large_print_history_maxlen: int = Field(
        default=10000, alias="LARGE_PRINT_HISTORY_MAXLEN"
    )

    @model_validator(mode="after")
    def _retention_covers_evaluation_window(self) -> Settings:
        if self.price_history_retention_maxlen < self.price_history_maxlen:
            raise ValueError(
                "PRICE_HISTORY_RETENTION_MAXLEN must be at least PRICE_HISTORY_MAXLEN"
            )
        return self

    webhook_url: str = Field(default="", alias="ALERT_WEBHOOK_URL")
    webhook_auth_header: str = Field(default="", alias="ALERT_WEBHOOK_AUTH")

    # Derivatives poller: funding/open-interest samples behind the chart
    # overlay and the funding alert rules. Off by default so tests and a bare
    # stack make no outbound calls; the Compose stack turns it on.
    derivatives_poll_enabled: bool = Field(
        default=False, alias="DERIVATIVES_POLL_ENABLED"
    )
    derivatives_poll_seconds: float = Field(
        default=60.0, alias="DERIVATIVES_POLL_SECONDS"
    )
    derivatives_symbols: str = Field(
        default="BTCUSDT,ETHUSDT", alias="DERIVATIVES_SYMBOLS"
    )
    binance_futures_url: str = Field(
        default="https://fapi.binance.com", alias="BINANCE_FUTURES_URL"
    )

    # Daily market digest schedule: the hour is per tenant, the timezone and
    # poll cadence are deployment-wide.
    market_digest_timezone: str = Field(default="UTC", alias="MARKET_DIGEST_TIMEZONE")
    market_digest_poll_seconds: float = Field(
        default=60.0, alias="MARKET_DIGEST_POLL_SECONDS"
    )

    @property
    def sqlalchemy_dsn(self) -> str:
        dsn = self.postgres_dsn
        if dsn.startswith("postgres://"):
            dsn = dsn.replace("postgres://", "postgresql+asyncpg://", 1)
        elif dsn.startswith("postgresql://"):
            dsn = dsn.replace("postgresql://", "postgresql+asyncpg://", 1)
        return dsn.split("?", 1)[0]
