"""Command service settings.

We extend the shared base so every service reads the same core variables the
same way, then add the write-side specific ones.
"""

from __future__ import annotations

from cryptoscope_shared.settings import BaseServiceSettings
from pydantic import Field


class Settings(BaseServiceSettings):
    service_name: str = "command-service"

    postgres_dsn: str = Field(
        default="postgresql+asyncpg://cryptoscope:cryptoscope@postgres:5432/cryptoscope",
        alias="POSTGRES_DSN",
    )

    redis_addr: str = Field(default="redis:6379", alias="REDIS_ADDR")
    redis_password: str = Field(default="", alias="REDIS_PASSWORD")
    redis_db: int = Field(default=0, alias="REDIS_DB")

    events_topic: str = Field(default="domain.events", alias="KAFKA_TOPIC_EVENTS")

    http_port: int = Field(default=8002, alias="COMMAND_SERVICE_HTTP_PORT")
    # Read side the copilot calls for market data. It uses the shared internal
    # token, like alert-service's backfill and backtest reads.
    query_service_url: str = Field(
        default="http://query-service:8001", alias="QUERY_SERVICE_URL"
    )
    llm_api_key: str = Field(default="", alias="LLM_API_KEY")
    llm_base_url: str = Field(default="https://api.openai.com/v1", alias="LLM_BASE_URL")
    llm_model: str = Field(default="gpt-4o-mini", alias="LLM_MODEL")
    llm_api_format: str = Field(default="openai", alias="LLM_API_FORMAT")
    llm_auth_header: str = Field(default="", alias="LLM_AUTH_HEADER")
    llm_auth_scheme: str = Field(default="", alias="LLM_AUTH_SCHEME")
    llm_auth_required: bool = Field(default=True, alias="LLM_AUTH_REQUIRED")
    llm_extra_headers: str = Field(default="{}", alias="LLM_EXTRA_HEADERS")
    llm_max_tokens: int = Field(default=1200, alias="LLM_MAX_TOKENS")

    # Per-tenant daily copilot budget, kept in the llm_usage ledger. Zero
    # disables the matching cap. Cost is estimated from the token count at
    # LLM_COST_PER_1K_TOKENS, so set that to the model's real blended price.
    llm_daily_token_limit: int = Field(default=200_000, alias="LLM_DAILY_TOKEN_LIMIT")
    llm_daily_cost_limit_usd: float = Field(
        default=5.0, alias="LLM_DAILY_COST_LIMIT_USD"
    )
    llm_cost_per_1k_tokens: float = Field(
        default=0.002, alias="LLM_COST_PER_1K_TOKENS"
    )

    # Signs share-link tokens (HMAC over the share id). Falling back to the
    # internal auth token keeps dev and tests working with no extra secret;
    # production should set its own so rotating one does not rotate both.
    share_token_secret: str = Field(default="", alias="SHARE_TOKEN_SECRET")

    @property
    def share_secret(self) -> str:
        return self.share_token_secret or self.internal_auth_token

    @property
    def sqlalchemy_dsn(self) -> str:
        """Normalize a libpq style DSN to the asyncpg driver SQLAlchemy expects."""

        dsn = self.postgres_dsn
        if dsn.startswith("postgres://"):
            dsn = dsn.replace("postgres://", "postgresql+asyncpg://", 1)
        elif dsn.startswith("postgresql://"):
            dsn = dsn.replace("postgresql://", "postgresql+asyncpg://", 1)
        return dsn.split("?", 1)[0]
