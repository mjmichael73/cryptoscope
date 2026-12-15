"""Command inputs for the write side.

Keeping these as small dataclasses decouples the application service from the
transport, so the same handler serves both REST and gRPC.
"""

from __future__ import annotations

from dataclasses import dataclass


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


@dataclass(frozen=True)
class UpdateWatchlist:
    tenant_id: str
    watchlist_id: str
    name: str
    symbols: list[str]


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
