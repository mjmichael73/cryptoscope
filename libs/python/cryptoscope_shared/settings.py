"""Environment backed settings shared by the Python services.

We read configuration once at startup with pydantic-settings and pass the
resulting object explicitly. Reading os.environ from deep in the code hides
dependencies and makes tests harder.
"""

from __future__ import annotations

import os
import ssl
from pathlib import Path
from typing import Any

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class BaseServiceSettings(BaseSettings):
    """Settings common to every Python service."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True)

    def __init__(self, **values: Any) -> None:
        production = os.getenv("CRYPTOSCOPE_ENV", "").strip().lower() == "production"
        self._apply_secret_files(values, production)
        super().__init__(**values)
        self._validate_transport(production)

    def _apply_secret_files(self, values: dict[str, Any], production: bool) -> None:
        # Allow Vault Agent and orchestrator secret volumes to supply a value
        # via <ENV_NAME>_FILE. Explicit constructor values retain precedence.
        for name, field in type(self).model_fields.items():
            alias = field.validation_alias or field.alias or name
            if not isinstance(alias, str):
                continue
            path = os.getenv(f"{alias}_FILE")
            if production and alias in {
                "POSTGRES_DSN",
                "CLICKHOUSE_USER",
                "CLICKHOUSE_PASSWORD",
                "MONGO_URI",
                "INTERNAL_AUTH_TOKEN",
            } and not path:
                raise ValueError(f"{alias}_FILE is required in production")
            if name in values or alias in values:
                continue
            if path:
                try:
                    secret = Path(path).read_text(encoding="utf-8").rstrip("\r\n")
                except OSError as exc:
                    raise ValueError(f"could not read secret file for {alias}") from exc
                if not secret:
                    raise ValueError(f"secret file for {alias} is empty")
                values[alias] = secret

    def _validate_transport(self, production: bool) -> None:
        protocol = self.kafka_security_protocol.strip().upper()
        mechanism = self.kafka_sasl_mechanism.strip().upper()
        if production:
            if protocol != "SASL_SSL":
                raise ValueError("KAFKA_SECURITY_PROTOCOL must be SASL_SSL in production")
            for alias in ("KAFKA_SASL_USERNAME", "KAFKA_SASL_PASSWORD"):
                if not os.getenv(f"{alias}_FILE", "").strip():
                    raise ValueError(f"{alias}_FILE is required in production")
        if protocol == "SASL_SSL":
            if not self.kafka_sasl_username.strip() or not self.kafka_sasl_password.get_secret_value():
                raise ValueError("Kafka SASL username and password are required for SASL_SSL")
            if mechanism not in {"SCRAM-SHA-256", "SCRAM-SHA-512"}:
                raise ValueError("KAFKA_SASL_MECHANISM must be SCRAM-SHA-256 or SCRAM-SHA-512")
        if production and len(self.internal_auth_token.strip()) < 16:
            raise ValueError(
                "INTERNAL_AUTH_TOKEN must be at least 16 characters in production"
            )

    environment: str = Field(default="local", alias="CRYPTOSCOPE_ENV")
    log_level: str = Field(default="info", alias="LOG_LEVEL")

    # Shared token the gateway presents on every internal request. Empty in
    # local development (the check is disabled); required in production.
    internal_auth_token: str = Field(default="", alias="INTERNAL_AUTH_TOKEN")

    otel_endpoint: str = Field(
        default="http://otel-collector:4317", alias="OTEL_EXPORTER_OTLP_ENDPOINT"
    )
    otel_namespace: str = Field(default="cryptoscope", alias="OTEL_SERVICE_NAMESPACE")

    kafka_brokers: str = Field(default="kafka:9092", alias="KAFKA_BROKERS")
    kafka_consumer_group: str = Field(
        default="cryptoscope", alias="KAFKA_CONSUMER_GROUP"
    )
    kafka_security_protocol: str = Field(default="PLAINTEXT", alias="KAFKA_SECURITY_PROTOCOL")
    kafka_sasl_mechanism: str = Field(default="SCRAM-SHA-512", alias="KAFKA_SASL_MECHANISM")
    kafka_sasl_username: str = Field(default="", alias="KAFKA_SASL_USERNAME")
    kafka_sasl_password: SecretStr = Field(default=SecretStr(""), alias="KAFKA_SASL_PASSWORD")
    kafka_tls_ca_file: str = Field(default="", alias="KAFKA_TLS_CA_FILE")

    @property
    def kafka_broker_list(self) -> list[str]:
        return [b.strip() for b in self.kafka_brokers.split(",") if b.strip()]

    @property
    def kafka_client_options(self) -> dict[str, Any]:
        """Return verified TLS/SASL options for aiokafka constructors."""
        protocol = self.kafka_security_protocol.strip().upper()
        mechanism = self.kafka_sasl_mechanism.strip().upper()
        if protocol == "PLAINTEXT":
            return {"security_protocol": "PLAINTEXT"}
        if protocol != "SASL_SSL":
            raise ValueError("KAFKA_SECURITY_PROTOCOL must be PLAINTEXT or SASL_SSL")
        context = ssl.create_default_context()
        if self.kafka_tls_ca_file:
            context.load_verify_locations(cafile=self.kafka_tls_ca_file)
        return {
            "security_protocol": "SASL_SSL",
            "sasl_mechanism": mechanism,
            "sasl_plain_username": self.kafka_sasl_username,
            "sasl_plain_password": self.kafka_sasl_password.get_secret_value(),
            "ssl_context": context,
        }
