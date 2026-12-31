"""Command inputs for the write side.

Keeping these as small dataclasses decouples the application service from the
transport, so the same handler serves both REST and gRPC.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CreateWatchlist:
    tenant_id: str
    idempotency_key: str
    name: str
    symbols: list[str]


@dataclass(frozen=True)
class CreateAlertRule:
    tenant_id: str
    idempotency_key: str
    symbol: str | None = None
    comparator: str | None = None
    threshold: float | None = None
    interval: str = "1m"
    window_seconds: int | None = None
    cooldown_seconds: int = 300
    symbol_b: str | None = None
    # Composite rule tree; when set, the flat fields are derived from its first
    # condition and the caller must not supply them.
    expression: dict[str, object] | None = None
    # Optional paper action: "buy" or "sell" on paper_portfolio_id at trigger.
    paper_action: str | None = None
    paper_portfolio_id: str | None = None

@dataclass(frozen=True)
class UpdateAlertRuleStatus:
    tenant_id: str
    rule_id: str
    status: str  # "active" or "paused"
    snooze_seconds: int | None = None

@dataclass(frozen=True)
class BulkUpdateAlertRuleStatus:
    tenant_id: str
    rule_ids: list[str]
    status: str  # "active" or "paused"


@dataclass(frozen=True)
class BulkSnoozeAlertRules:
    tenant_id: str
    rule_ids: list[str]
    snooze_seconds: int

@dataclass(frozen=True)
class BulkDeleteAlertRules:
    tenant_id: str
    rule_ids: list[str]


@dataclass(frozen=True)
class UpdateWatchlist:
    tenant_id: str
    watchlist_id: str
    name: str
    symbols: list[str]


@dataclass(frozen=True)
class RenameWatchlist:
    tenant_id: str
    watchlist_id: str
    name: str

@dataclass(frozen=True)
class MergeWatchlistSymbols:
    tenant_id: str
    watchlist_id: str
    symbols: list[str]

@dataclass(frozen=True)
class RemoveWatchlistSymbols:
    tenant_id: str
    watchlist_id: str
    symbols: list[str]

@dataclass(frozen=True)
class BulkDeleteWatchlists:
    tenant_id: str
    watchlist_ids: list[str]


@dataclass(frozen=True)
class CreateChartWorkspace:
    """A saved Market Data view; ``indicators`` are the visible series keys."""

    tenant_id: str
    idempotency_key: str
    name: str
    symbol: str
    interval: str
    indicators: list[str]


@dataclass(frozen=True)
class UpdateChartWorkspace:
    tenant_id: str
    workspace_id: str
    name: str
    symbol: str
    interval: str
    indicators: list[str]


@dataclass(frozen=True)
class CreateDashboardLayout:
    """A saved dashboard view: symbol, interval, and visible widgets."""

    tenant_id: str
    idempotency_key: str
    name: str
    symbol: str
    interval: str
    widgets: list[str]


@dataclass(frozen=True)
class UpdateDashboardLayout:
    tenant_id: str
    layout_id: str
    name: str
    symbol: str
    interval: str
    widgets: list[str]


@dataclass(frozen=True)
class RenameChartWorkspace:
    tenant_id: str
    workspace_id: str
    name: str


@dataclass(frozen=True)
class RenameDashboardLayout:
    tenant_id: str
    layout_id: str
    name: str


@dataclass(frozen=True)
class CreateChartNote:
    """A trade-journal note anchored to one candle."""

    tenant_id: str
    idempotency_key: str
    symbol: str
    interval: str
    open_time_ms: int
    price: float
    note: str
    tag: str = ""


@dataclass(frozen=True)
class UpdateChartNote:
    """Editable parts of a note; its anchor stays fixed."""

    tenant_id: str
    note_id: str
    note: str
    tag: str = ""


@dataclass(frozen=True)
class CreateStrategy:
    """A saved entry/exit pair for the strategy lab.

    Both trees follow the alert-rule expression contract. ``symbol`` is the
    series the backtest reads; every condition must reference it.
    """

    tenant_id: str
    idempotency_key: str
    name: str
    symbol: str
    interval: str
    entry_expression: dict[str, object]
    exit_expression: dict[str, object]
    position_size: float = 1.0


@dataclass(frozen=True)
class CreatePaperPortfolio:
    """Start virtual paper trading for one saved strategy.

    The portfolio copies the strategy's symbol, interval, and position size at
    creation time; later strategy edits do not rewrite a running portfolio.
    """

    tenant_id: str
    idempotency_key: str
    strategy_id: str
    initial_equity: float = 10_000.0
    # Protective exits in percent of the entry price; None disables one.
    stop_loss_pct: float | None = None
    take_profit_pct: float | None = None
    trailing_stop_pct: float | None = None
    # Trading costs in basis points: a fee on every fill's notional and an
    # adverse price move on every fill. Zero means cost-free paper results.
    fee_bps: float = 0.0
    slippage_bps: float = 0.0


@dataclass(frozen=True)
class CreateReplaySession:
    """Open a manual practice-trading account for a replay window."""

    tenant_id: str
    idempotency_key: str
    symbol: str
    interval: str = "1m"
    initial_equity: float = 10_000.0
    fee_bps: float = 0.0
    slippage_bps: float = 0.0


@dataclass(frozen=True)
class PlaceReplayOrder:
    """Buy or sell at the replay clock's current price.

    ``size`` is required to buy and defaults to the whole open position when
    selling, so a sell always closes the position.
    """

    tenant_id: str
    session_id: str
    side: str
    price: float
    time_ms: int
    size: float | None = None


@dataclass(frozen=True)
class CloseReplaySession:
    """Close any open position at the given price and stop the session."""

    tenant_id: str
    session_id: str
    price: float
    time_ms: int


@dataclass(frozen=True)
class CreatePortfolio:
    """Open a manually tracked book of holdings."""

    tenant_id: str
    idempotency_key: str
    name: str


@dataclass(frozen=True)
class UpdatePortfolio:
    tenant_id: str
    portfolio_id: str
    name: str


@dataclass(frozen=True)
class AddPortfolioPosition:
    """Enter or add to a holding.

    An open position on the same symbol and side is averaged into; otherwise a
    new position opens. ``price`` is the fill price of this entry.
    """

    tenant_id: str
    portfolio_id: str
    symbol: str
    quantity: float
    price: float
    side: str = "long"


@dataclass(frozen=True)
class UpdatePortfolioPosition:
    """Reconcile a position with the broker record.

    Both fields are absolute values, not deltas; realized PnL is untouched.
    """

    tenant_id: str
    portfolio_id: str
    position_id: str
    quantity: float
    average_cost: float


@dataclass(frozen=True)
class ClosePortfolioPosition:
    """Close part or all of a position at ``price``, realizing PnL."""

    tenant_id: str
    portfolio_id: str
    position_id: str
    quantity: float
    price: float


@dataclass(frozen=True)
class CreateShareLink:
    """Capture a read-only snapshot behind a signed, revocable link.

    ``snapshot`` is the already-rendered view (a watchlist, chart, or strategy
    result) so the public read never reaches live tenant data. ``expires_in_days``
    of ``None`` means the link stays valid until it is revoked.
    """

    tenant_id: str
    idempotency_key: str
    target_type: str
    title: str
    snapshot: dict[str, object]
    target_id: str | None = None
    expires_in_days: int | None = None


@dataclass
class CreateScreenerScreen:
    """Save one named screener filter set for a tenant."""

    tenant_id: str
    idempotency_key: str
    name: str
    filters: dict[str, Any]


@dataclass(frozen=True)
class RenameScreenerScreen:
    tenant_id: str
    screen_id: str
    name: str
