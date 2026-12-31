"""Request and response models for the command API."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from cryptoscope_shared.comparators import ALLOWED_INTERVALS
from pydantic import BaseModel, Field, field_validator, model_validator

from app.domain import watchlist_import


class CreateWatchlistRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    symbols: list[str] = Field(default_factory=list)


class RenameWatchlistRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)


class ImportWatchlistRequest(BaseModel):
    content: str = Field(min_length=1, max_length=watchlist_import.MAX_CONTENT_LENGTH)
    name: str | None = Field(default=None, max_length=watchlist_import.MAX_NAME_LENGTH)
    format: Literal["auto", "csv", "json"] = "auto"


class CreateAlertRuleRequest(BaseModel):
    """A flat rule (symbol/comparator/threshold) or a composite expression.

    The expression is validated against the shared contract by the service, so
    the HTTP layer only checks its JSON shape. A request must carry either the
    flat trio or an expression, never both.
    """

    symbol: str | None = Field(default=None, min_length=1, max_length=32)
    symbol_b: str | None = Field(default=None, min_length=1, max_length=32)
    comparator: str | None = Field(
        default=None,
        pattern="^(above|below|crosses_above|crosses_below|pct_change_above|pct_change_below|rsi_above|rsi_below|spread_above|spread_below|spread_zscore_above|spread_percentile_above|spread_percentile_below|delta_divergence|absorption|funding_above|funding_below|liquidation_above|liquidation_below|book_imbalance_above|book_imbalance_below|large_print_above|large_print_below|drawdown_pct_above|drawdown_pct_below)$",
    )
    threshold: float | None = None
    interval: str = "1m"
    window_seconds: int | None = Field(default=None, ge=60, le=86400)
    cooldown_seconds: int = Field(default=300, ge=1)
    expression: dict[str, Any] | None = None
    # Optional paper-trading action when the rule fires.
    paper_action: Literal["buy", "sell"] | None = None
    paper_portfolio_id: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("interval")
    @classmethod
    def interval_must_be_supported(cls, value: str) -> str:
        if value not in ALLOWED_INTERVALS:
            raise ValueError(f"interval must be one of: {', '.join(sorted(ALLOWED_INTERVALS))}")
        return value

    @model_validator(mode="after")
    def flat_or_expression(self) -> CreateAlertRuleRequest:
        flat = (self.symbol, self.comparator, self.threshold)
        if self.expression is not None:
            if any(value is not None for value in flat) or self.symbol_b is not None or self.window_seconds is not None:
                raise ValueError(
                    "a composite rule derives symbol, comparator, threshold, "
                    "window_seconds and symbol_b from its conditions; do not send them"
                )
            return self
        if any(value is None for value in flat):
            raise ValueError("symbol, comparator and threshold are required")
        if self.symbol_b is not None and self.comparator is not None and not self.comparator.startswith("spread_"):
            raise ValueError("symbol_b is only valid for spread comparators")
        return self


class AlertTemplateOut(BaseModel):
    id: str
    name: str
    description: str
    comparator: str
    threshold: float | None
    window_seconds: int | None
    interval: str
    cooldown_seconds: int


class ImportAlertRulesRequest(BaseModel):
    rules: list[CreateAlertRuleRequest] = Field(min_length=1, max_length=25)


class ImportAlertRulesOut(BaseModel):
    created: int
    skipped: int
    ids: list[str]


class CreatedResponse(BaseModel):
    id: str


class UpdateAlertRuleStatusRequest(BaseModel):
    status: Literal["active", "paused"]
    # When pausing, optionally snooze for this many seconds instead of pausing
    # indefinitely. Ignored when status is "active" (resume clears any snooze).
    snooze_seconds: int | None = Field(default=None, ge=60, le=30 * 24 * 3600)


class AlertRuleStatusOut(BaseModel):
    id: str
    status: str
    snoozed_until: datetime | None = None

class BulkAlertRuleStatusRequest(BaseModel):
    rule_ids: list[str] = Field(min_length=1, max_length=100)
    status: Literal["active", "paused"]

class BulkAlertRuleStatusOut(BaseModel):
    updated: list[str]
    skipped: list[str]

class BulkSnoozeAlertRulesRequest(BaseModel):
    rule_ids: list[str] = Field(min_length=1, max_length=100)
    snooze_seconds: int = Field(ge=60, le=30 * 24 * 3600)

class BulkSnoozeAlertRulesOut(BaseModel):
    updated: list[str]
    skipped: list[str]

class BulkDeleteAlertRulesRequest(BaseModel):
    rule_ids: list[str] = Field(min_length=1, max_length=100)

class BulkDeleteAlertRulesOut(BaseModel):
    deleted: list[str]
    skipped: list[str]


class WatchlistOut(BaseModel):
    id: str
    tenant_id: str
    name: str
    symbols: list[str]
    created_at: datetime


class UpdateWatchlistRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    symbols: list[str] = Field(default_factory=list)

class MergeWatchlistSymbolsRequest(BaseModel):
    symbols: list[str] = Field(min_length=1, max_length=100)

class RemoveWatchlistSymbolsRequest(BaseModel):
    symbols: list[str] = Field(min_length=1, max_length=100)

class BulkDeleteWatchlistsRequest(BaseModel):
    watchlist_ids: list[str] = Field(min_length=1, max_length=100)

class BulkDeleteWatchlistsOut(BaseModel):
    deleted: list[str]
    skipped: list[str]


class CreateStrategyRequest(BaseModel):
    """A saved entry/exit pair; both trees follow the alert expression contract."""

    name: str = Field(min_length=1, max_length=128)
    symbol: str = Field(min_length=1, max_length=32)
    interval: str = "1m"
    entry_expression: dict[str, Any]
    exit_expression: dict[str, Any]
    position_size: float = Field(default=1.0, gt=0, le=1)

    @field_validator("interval")
    @classmethod
    def interval_must_be_supported(cls, value: str) -> str:
        if value not in ALLOWED_INTERVALS:
            raise ValueError(
                f"interval must be one of: {', '.join(sorted(ALLOWED_INTERVALS))}"
            )
        return value


class StrategyOut(BaseModel):
    id: str
    name: str
    symbol: str
    interval: str
    entry_expression: dict[str, Any]
    exit_expression: dict[str, Any]
    position_size: float
    enabled: bool
    created_at: datetime


class CreatePaperPortfolioRequest(BaseModel):
    """Start paper trading for a saved strategy."""

    strategy_id: str = Field(min_length=1, max_length=64)
    initial_equity: float = Field(default=10_000.0, gt=0, le=1_000_000_000)
    # Optional protective exits, percent of the entry price (2.0 is 2%).
    stop_loss_pct: float | None = Field(default=None, gt=0, le=100)
    take_profit_pct: float | None = Field(default=None, gt=0, le=100)
    trailing_stop_pct: float | None = Field(default=None, gt=0, le=100)
    # Trading costs in basis points: fee on each fill's notional and an
    # adverse price move. 1,000 bps (10%) is the sanity ceiling.
    fee_bps: float = Field(default=0.0, ge=0, le=1_000)
    slippage_bps: float = Field(default=0.0, ge=0, le=1_000)


class UpdatePaperPortfolioRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class PaperPortfolioOut(BaseModel):
    id: str
    tenant_id: str
    strategy_id: str
    name: str | None = None
    symbol: str
    interval: str
    initial_equity: float
    cash: float
    position_size: float
    status: str
    last_open_time_ms: int
    stop_loss_pct: float | None = None
    take_profit_pct: float | None = None
    trailing_stop_pct: float | None = None
    fee_bps: float = 0.0
    slippage_bps: float = 0.0
    created_at: datetime
    updated_at: datetime


class CreateScreenerScreenRequest(BaseModel):
    """Save the screener filters under a name the tenant recognizes."""

    name: str = Field(min_length=1, max_length=64)
    filters: dict[str, Any] = Field(default_factory=dict)


class RenameScreenerScreenRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)


class ScreenerScreenOut(BaseModel):
    id: str
    tenant_id: str
    name: str
    filters: dict[str, Any]
    created_at: datetime


class CreateReplaySessionRequest(BaseModel):
    """Open a manual practice account for a replay window."""

    symbol: str = Field(min_length=1, max_length=32)
    interval: str = "1m"
    initial_equity: float = Field(default=10_000.0, gt=0, le=1_000_000_000)
    # Trading costs in basis points, applied to every replay order.
    fee_bps: float = Field(default=0.0, ge=0, le=1_000)
    slippage_bps: float = Field(default=0.0, ge=0, le=1_000)

    @field_validator("interval")
    @classmethod
    def interval_must_be_supported(cls, value: str) -> str:
        if value not in ALLOWED_INTERVALS:
            raise ValueError(
                f"interval must be one of: {', '.join(sorted(ALLOWED_INTERVALS))}"
            )
        return value


class ReplayOrderRequest(BaseModel):
    """A manual fill at the price the replay clock has reached."""

    side: Literal["buy", "sell"]
    price: float = Field(gt=0)
    time_ms: int = Field(ge=0)
    # Required to buy; a sell without it closes the whole position.
    size: float | None = Field(default=None, gt=0, le=1_000_000_000)


class CloseReplaySessionRequest(BaseModel):
    """Exit any open position at this mark and stop the session."""

    price: float = Field(gt=0)
    time_ms: int = Field(ge=0)


class ReplaySessionOut(BaseModel):
    id: str
    tenant_id: str
    symbol: str
    interval: str
    initial_equity: float
    cash: float
    realized_pnl: float
    status: str
    last_price: float
    last_time_ms: int
    fee_bps: float = 0.0
    slippage_bps: float = 0.0
    created_at: datetime
    updated_at: datetime


class ReplayPositionOut(BaseModel):
    id: str
    session_id: str
    symbol: str
    size: float
    entry_price: float
    entry_time_ms: int
    exit_price: float | None
    exit_time_ms: int | None
    pnl: float | None
    status: str


class ReplayFillOut(BaseModel):
    side: str
    price: float
    raw_price: float | None = None
    size: float
    notional: float
    fee: float = 0.0
    reason: str
    fill_time_ms: int


class ReplaySessionDetailOut(ReplaySessionOut):
    equity: float
    unrealized_pnl: float
    open_position: ReplayPositionOut | None
    fills: list[ReplayFillOut]


class ChartWorkspaceRequest(BaseModel):
    """A saved Market Data view. ``indicators`` are visible series keys."""

    name: str = Field(min_length=1, max_length=64)
    symbol: str = Field(min_length=1, max_length=32)
    interval: str = Field(default="1m", max_length=8)
    indicators: list[str] = Field(default_factory=list, max_length=20)


class ChartWorkspaceOut(BaseModel):
    id: str
    tenant_id: str
    name: str
    symbol: str
    interval: str
    indicators: list[str]
    created_at: datetime
    updated_at: datetime


class RenameChartWorkspaceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)


class DashboardLayoutRequest(BaseModel):
    """A saved Dashboard view. ``widgets`` are visible section keys."""

    name: str = Field(min_length=1, max_length=64)
    symbol: str = Field(min_length=1, max_length=32)
    interval: str = Field(default="1h", max_length=8)
    widgets: list[str] = Field(default_factory=list, max_length=10)


class RenameDashboardLayoutRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)


class DashboardLayoutOut(BaseModel):
    id: str
    tenant_id: str
    name: str
    symbol: str
    interval: str
    widgets: list[str]
    created_at: datetime
    updated_at: datetime


class ChartNoteRequest(BaseModel):
    """A note anchored to one candle of a chart series."""

    symbol: str = Field(min_length=1, max_length=32)
    interval: str = Field(default="1m", max_length=8)
    open_time_ms: int = Field(ge=0)
    price: float = Field(ge=0)
    note: str = Field(min_length=1, max_length=1000)
    tag: str = Field(default="", max_length=32)


class ChartNoteUpdateRequest(BaseModel):
    """Editable parts of a note; its anchor stays fixed."""

    note: str = Field(min_length=1, max_length=1000)
    tag: str = Field(default="", max_length=32)


class ChartNoteOut(BaseModel):
    id: str
    tenant_id: str
    symbol: str
    interval: str
    open_time_ms: int
    price: float
    note: str
    tag: str
    created_at: datetime
    updated_at: datetime


class JournalCountOut(BaseModel):
    """One ranked frequency in the journal insights."""

    key: str
    count: int


class JournalInsightsOut(BaseModel):
    """Aggregate view of a tenant's trade journal."""

    total: int
    tagged: int
    untagged: int
    tags: list[JournalCountOut]
    symbols: list[JournalCountOut]
    hours: list[int]
    weekdays: list[int]
    avg_note_length: float
    shortest_note_length: int
    longest_note_length: int
    first_anchor_ms: int | None
    last_anchor_ms: int | None


class CreateCopilotConversationRequest(BaseModel):
    title: str = Field(default="", max_length=128)


class CopilotConversationOut(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class CopilotMessageOut(BaseModel):
    id: str
    role: str
    content: str
    tool: dict[str, Any] | None = None
    created_at: datetime


class CopilotMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=2000)


class CopilotDraftOut(BaseModel):
    """A proposed write shown to the user for confirmation."""

    id: str
    conversation_id: str
    kind: str
    payload: dict[str, Any]
    status: str
    summary: str
    created_at: datetime
    updated_at: datetime


class CopilotDraftResolutionOut(BaseModel):
    draft_id: str
    kind: str
    status: str
    resource_id: str | None = None


class CopilotReplyOut(BaseModel):
    message: CopilotMessageOut
    tool: dict[str, Any] | None = None
    draft: CopilotDraftOut | None = None


class CopilotUsageDayOut(BaseModel):
    day: date
    tokens: int
    cost_usd: float


class CopilotUsageOut(BaseModel):
    days: int
    start_day: date
    end_day: date
    daily: list[CopilotUsageDayOut]
    total_tokens: int
    total_cost_usd: float
    active_days: int
    today_tokens: int
    today_cost_usd: float
    token_limit: int
    cost_limit_usd: float
    tokens_remaining: int | None
    cost_remaining_usd: float | None


class CreatePortfolioRequest(BaseModel):
    """Open a manually tracked book of holdings."""

    name: str = Field(min_length=1, max_length=128)


class RenamePortfolioRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)


class PortfolioOut(BaseModel):
    id: str
    tenant_id: str
    name: str
    created_at: datetime
    updated_at: datetime


class PortfolioPositionOut(BaseModel):
    id: str
    portfolio_id: str
    tenant_id: str
    symbol: str
    side: str
    quantity: float
    average_cost: float
    realized_pnl: float
    opened_at: datetime
    closed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class PortfolioPositionImportItem(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    side: Literal["long", "short"] = "long"
    quantity: float = Field(gt=0)
    average_cost: float = Field(ge=0)


class ImportPortfolioPositionsRequest(BaseModel):
    positions: list[PortfolioPositionImportItem] = Field(min_length=1, max_length=200)


class ImportPortfolioPositionsOut(BaseModel):
    created: int
    updated: int
    positions: list[PortfolioPositionOut]


class PortfolioDetailOut(PortfolioOut):
    """A portfolio together with every position it holds."""

    positions: list[PortfolioPositionOut]


class CreatePortfolioSnapshotRequest(BaseModel):
    total_market_value: float
    total_cost_basis: float
    total_unrealized_pnl: float
    as_of_ms: int = Field(ge=0)


class PortfolioSnapshotOut(BaseModel):
    id: str
    portfolio_id: str
    total_market_value: float
    total_cost_basis: float
    total_unrealized_pnl: float
    as_of_ms: int
    created_at: datetime


class AddPortfolioPositionRequest(BaseModel):
    """Enter a holding; the same side and symbol is averaged in."""

    symbol: str = Field(min_length=1, max_length=32)
    side: str = Field(default="long", pattern="^(long|short)$")
    quantity: float = Field(gt=0)
    price: float = Field(gt=0)


class UpdatePortfolioPositionRequest(BaseModel):
    """Absolute values used to reconcile a position with the broker."""

    quantity: float = Field(ge=0)
    average_cost: float = Field(ge=0)


class ClosePortfolioPositionRequest(BaseModel):
    quantity: float = Field(gt=0)
    price: float = Field(gt=0)


class CreateShareLinkRequest(BaseModel):
    """Capture a rendered view behind a read-only link."""

    target_type: str = Field(min_length=1, max_length=16)
    target_id: str | None = Field(default=None, max_length=64)
    title: str = Field(min_length=1, max_length=128)
    snapshot: dict[str, Any] = Field(default_factory=dict)
    expires_in_days: int | None = Field(default=None, ge=1, le=365)


class ShareLinkOut(BaseModel):
    id: str
    target_type: str
    target_id: str | None
    title: str
    # The signed capability token and the frontend path it renders at.
    token: str
    path: str
    created_at: datetime
    expires_at: datetime | None
    revoked_at: datetime | None


class PublicShareOut(BaseModel):
    """What an anonymous visitor sees: the snapshot and nothing else."""

    id: str
    target_type: str
    target_id: str | None
    title: str
    snapshot: dict[str, Any]
    created_at: datetime
    expires_at: datetime | None
