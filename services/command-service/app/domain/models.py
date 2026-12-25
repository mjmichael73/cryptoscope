"""SQLAlchemy models for the write side.

Every tenant-owned table carries a tenant_id so a single shared database can
host many tenants with row level scoping. Indexes are chosen for the access
patterns the API actually uses.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator


def _now() -> datetime:
    return datetime.now(UTC)


def _uuid() -> str:
    return str(uuid.uuid4())


class UUIDType(TypeDecorator):
    """UUID on Postgres, a plain string elsewhere.

    This keeps the production schema on native uuid columns while letting the
    unit tests run against SQLite without special casing the models.
    """

    impl = String(36)
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(UUID(as_uuid=False))
        return dialect.type_descriptor(String(36))


class StringArray(TypeDecorator):
    """String array on Postgres, a JSON encoded string elsewhere."""

    impl = Text
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(ARRAY(String))
        return dialect.type_descriptor(Text())

    def process_bind_param(self, value, dialect):
        if dialect.name == "postgresql" or value is None:
            return value
        import json

        return json.dumps(value)

    def process_result_value(self, value, dialect):
        if dialect.name == "postgresql" or value is None:
            return value
        import json

        return json.loads(value)


class JsonDocument(TypeDecorator):
    """JSONB on Postgres, JSON text elsewhere (so SQLite tests still build)."""

    impl = Text
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(JSONB())
        return dialect.type_descriptor(Text())

    def process_bind_param(self, value: Any, dialect):
        if value is None:
            return None
        if dialect.name == "postgresql":
            return value
        return json.dumps(value)

    def process_result_value(self, value: Any, dialect):
        if value is None:
            return None
        if dialect.name == "postgresql":
            return value
        return json.loads(value)


class Base(DeclarativeBase):
    pass


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Watchlist(Base):
    __tablename__ = "watchlists"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("tenants.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    symbols: Mapped[list[str]] = mapped_column(StringArray(), default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_watchlist_tenant_name"),
        Index("ix_watchlist_tenant", "tenant_id"),
    )


class AlertRule(Base):
    __tablename__ = "alert_rules"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("tenants.id"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    symbol_b: Mapped[str | None] = mapped_column(String(32), nullable=True)
    comparator: Mapped[str] = mapped_column(String(32), nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False, default="1m")
    window_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cooldown_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    # When set, the rule is snoozed until this time; alert-service skips it
    # while the snooze is in the future and resumes automatically after.
    snoozed_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Composite rules store the AND/OR/NOT tree; flat rules leave this NULL and
    # keep the single-node contract byte-compatible with older readers.
    expression: Mapped[dict[str, Any] | None] = mapped_column(
        JsonDocument(), nullable=True
    )
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Optional paper-trading action executed when the rule fires: buy or sell
    # on the tenant-owned paper portfolio it points at. Both NULL means none.
    paper_action: Mapped[str | None] = mapped_column(String(8), nullable=True)
    paper_portfolio_id: Mapped[str | None] = mapped_column(
        UUIDType(),
        ForeignKey("paper_portfolios.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    __table_args__ = (
        Index("ix_alert_rule_tenant_symbol", "tenant_id", "symbol"),
    )


class ChartAnalysis(Base):
    """Tenant-owned LLM analysis tied to one chart series and interval."""

    __tablename__ = "chart_analyses"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(UUIDType(), nullable=False)
    chart_id: Mapped[str] = mapped_column(String(32), nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False)
    response: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (
        Index("ix_chart_analyses_scope_created", "tenant_id", "chart_id", "symbol", "interval", "created_at"),
    )


class Strategy(Base):
    """Tenant-owned entry/exit rule pair for the strategy lab.

    The two expressions reuse the alert-rule expression contract, so the same
    canonical tree backs evaluation and the backtest endpoint. ``position_size``
    is the fraction of equity committed per trade.
    """

    __tablename__ = "strategies"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("tenants.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False, default="1m")
    entry_expression: Mapped[dict[str, Any]] = mapped_column(
        JsonDocument(), nullable=False
    )
    exit_expression: Mapped[dict[str, Any]] = mapped_column(
        JsonDocument(), nullable=False
    )
    position_size: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_strategy_tenant_name"),
        Index("ix_strategy_tenant", "tenant_id"),
    )


class ChartWorkspace(Base):
    """A saved Market Data view: symbol, interval, and selected indicators.

    Workspaces are pure client configuration, so they carry no domain events
    and nothing downstream consumes them. The tenant/name pair is unique so a
    user can tell two saved views apart by name.
    """

    __tablename__ = "chart_workspaces"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("tenants.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False, default="1m")
    indicators: Mapped[list[str]] = mapped_column(StringArray(), default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_chart_workspace_tenant_name"),
        Index("ix_chart_workspace_tenant", "tenant_id"),
    )


class DashboardLayout(Base):
    """A saved Dashboard view: symbol, interval, and visible widgets."""

    __tablename__ = "dashboard_layouts"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("tenants.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False, default="1h")
    widgets: Mapped[list[str]] = mapped_column(StringArray(), default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_dashboard_layout_tenant_name"),
        Index("ix_dashboard_layout_tenant", "tenant_id"),
    )


class ChartNote(Base):
    """A trade-journal note anchored to a candle time and price.

    Notes are tenant-owned client records: nothing downstream consumes them,
    so they carry no domain events. The series index matches the read path,
    which always filters by tenant, symbol, and interval before ordering by
    the anchor time.
    """

    __tablename__ = "chart_notes"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("tenants.id"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False, default="1m")
    # The candle the note is anchored to, and the price drawn with it.
    open_time_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    note: Mapped[str] = mapped_column(String(1000), nullable=False)
    # Free-form label such as "setup", "mistake", or "alert"; "" when untagged.
    tag: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    __table_args__ = (
        Index("ix_chart_notes_tenant_series", "tenant_id", "symbol", "interval"),
    )


class CopilotConversation(Base):
    """Tenant-owned chat thread for the market copilot."""

    __tablename__ = "copilot_conversations"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("tenants.id"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    __table_args__ = (
        Index("ix_copilot_conversations_tenant", "tenant_id", "updated_at"),
    )


class CopilotMessage(Base):
    """One turn of a copilot conversation.

    ``tool`` records the executed tool call (name, path, parameters) so an
    answer can be audited against the data it cited; it is null for user turns
    and for answers that used no tool.
    """

    __tablename__ = "copilot_messages"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    conversation_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("copilot_conversations.id"), nullable=False
    )
    tenant_id: Mapped[str] = mapped_column(UUIDType(), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    tool: Mapped[dict[str, Any] | None] = mapped_column(JsonDocument(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (
        Index("ix_copilot_messages_conversation", "conversation_id", "created_at"),
    )


class ProcessedCommand(Base):
    """Idempotency ledger.

    A command carries a client supplied key. We record the key together with the
    resource it produced, so a retry with the same key returns the original
    result instead of creating a duplicate.
    """

    __tablename__ = "processed_commands"

    tenant_id: Mapped[str] = mapped_column(UUIDType(), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    resource_id: Mapped[str] = mapped_column(UUIDType(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class PaperPortfolio(Base):
    """A virtual portfolio following one saved strategy on live candles.

    Created here; alert-service applies candle events to it and persists
    positions and fills. ``cash`` is uncommitted equity, so total equity is
    ``cash`` plus the open position marked at the latest close. ``status`` is
    ``active`` until the owner stops it.
    """

    __tablename__ = "paper_portfolios"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("tenants.id"), nullable=False
    )
    strategy_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("strategies.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False, default="1m")
    initial_equity: Mapped[float] = mapped_column(Float, nullable=False)
    cash: Mapped[float] = mapped_column(Float, nullable=False)
    position_size: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    last_open_time_ms: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0
    )
    # Optional protective exits applied to every entry, as percentages of the
    # entry price (2.0 is 2%). NULL disables that bracket.
    stop_loss_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    trailing_stop_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Trading costs in basis points applied to every fill by alert-service:
    # a fee on the traded notional and an adverse move on the fill price.
    fee_bps: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    slippage_bps: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    __table_args__ = (
        Index("ix_paper_portfolios_tenant", "tenant_id"),
        Index("ix_paper_portfolios_symbol", "symbol", "interval"),
    )


class ReplaySession(Base):
    """A discretionary practice-trading account driven by the replay clock.

    Unlike a paper portfolio, which follows a saved strategy on live candles,
    a replay session is manual: the trader places each order at the price the
    historical replay has reached so far. ``cash`` is uncommitted equity, so
    total equity is ``cash`` plus the open position marked at ``last_price``.
    ``status`` is ``active`` until the owner closes it.
    """

    __tablename__ = "replay_sessions"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("tenants.id"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False, default="1m")
    initial_equity: Mapped[float] = mapped_column(Float, nullable=False)
    cash: Mapped[float] = mapped_column(Float, nullable=False)
    realized_pnl: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    # Newest replay price already seen, so the UI can mark the position and the
    # service can reject an order that travels backwards in replay time.
    last_price: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    last_time_ms: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    # Trading costs in basis points, applied to every order like a paper
    # portfolio's: a fee on the traded notional and an adverse fill price.
    fee_bps: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    slippage_bps: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    __table_args__ = (Index("ix_replay_sessions_tenant", "tenant_id"),)


class ReplayPosition(Base):
    """One open or closed long position inside a replay session.

    A session holds at most one open position. Buys while it is open average
    into it; a sell closes it whole, so ``pnl`` is always the position's final
    result.
    """

    __tablename__ = "replay_positions"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("replay_sessions.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[str] = mapped_column(UUIDType(), nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    size: Mapped[float] = mapped_column(Float, nullable=False)
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    entry_time_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    exit_time_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    pnl: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    __table_args__ = (
        Index("ix_replay_positions_session", "session_id", "status"),
    )


class ReplayFill(Base):
    """One simulated fill recorded by a replay session order."""

    __tablename__ = "replay_fills"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("replay_sessions.id", ondelete="CASCADE"), nullable=False
    )
    position_id: Mapped[str] = mapped_column(UUIDType(), nullable=False)
    tenant_id: Mapped[str] = mapped_column(UUIDType(), nullable=False)
    side: Mapped[str] = mapped_column(String(4), nullable=False)
    # The executed price (already moved by slippage) and the market price the
    # order was placed at, so the cost of a fill stays visible.
    price: Mapped[float] = mapped_column(Float, nullable=False)
    raw_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    size: Mapped[float] = mapped_column(Float, nullable=False)
    notional: Mapped[float] = mapped_column(Float, nullable=False)
    fee: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    reason: Mapped[str] = mapped_column(String(16), nullable=False)
    # The replay clock of the candle the order was placed against.
    fill_time_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (
        Index("ix_replay_fills_session", "session_id", "fill_time_ms"),
    )


class CopilotDraft(Base):
    """A proposed write action that waits for explicit user confirmation.

    The copilot only records the intent; a separate confirm route executes it
    through the ordinary command use case, so a model output can never write on
    its own.
    """

    __tablename__ = "copilot_drafts"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("tenants.id"), nullable=False
    )
    conversation_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("copilot_conversations.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JsonDocument(), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    __table_args__ = (
        Index("ix_copilot_drafts_conversation", "conversation_id", "created_at"),
    )


class LlmUsage(Base):
    """Per-tenant daily LLM token and cost totals, the copilot's budget ledger."""

    __tablename__ = "llm_usage"

    tenant_id: Mapped[str] = mapped_column(UUIDType(), primary_key=True)
    day: Mapped[Any] = mapped_column(Date, primary_key=True)
    tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class Portfolio(Base):
    """A tenant-owned book of manually tracked holdings.

    Unlike a paper portfolio (which follows a strategy), a portfolio here
    records what the user actually holds: positions are entered by hand and
    valued against market candles by query-service.
    """

    __tablename__ = "portfolios"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("tenants.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_portfolio_tenant_name"),
        Index("ix_portfolio_tenant", "tenant_id"),
    )


class PortfolioPosition(Base):
    """One side of one symbol inside a portfolio.

    A position aggregates every entry of the same symbol and side into a
    weighted average cost. Partial closes reduce ``quantity`` and accumulate
    ``realized_pnl``; a position is closed when its quantity reaches zero.
    """

    __tablename__ = "portfolio_positions"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    portfolio_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[str] = mapped_column(UUIDType(), nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False, default="long")
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    average_cost: Mapped[float] = mapped_column(Float, nullable=False)
    realized_pnl: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    __table_args__ = (
        UniqueConstraint(
            "portfolio_id", "symbol", "side", name="uq_portfolio_position_symbol_side"
        ),
        Index("ix_portfolio_position_tenant", "tenant_id"),
    )


class PortfolioSnapshot(Base):
    """A point-in-time valuation snapshot for a portfolio."""

    __tablename__ = "portfolio_snapshots"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(UUIDType(), nullable=False)
    portfolio_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False
    )
    total_market_value: Mapped[float] = mapped_column(Float, nullable=False)
    total_cost_basis: Mapped[float] = mapped_column(Float, nullable=False)
    total_unrealized_pnl: Mapped[float] = mapped_column(Float, nullable=False)
    as_of_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (
        Index("ix_portfolio_snapshot_portfolio_time", "portfolio_id", "as_of_ms"),
    )


class ShareLink(Base):
    """A revocable, optionally expiring read-only link to a snapshot.

    The snapshot is captured when the link is created (a watchlist, chart, or
    strategy result rendered as a small JSON document), so the public read can
    never reach other tenant data. ``revoked_at`` and ``expires_at`` gate the
    public route; the token that names this row is an HMAC of its id.
    """

    __tablename__ = "share_links"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("tenants.id"), nullable=False
    )
    target_type: Mapped[str] = mapped_column(String(16), nullable=False)
    target_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JsonDocument(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        Index("ix_share_links_tenant", "tenant_id", "created_at"),
    )


class ScreenerScreen(Base):
    """A named, tenant-owned set of screener filters.

    The filters are stored as a JSON document so the screener's query surface
    can grow without a migration; the API validates only the shape it accepts.
    """

    __tablename__ = "screener_screens"

    id: Mapped[str] = mapped_column(UUIDType(), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(
        UUIDType(), ForeignKey("tenants.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    filters: Mapped[dict[str, Any]] = mapped_column(JsonDocument(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    __table_args__ = (Index("ix_screener_screens_tenant", "tenant_id", "created_at"),)
