from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class AlertRuleOut(BaseModel):
    id: str
    tenant_id: str
    symbol: str
    symbol_b: str | None = None
    comparator: str
    threshold: float
    status: str
    created_at: datetime
    updated_at: datetime
    interval: str = "1m"
    window_seconds: int | None = None
    cooldown_seconds: int = 300
    expression: dict[str, Any] | None = None
    schema_version: int = 1
    paper_action: str | None = None
    paper_portfolio_id: str | None = None
    snoozed_until: datetime | None = None


class AlertTriggerOut(BaseModel):
    id: str
    tenant_id: str
    rule_id: str
    symbol: str
    symbol_b: str | None = None
    comparator: str
    threshold: float
    current_value: float
    triggered_at: datetime
    acknowledged: bool
    interval: str = "1m"
    window_seconds: int | None = None
    expression: dict[str, Any] | None = None
    matched_symbol: str | None = None


class HealthResponse(BaseModel):
    status: str


class RuleInsightOut(BaseModel):
    """One rule's share of the trigger history."""

    rule_id: str
    symbol: str
    triggers: int
    share_pct: float
    last_trigger_ms: int
    # Median seconds between fires; None with fewer than two fires.
    median_gap_seconds: float | None


class SymbolInsightOut(BaseModel):
    symbol: str
    triggers: int


class AlertInsightsOut(BaseModel):
    """The tenant's triggers rolled up over a day window."""

    days: int
    from_ms: int
    to_ms: int
    total: int
    busiest_rule_id: str | None
    rules: list[RuleInsightOut]
    symbols: list[SymbolInsightOut]
    # 24 counts indexed by UTC hour.
    hours: list[int]

class TriggerSummaryDayOut(BaseModel):
    day: str
    triggers: int

class TriggerSummarySymbolOut(BaseModel):
    symbol: str
    triggers: int

class TriggerSummaryOut(BaseModel):
    """Tenant trigger counts over a bounded day window."""
    days: int
    from_ms: int
    to_ms: int
    total: int
    by_day: list[TriggerSummaryDayOut]
    symbols: list[TriggerSummarySymbolOut]

class TriggerRuleStatOut(BaseModel):
    rule_id: str
    triggers: int
    last_triggered_at: datetime | None
    symbols: list[str]

class TriggerStatsOut(BaseModel):
    days: int
    from_ms: int
    to_ms: int
    total: int
    rules: list[TriggerRuleStatOut]


class PruneTriggersRequest(BaseModel):
    older_than_days: int = Field(ge=1, le=3650)


class PruneTriggersOut(BaseModel):
    deleted: int



class BackfillRequest(BaseModel):
    """An admin's request to rebuild one series' persisted closes."""

    symbol: str = Field(min_length=1, max_length=32)
    interval: str = Field(default="1m", max_length=8)
    days: int = Field(default=7, ge=1, le=481)
    to_ms: int | None = Field(default=None, gt=0)


class BacktestRequest(BaseModel):
    """A tenant's request to replay one of its rules over stored candles."""

    days: int = Field(default=7, ge=1, le=90)
    to_ms: int | None = Field(default=None, gt=0)


class BacktestTriggerOut(BaseModel):
    open_time_ms: int
    close: float
    value: float
    matched_symbol: str | None = None


class ReplayTriggersRequest(BaseModel):
    """A window to evaluate one rule over for replay markers."""

    from_ms: int = Field(gt=0)
    to_ms: int = Field(gt=0)


class ReplayTriggersOut(BaseModel):
    """Synchronous rule evaluation for the replay timeline."""

    rule_id: str
    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    trigger_count: int
    triggers: list[BacktestTriggerOut] = Field(default_factory=list)


class AlertPreviewRequest(BaseModel):
    """An unsaved rule payload to dry-run over recent candles.

    Either the flat fields (``symbol``, ``comparator``, ``threshold``, with
    optional ``window_seconds``/``symbol_b``) or a composite ``expression``,
    exactly like a create command.
    """

    symbol: str | None = Field(default=None, max_length=32)
    comparator: str | None = None
    threshold: float | None = None
    interval: str = "1m"
    window_seconds: int | None = None
    cooldown_seconds: int = Field(default=300, ge=1)
    symbol_b: str | None = None
    expression: dict[str, Any] | None = None
    # Bounded lookback; 500 1m bars is about 8 hours, 2,000 1h bars 83 days.
    # Two bars is the floor: a shorter window can never evaluate a rule.
    bars: int = Field(default=500, ge=2, le=2_000)


class AlertPreviewOut(BaseModel):
    """What an unsaved rule would have done over the previewed window."""

    symbol: str
    comparator: str
    interval: str
    bars: int
    trigger_count: int
    triggers: list[BacktestTriggerOut] = Field(default_factory=list)
    warmup_bars: int
    window_fits_history: bool
    evaluation: str
    note: str


class ForwardReturnOut(BaseModel):
    mean_pct: float | None = None
    win_rate_pct: float | None = None
    samples: int = 0


class BacktestMetricsOut(BaseModel):
    """What the replayed rule would have done over the requested range."""

    bars: int
    trigger_count: int
    triggers: list[BacktestTriggerOut] = Field(default_factory=list)
    triggers_truncated: bool = False
    warmup_bars: int
    window_fits_history: bool
    forward_returns: dict[str, ForwardReturnOut] = Field(default_factory=dict)
    max_adverse_excursion_pct: float | None = None
    longest_quiet_seconds: int | None = None
    evaluation: str
    note: str
    # Present only for cross-venue replays: the quote leg and how many primary
    # bars had an aligned quote close.
    symbol_b: str | None = None
    aligned_bars: int | None = None


class BacktestRunOut(BaseModel):
    id: str
    tenant_id: str
    rule_id: str
    symbol: str
    symbol_b: str | None = None
    interval: str
    comparator: str
    threshold: float
    window_seconds: int | None = None
    cooldown_seconds: int
    expression: dict[str, Any] | None = None
    from_ms: int
    to_ms: int
    status: str
    bars: int
    trigger_count: int
    result: BacktestMetricsOut | None = None
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class OptimizationGridIn(BaseModel):
    """The values swept around the rule's current parameters."""

    thresholds: list[float] = Field(default_factory=list, max_length=20)
    windows: list[int | None] = Field(default_factory=list, max_length=10)


class OptimizationRequest(BaseModel):
    """A tenant's request to sweep one of its rules over stored candles."""

    days: int = Field(default=7, ge=1, le=90)
    to_ms: int | None = Field(default=None, gt=0)
    # Share of the window replayed in-sample; the rest is the honest test.
    train_fraction: float = Field(default=0.7, ge=0.5, le=0.9)
    grid: OptimizationGridIn = Field(default_factory=OptimizationGridIn)


class OptimizationRowOut(BaseModel):
    """One grid combination's outcome on both sides of the split."""

    threshold: float
    window_seconds: int | None = None
    in_sample_triggers: int
    out_sample_triggers: int
    in_sample_score: float | None = None
    out_sample_score: float | None = None
    overfit_delta: float | None = None


class OptimizationResultOut(BaseModel):
    train_fraction: float
    split_ms: int
    combinations: int
    completed: int
    best: OptimizationRowOut | None = None
    rows: list[OptimizationRowOut] = Field(default_factory=list)


class OptimizationRunOut(BaseModel):
    id: str
    tenant_id: str
    rule_id: str
    symbol: str
    symbol_b: str | None = None
    interval: str
    comparator: str
    threshold: float
    window_seconds: int | None = None
    cooldown_seconds: int
    expression: dict[str, Any] | None = None
    grid: dict[str, Any]
    train_fraction: float
    from_ms: int
    to_ms: int
    status: str
    combinations: int
    completed: int
    best: OptimizationRowOut | None = None
    result: OptimizationResultOut | None = None
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class StrategyOptimizationGridIn(BaseModel):
    """Threshold values to sweep for a strategy's entry and exit trees."""

    entry_thresholds: list[float] = Field(default_factory=list, max_length=10)
    exit_thresholds: list[float] = Field(default_factory=list, max_length=10)


class StrategyOptimizationRequest(BaseModel):
    """A tenant's request to sweep one of its saved strategies."""

    days: int = Field(default=7, ge=1, le=90)
    to_ms: int | None = Field(default=None, gt=0)
    # Share of the window simulated in-sample; the rest is the honest test.
    train_fraction: float = Field(default=0.7, ge=0.5, le=0.9)
    grid: StrategyOptimizationGridIn = Field(
        default_factory=StrategyOptimizationGridIn
    )


class StrategyOptimizationRunOut(BaseModel):
    """A queued or finished strategy sweep, with every ranked combination."""

    id: str
    tenant_id: str
    strategy_id: str | None = None
    symbol: str
    interval: str
    grid: dict[str, Any]
    train_fraction: float
    from_ms: int
    to_ms: int
    status: str
    combinations: int
    completed: int
    best: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class BackfillJobOut(BaseModel):
    id: str
    tenant_id: str
    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    status: str
    imported: int
    stored: int
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


# ---------------------------------------------------------------------------
# HP-7: notification routing
# ---------------------------------------------------------------------------


class NotificationChannelIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    kind: str
    config: dict[str, Any] = Field(default_factory=dict)
    secret: str | None = None
    enabled: bool = True


class NotificationChannelUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    config: dict[str, Any] | None = None
    secret: str | None = None
    clear_secret: bool = False
    enabled: bool | None = None


class NotificationChannelOut(BaseModel):
    id: str
    tenant_id: str
    name: str
    kind: str
    config: dict[str, Any]
    enabled: bool
    secret_configured: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None


class NotificationSettingsIn(BaseModel):
    quiet_hours_enabled: bool = False
    quiet_start_minute: int = Field(default=22 * 60, ge=0, le=1439)
    quiet_end_minute: int = Field(default=7 * 60, ge=0, le=1439)
    timezone: str = Field(default="UTC", max_length=64)
    digest_enabled: bool = False
    digest_hour: int = Field(default=8, ge=0, le=23)


class NotificationSettingsOut(NotificationSettingsIn):
    tenant_id: str


class RuleChannelsIn(BaseModel):
    channel_ids: list[str] = Field(default_factory=list, max_length=20)


class RuleChannelsOut(BaseModel):
    rule_id: str
    channel_ids: list[str]


class DeliveryOut(BaseModel):
    id: str
    rule_id: str
    trigger_id: str
    channel_id: str | None = None
    status: str
    attempts: int
    last_error: str | None = None
    created_at: datetime
    sent_at: datetime | None = None


class DeliveryAttemptOut(BaseModel):
    id: str
    outbox_id: str
    attempt: int
    status: str
    error: str | None = None
    attempted_at: datetime


class DigestOut(BaseModel):
    id: str
    channel_id: str
    digest_date: str
    trigger_count: int
    status: str
    error: str | None = None
    created_at: datetime
    sent_at: datetime | None = None


class StrategyBacktestRequest(BaseModel):
    """A saved strategy's trees plus the window to replay them over."""

    symbol: str = Field(min_length=1, max_length=32)
    interval: str = "1m"
    days: int = Field(default=7, ge=1, le=90)
    entry_expression: dict[str, Any]
    exit_expression: dict[str, Any]
    position_size: float = Field(default=1.0, gt=0, le=1)
    to_ms: int | None = None


class StrategyFillOut(BaseModel):
    side: str
    open_time_ms: int
    price: float
    reason: str


class StrategyTradeOut(BaseModel):
    entry_time_ms: int
    entry_price: float
    exit_time_ms: int
    exit_price: float
    pnl_pct: float


class StrategyEquityPointOut(BaseModel):
    open_time_ms: int
    equity: float


class StrategyBacktestOut(BaseModel):
    symbol: str
    interval: str
    bars: int
    final_equity: float
    total_return_pct: float
    win_rate_pct: float | None
    max_drawdown_pct: float
    exposure_pct: float
    fills: list[StrategyFillOut]
    trades: list[StrategyTradeOut]
    equity_curve: list[StrategyEquityPointOut]


class StrategyComparisonRequest(BaseModel):
    """Rank several saved strategies over the same rolling window."""

    strategy_ids: list[str] = Field(min_length=2, max_length=10)
    days: int = Field(default=7, ge=1, le=90)


class StrategyComparisonRowOut(BaseModel):
    strategy_id: str
    name: str
    symbol: str
    interval: str
    total_return_pct: float
    max_drawdown_pct: float
    sharpe: float | None
    trades: int
    win_rate_pct: float | None
    final_equity: float


class StrategyComparisonOut(BaseModel):
    days: int
    from_ms: int
    to_ms: int
    rows: list[StrategyComparisonRowOut]


class PaperPositionOut(BaseModel):
    id: str
    size: float
    entry_price: float
    entry_time_ms: int
    exit_price: float | None = None
    exit_time_ms: int | None = None
    pnl: float | None = None
    status: str


class PaperFillOut(BaseModel):
    side: str
    price: float
    size: float
    notional: float
    reason: str
    fill_time_ms: int
    fee: float = 0.0
    raw_price: float | None = None


class PaperPortfolioOut(BaseModel):
    """A virtual portfolio marked to the newest known close."""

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
    mark_price: float | None
    equity: float
    unrealized_pnl: float
    realized_pnl: float
    open_position: PaperPositionOut | None
    fills: list[PaperFillOut]
    stop_loss_pct: float | None = None
    take_profit_pct: float | None = None
    trailing_stop_pct: float | None = None
    fee_bps: float = 0.0
    slippage_bps: float = 0.0


class PaperEquityPointOut(BaseModel):
    time_ms: int
    equity: float


class PaperFillMarkerOut(BaseModel):
    """One paper fill drawn at its price on the candle that contains it."""

    portfolio_id: str
    side: str
    price: float
    size: float
    notional: float
    fill_time_ms: int


class PaperAnalyticsOut(BaseModel):
    """Trade quality for one paper portfolio.

    ``average_r`` is the mean trade return as a fraction of entry notional;
    ``sharpe`` is per-trade (unannualized); the equity curve is realized PnL
    stepped at each exit and ends at the marked equity.
    """

    portfolio_id: str
    initial_equity: float
    equity: float
    realized_pnl: float
    unrealized_pnl: float
    total_return_pct: float
    closed_trades: int
    wins: int
    losses: int
    win_rate_pct: float | None
    avg_win: float | None
    avg_loss: float | None
    profit_factor: float | None
    expectancy: float | None
    average_r: float | None
    max_drawdown_pct: float
    sharpe: float | None
    equity_curve: list[PaperEquityPointOut]
    # Costs booked on the portfolio's fills, beside the net trade metrics.
    fees_paid: float = 0.0
    slippage_paid: float = 0.0
    # Buy-and-hold of the same symbol over the same window, when candles are
    # available: its return, the strategy's alpha in percentage points, the
    # absolute excess ending value, and a curve aligned to the equity curve.
    benchmark_return_pct: float | None = None
    alpha_pct: float | None = None
    benchmark_excess_return: float | None = None
    benchmark_curve: list[PaperEquityPointOut] = Field(default_factory=list)


class DerivativeSampleOut(BaseModel):
    """One derivatives observation, with the gauge-friendly annualization."""

    symbol: str
    ts_ms: int
    funding_rate: float
    annualized_funding_pct: float
    mark_price: float | None = None
    open_interest: float | None = None
    long_short_ratio: float | None = None
    source: str


class AlertCoverageRowOut(BaseModel):
    symbol: str
    active_rules: int
    snoozed_rules: int
    paused_rules: int
    total_rules: int
    covered: bool
    last_trigger_ms: int | None = None
    next_snooze_ms: int | None = None


class AlertCoverageOut(BaseModel):
    now_ms: int
    rows: list[AlertCoverageRowOut]


class FundingCarryOut(BaseModel):
    symbol: str
    position: str
    hours: int
    periods: float
    notional: float
    samples_used: int
    mean_rate: float
    latest_rate: float
    annualized_funding_pct: float
    projected_carry: float
    break_even_move_pct: float
    consistency_pct: float


class MarketDigestSettingsOut(BaseModel):
    enabled: bool
    hour: int


class MarketDigestSettingsIn(BaseModel):
    enabled: bool
    hour: int = Field(ge=0, le=23)


class MarketDigestOut(BaseModel):
    id: str
    digest_date: str
    status: str
    created_at: datetime


class MarketDigestDetailOut(MarketDigestOut):
    content: str


class AlertTriggerMarkerOut(BaseModel):
    id: str
    rule_id: str
    symbol: str
    comparator: str
    threshold: float
    current_value: float
    price: float
    triggered_at_ms: int
    interval: str


class TriggerMarkerReportOut(BaseModel):
    symbol: str
    count: int
    markers: list[AlertTriggerMarkerOut]


class ExecutionQualityOut(BaseModel):
    portfolio_id: str
    fills: int
    buy_fills: int
    sell_fills: int
    total_notional: float
    total_fees: float
    avg_fee_bps: float
    avg_slippage_bps: float
    worst_slippage_bps: float
    total_cost_drag: float
    cost_drag_bps: float
    grade: str
