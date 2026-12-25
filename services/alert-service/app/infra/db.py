from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class AlertRuleModel(Base):
    __tablename__ = "alert_rules"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    symbol_b: Mapped[str | None] = mapped_column(String(20), nullable=True)
    comparator: Mapped[str] = mapped_column(String(32), nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False, default="1m")
    window_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cooldown_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    snoozed_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expression: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Optional paper action executed when the rule fires; both NULL means none.
    paper_action: Mapped[str | None] = mapped_column(String(8), nullable=True)
    paper_portfolio_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AlertTriggerModel(Base):
    __tablename__ = "alert_triggers"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False, index=True)
    rule_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("alert_rules.id"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    symbol_b: Mapped[str | None] = mapped_column(String(20), nullable=True)
    comparator: Mapped[str] = mapped_column(String(32), nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    current_value: Mapped[float] = mapped_column(Float, nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False, default="1m")
    window_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Composite triggers snapshot the rule's tree and name the condition that
    # decided the result; flat triggers leave both NULL.
    expression: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    matched_symbol: Mapped[str | None] = mapped_column(String(20), nullable=True)
    triggered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)


class PriceHistoryModel(Base):
    """Persisted rolling closes the alert engine needs after a restart.

    The alert service only reads and writes this table; its schema is created
    by the command service's migration chain, following ``alert_triggers``.
    """

    __tablename__ = "price_history"

    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    interval: Mapped[str] = mapped_column(String(8), primary_key=True)
    open_time_ms: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    close: Mapped[float] = mapped_column(Float, nullable=False)


class LiquidationHistoryModel(Base):
    """Persisted forced orders the liquidation comparators replay.

    The alert service only reads and writes this table; its schema is created
    by the command service's migration chain, like ``price_history``. The key
    is the forced order's identity, so a redelivered Kafka record converges
    instead of counting twice.
    """

    __tablename__ = "liquidation_history"

    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    ts_ms: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    side: Mapped[str] = mapped_column(String(8), primary_key=True)
    price: Mapped[float] = mapped_column(Float, primary_key=True)
    size: Mapped[float] = mapped_column(Float, primary_key=True)


class ImbalanceHistoryModel(Base):
    """Persisted depth imbalance the book-imbalance comparators replay.

    The alert service only reads and writes this table; its schema is created
    by the command service's migration chain, like ``price_history``. One row
    per stored depth snapshot, keyed by symbol and time so a redelivery
    converges.
    """

    __tablename__ = "imbalance_history"

    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    ts_ms: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    imbalance: Mapped[float] = mapped_column(Float, nullable=False)


class LargePrintHistoryModel(Base):
    """Persisted large prints the large-print comparators replay.

    The alert service only reads and writes this table; its schema is created
    by the command service's migration chain, like ``liquidation_history``.
    The key is the print's identity, so a redelivered Kafka record converges
    instead of counting twice.
    """

    __tablename__ = "large_print_history"

    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    ts_ms: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    buy: Mapped[bool] = mapped_column(Boolean, primary_key=True)
    price: Mapped[float] = mapped_column(Float, primary_key=True)
    size: Mapped[float] = mapped_column(Float, primary_key=True)


class BackfillJobModel(Base):
    """A queued admin price-history backfill and its progress."""

    __tablename__ = "backfill_jobs"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False)
    from_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    to_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    imported: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stored: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BacktestRunModel(Base):
    """A replay of one alert rule over a fixed candle range.

    The rule's parameters are snapshotted at queue time so a later edit or
    deletion cannot change what a stored result means.
    """

    __tablename__ = "backtest_runs"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False, index=True)
    rule_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    # Quote leg of a cross-venue spread rule; NULL for single-series rules.
    symbol_b: Mapped[str | None] = mapped_column(String(32), nullable=True)
    interval: Mapped[str] = mapped_column(String(8), nullable=False)
    comparator: Mapped[str] = mapped_column(String(32), nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    window_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cooldown_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    expression: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    from_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    to_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    bars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    trigger_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OptimizationRunModel(Base):
    """A walk-forward sweep of one alert rule over a parameter grid.

    The rule's parameters are snapshotted at queue time; the grid and the
    train/test split are stored with the run so a stored ranking can be
    reproduced. ``best`` mirrors the top row for cheap listing while
    ``result`` keeps every combination's in-sample and out-of-sample metrics.
    """

    __tablename__ = "optimization_runs"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False, index=True)
    rule_id: Mapped[str | None] = mapped_column(UUID(as_uuid=False), nullable=True, index=True)
    # "rule" for an alert-rule sweep, "strategy" for a saved-strategy sweep.
    # A strategy run keeps its saved trees in strategy_snapshot instead of the
    # flat rule columns, and shares the worker queue.
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="rule")
    strategy_id: Mapped[str | None] = mapped_column(UUID(as_uuid=False), nullable=True, index=True)
    strategy_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    symbol_b: Mapped[str | None] = mapped_column(String(32), nullable=True)
    interval: Mapped[str] = mapped_column(String(8), nullable=False)
    comparator: Mapped[str] = mapped_column(String(32), nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    window_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cooldown_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    expression: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    grid: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    train_fraction: Mapped[float] = mapped_column(Float, nullable=False, default=0.7)
    from_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    to_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    combinations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    best: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class NotificationChannelModel(Base):
    """A tenant-owned delivery destination.

    ``config`` holds only non-secret fields (recipient, chat id). Provider
    credentials live in ``secret`` encrypted by ``SecretBox`` and are never
    returned by the API or written to logs.
    """

    __tablename__ = "notification_channels"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AlertRuleChannelModel(Base):
    """Routes one rule to one channel. Tenant_id is carried for scoping."""

    __tablename__ = "alert_rule_channels"

    rule_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("alert_rules.id", ondelete="CASCADE"),
        primary_key=True,
    )
    channel_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("notification_channels.id", ondelete="CASCADE"),
        primary_key=True,
    )
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False, index=True)


class NotificationSettingsModel(Base):
    """Per-tenant quiet hours and digest schedule."""

    __tablename__ = "notification_settings"

    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    quiet_hours_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    quiet_start_minute: Mapped[int] = mapped_column(Integer, nullable=False, default=1320)
    quiet_end_minute: Mapped[int] = mapped_column(Integer, nullable=False, default=420)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    digest_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    digest_hour: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class NotificationOutboxModel(Base):
    """One pending delivery, written in the trigger transaction.

    A NULL ``channel_id`` means the process-wide environment channels, the
    legacy behavior used when a rule has no explicit routing.
    """

    __tablename__ = "notification_outbox"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False, index=True)
    rule_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False, index=True)
    trigger_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False, index=True)
    channel_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False), ForeignKey("notification_channels.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DeliveryAttemptModel(Base):
    """Every send attempt, including failures, so a broken channel is visible."""

    __tablename__ = "delivery_attempts"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    outbox_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("notification_outbox.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False, index=True)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class NotificationDigestModel(Base):
    """An overnight summary delivered for one tenant, channel and date."""

    __tablename__ = "notification_digests"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False, index=True)
    channel_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("notification_channels.id"), nullable=False
    )
    digest_date: Mapped[str] = mapped_column(String(10), nullable=False)
    trigger_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    trigger_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="sent")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


def build_engine(dsn: str):
    return create_async_engine(dsn, echo=False, pool_size=5, max_overflow=10)


def build_session_factory(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class StrategyModel(Base):
    """Read model of the tenant-owned strategies table.

    Migrations belong to command-service; alert-service reads the row to
    evaluate a paper portfolio's entry/exit trees on live candles.
    """

    __tablename__ = "strategies"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False, default="1m")
    entry_expression: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    exit_expression: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    position_size: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class PaperPortfolioModel(Base):
    __tablename__ = "paper_portfolios"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    strategy_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False, default="1m")
    initial_equity: Mapped[float] = mapped_column(Float, nullable=False)
    cash: Mapped[float] = mapped_column(Float, nullable=False)
    position_size: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    last_open_time_ms: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    # Protective exits as percentages of the entry price; NULL disables one.
    stop_loss_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    trailing_stop_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Trading costs in basis points applied to every fill: a fee on the
    # traded notional and an adverse move on the fill price.
    fee_bps: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    slippage_bps: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PaperPositionModel(Base):
    __tablename__ = "paper_positions"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    portfolio_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    size: Mapped[float] = mapped_column(Float, nullable=False)
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    entry_time_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    exit_time_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    pnl: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="open")
    # Highest price seen since entry, for the trailing stop.
    peak_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PaperFillModel(Base):
    __tablename__ = "paper_fills"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    portfolio_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    position_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    side: Mapped[str] = mapped_column(String(4), nullable=False)
    # Executed price (after slippage); raw_price keeps the market price the
    # order was decided at, and fee is what the fill paid on its notional.
    price: Mapped[float] = mapped_column(Float, nullable=False)
    raw_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    size: Mapped[float] = mapped_column(Float, nullable=False)
    notional: Mapped[float] = mapped_column(Float, nullable=False)
    fee: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    reason: Mapped[str] = mapped_column(String(16), nullable=False)
    fill_time_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # Set only for fills driven by an alert-rule action; the unique index on it
    # makes one trigger trade at most once.
    source_trigger_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DerivativeSampleModel(Base):
    """One derivatives observation for a perpetual market.

    Exchange-level market data shared by every tenant (funding is the same for
    everyone), so the row carries no tenant_id; the API still requires an
    authenticated tenant before reading it. The poller is the only writer, and
    the (symbol, timestamp) key makes a redelivered sample converge.
    """

    __tablename__ = "derivative_samples"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    ts_millis: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    funding_rate: Mapped[float] = mapped_column(Float, nullable=False)
    mark_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    open_interest: Mapped[float | None] = mapped_column(Float, nullable=True)
    long_short_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="binance")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class MarketDigestSettingsModel(Base):
    """Per-tenant schedule for the daily market digest.

    A row exists only after the tenant configures it; ``enabled`` is the
    opt-out switch, so turning the digest off keeps the hour for later.
    """

    __tablename__ = "market_digest_settings"

    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    hour: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class MarketDigestReportModel(Base):
    """One generated digest, kept for download after delivery."""

    __tablename__ = "market_digest_reports"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False, index=True)
    digest_date: Mapped[str] = mapped_column(String(10), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "digest_date", name="uq_market_digest_tenant_date"),
    )


class WatchlistReadModel(Base):
    """Read-only view of the command service's watchlists table."""

    __tablename__ = "watchlists"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    symbols: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False, default=list)


class PortfolioPositionReadModel(Base):
    """Read-only view of manually tracked positions for the digest."""

    __tablename__ = "portfolio_positions"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False, default="long")
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    average_cost: Mapped[float] = mapped_column(Float, nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
