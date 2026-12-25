"""Paper-trading loop and readout.

The loop applies live candle events to tenant-owned virtual portfolios: it
evaluates the saved strategy's entry/exit trees against the same rolling close
history alert rules use, then persists positions and fills so an open trade
survives a restart. Reads mark the portfolio to the newest known close.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.evaluation import evaluate_expression
from app.domain.paper import PaperDecision, bracket_exit, decide
from app.domain.paper_analytics import ClosedTrade, PaperAnalytics, compute_analytics
from app.infra.db import (
    PaperFillModel,
    PaperPortfolioModel,
    PaperPositionModel,
    StrategyModel,
)
from app.infra.history import PriceHistory

SessionFactory = async_sessionmaker[AsyncSession]


@dataclass(frozen=True)
class PaperPositionView:
    id: str
    size: float
    entry_price: float
    entry_time_ms: int
    exit_price: float | None
    exit_time_ms: int | None
    pnl: float | None
    status: str


@dataclass(frozen=True)
class PaperFillView:
    side: str
    price: float
    size: float
    notional: float
    reason: str
    fill_time_ms: int
    fee: float = 0.0
    raw_price: float | None = None


@dataclass(frozen=True)
class PaperPortfolioView:
    id: str
    tenant_id: str
    strategy_id: str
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
    open_position: PaperPositionView | None
    fills: list[PaperFillView]
    stop_loss_pct: float | None = None
    take_profit_pct: float | None = None
    trailing_stop_pct: float | None = None
    fee_bps: float = 0.0
    slippage_bps: float = 0.0
    name: str | None = None


@dataclass(frozen=True)
class PaperAnalyticsView:
    portfolio_id: str
    analytics: PaperAnalytics
    # The series and start of the window, so the route can price a benchmark.
    symbol: str = ""
    interval: str = "1m"
    created_at_ms: int = 0


def _position_view(position: PaperPositionModel) -> PaperPositionView:
    return PaperPositionView(
        id=position.id,
        size=position.size,
        entry_price=position.entry_price,
        entry_time_ms=position.entry_time_ms,
        exit_price=position.exit_price,
        exit_time_ms=position.exit_time_ms,
        pnl=position.pnl,
        status=position.status,
    )


def _fill_view(fill: PaperFillModel) -> PaperFillView:
    return PaperFillView(
        side=fill.side,
        price=fill.price,
        size=fill.size,
        notional=fill.notional,
        reason=fill.reason,
        fill_time_ms=fill.fill_time_ms,
        fee=fill.fee or 0.0,
        raw_price=fill.raw_price,
    )


def _portfolio_view(
    portfolio: PaperPortfolioModel,
    open_position: PaperPositionModel | None,
    realized_pnl: float,
    mark_price: float | None,
    fills: list[PaperFillModel] | None = None,
) -> PaperPortfolioView:
    unrealized = 0.0
    equity = portfolio.cash
    if open_position is not None and mark_price is not None:
        unrealized = open_position.size * (mark_price - open_position.entry_price)
        equity = portfolio.cash + open_position.size * mark_price
    return PaperPortfolioView(
        id=portfolio.id,
        tenant_id=portfolio.tenant_id,
        strategy_id=portfolio.strategy_id,
        symbol=portfolio.symbol,
        interval=portfolio.interval,
        initial_equity=portfolio.initial_equity,
        cash=portfolio.cash,
        position_size=portfolio.position_size,
        status=portfolio.status,
        mark_price=mark_price,
        equity=equity,
        unrealized_pnl=unrealized,
        realized_pnl=realized_pnl,
        open_position=_position_view(open_position) if open_position else None,
        fills=[_fill_view(fill) for fill in (fills or [])],
        stop_loss_pct=portfolio.stop_loss_pct,
        take_profit_pct=portfolio.take_profit_pct,
        trailing_stop_pct=portfolio.trailing_stop_pct,
        fee_bps=portfolio.fee_bps or 0.0,
        slippage_bps=portfolio.slippage_bps or 0.0,
        name=portfolio.name,
    )


@dataclass(frozen=True)
class PaperFillPoint:
    """One paper fill across a tenant's portfolios, for the chart overlay."""

    portfolio_id: str
    side: str
    price: float
    size: float
    notional: float
    fill_time_ms: int


async def list_symbol_fills(
    session_factory: SessionFactory,
    tenant_id: str,
    symbol: str,
    limit: int,
) -> list[PaperFillPoint]:
    """Recent fills across the tenant's portfolios for one symbol.

    Oldest first so a chart can draw them in time order; when the range holds
    more than ``limit`` fills the newest ones are kept. The tenant filter is on
    the fills themselves, so another tenant's portfolio can never leak in even
    if it trades the same symbol.
    """
    statement = (
        select(
            PaperFillModel.portfolio_id,
            PaperFillModel.side,
            PaperFillModel.price,
            PaperFillModel.size,
            PaperFillModel.notional,
            PaperFillModel.fill_time_ms,
        )
        .join(
            PaperPortfolioModel,
            PaperPortfolioModel.id == PaperFillModel.portfolio_id,
        )
        .where(
            PaperFillModel.tenant_id == tenant_id,
            PaperPortfolioModel.symbol == symbol,
        )
        .order_by(PaperFillModel.fill_time_ms.desc())
        .limit(limit)
    )
    async with session_factory() as session:
        result = await session.execute(statement)
        return [
            PaperFillPoint(
                portfolio_id=str(row.portfolio_id),
                side=str(row.side),
                price=float(row.price),
                size=float(row.size),
                notional=float(row.notional),
                fill_time_ms=int(row.fill_time_ms),
            )
            for row in reversed(result.all())
        ]


class PaperTrader:
    """Applies candle events to active paper portfolios."""

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        history: PriceHistory,
        logger: Any,
    ) -> None:
        self._session_factory = session_factory
        self._history = history
        self._logger = logger

    async def on_candle(
        self,
        tenant_id: str,
        symbol: str,
        interval: str,
        open_time_ms: int,
        close: float,
        high: float | None = None,
        low: float | None = None,
    ) -> None:
        closes = self._history.closes(tenant_id, symbol, interval)
        if len(closes) < 2 or close <= 0:
            return

        async with self._session_factory() as session:
            result = await session.execute(
                select(PaperPortfolioModel, StrategyModel)
                .join(StrategyModel, StrategyModel.id == PaperPortfolioModel.strategy_id)
                .where(
                    PaperPortfolioModel.tenant_id == tenant_id,
                    PaperPortfolioModel.symbol == symbol,
                    PaperPortfolioModel.interval == interval,
                    PaperPortfolioModel.status == "active",
                )
            )
            rows = result.all()
            for portfolio, strategy in rows:
                if open_time_ms <= portfolio.last_open_time_ms:
                    # Redelivered candle: it was already applied.
                    continue
                await self._step(
                    session,
                    portfolio,
                    strategy,
                    symbol,
                    open_time_ms,
                    close,
                    closes,
                    high=high if high is not None and high > 0 else close,
                    low=low if low is not None and low > 0 else close,
                )
            await session.commit()

    async def _step(
        self,
        session: AsyncSession,
        portfolio: PaperPortfolioModel,
        strategy: StrategyModel,
        symbol: str,
        open_time_ms: int,
        close: float,
        closes: list[tuple[int, float]],
        *,
        high: float,
        low: float,
    ) -> None:
        series = {symbol: closes}
        position_result = await session.execute(
            select(PaperPositionModel)
            .where(
                PaperPositionModel.portfolio_id == portfolio.id,
                PaperPositionModel.status == "open",
            )
            .order_by(PaperPositionModel.created_at.desc())
            .limit(1)
        )
        position = position_result.scalar_one_or_none()

        # Protective brackets run before the strategy: a stop that the candle
        # touched closes the position even if the exit tree did not fire.
        if position is not None:
            bracket = bracket_exit(
                entry_price=position.entry_price,
                peak_price=position.peak_price,
                low=low,
                high=high,
                stop_loss_pct=portfolio.stop_loss_pct,
                take_profit_pct=portfolio.take_profit_pct,
                trailing_stop_pct=portfolio.trailing_stop_pct,
            )
            if bracket is not None:
                self._apply_decision(
                    session,
                    portfolio,
                    position,
                    PaperDecision(
                        action="exit",
                        price=bracket.price,
                        size=position.size,
                        reason=bracket.reason,
                    ),
                    open_time_ms,
                )
                portfolio.last_open_time_ms = open_time_ms
                portfolio.updated_at = datetime.now(UTC)
                return
            if portfolio.trailing_stop_pct:
                # The peak persists on the position so the trailing level
                # survives a restart and a redelivered candle (max is stable).
                position.peak_price = max(
                    position.peak_price or position.entry_price, high
                )

        entry_triggered = evaluate_expression(
            strategy.entry_expression, series
        ).triggered
        exit_triggered = evaluate_expression(strategy.exit_expression, series).triggered
        decision = decide(
            has_position=position is not None,
            entry_triggered=entry_triggered,
            exit_triggered=exit_triggered,
            cash=portfolio.cash,
            position_size=portfolio.position_size,
            close=close,
            position_units=position.size if position else 0.0,
            fee_bps=portfolio.fee_bps or 0.0,
            slippage_bps=portfolio.slippage_bps or 0.0,
        )
        if decision.action is None:
            return

        self._apply_decision(session, portfolio, position, decision, open_time_ms)
        portfolio.last_open_time_ms = open_time_ms
        portfolio.updated_at = datetime.now(UTC)

    def _apply_decision(
        self,
        session: AsyncSession,
        portfolio: PaperPortfolioModel,
        position: PaperPositionModel | None,
        decision: Any,
        open_time_ms: int,
        *,
        trigger_id: str | None = None,
    ) -> None:
        """Persist one entry or exit, optionally attributed to an alert trigger.

        Costs are booked here, on every fill: slippage moves the fill price
        against the trader (up on a buy, down on a sell) and the fee is charged
        on the executed notional. The fill keeps the raw price beside the
        executed one, and position prices are cost bases (entry includes the
        fee, exit is net of it) so the recorded PnL is net of costs.
        """
        fee_rate = (portfolio.fee_bps or 0.0) / 10_000.0
        slip = (portfolio.slippage_bps or 0.0) / 10_000.0
        now = datetime.now(UTC)
        raw_price = decision.price
        if decision.action == "entry":
            price = raw_price * (1 + slip)
            notional = decision.size * price
            fee = notional * fee_rate
            basis = (notional + fee) / decision.size if decision.size > 0 else price
            position = PaperPositionModel(
                id=str(uuid.uuid4()),
                portfolio_id=portfolio.id,
                tenant_id=portfolio.tenant_id,
                symbol=portfolio.symbol,
                size=decision.size,
                entry_price=basis,
                entry_time_ms=open_time_ms,
                status="open",
                peak_price=basis,
                created_at=now,
                updated_at=now,
            )
            session.add(position)
            portfolio.cash -= notional + fee
            session.add(
                PaperFillModel(
                    id=str(uuid.uuid4()),
                    portfolio_id=portfolio.id,
                    position_id=position.id,
                    tenant_id=portfolio.tenant_id,
                    side="buy",
                    price=price,
                    raw_price=raw_price,
                    size=decision.size,
                    notional=notional,
                    fee=fee,
                    reason=decision.reason,
                    fill_time_ms=open_time_ms,
                    source_trigger_id=trigger_id,
                    created_at=now,
                )
            )
        else:
            assert position is not None
            price = raw_price * (1 - slip)
            notional = position.size * price
            fee = notional * fee_rate
            net = notional - fee
            position.status = "closed"
            position.exit_price = net / position.size if position.size > 0 else price
            position.exit_time_ms = open_time_ms
            position.pnl = (position.exit_price - position.entry_price) * position.size
            position.updated_at = now
            portfolio.cash += net
            session.add(
                PaperFillModel(
                    id=str(uuid.uuid4()),
                    portfolio_id=portfolio.id,
                    position_id=position.id,
                    tenant_id=portfolio.tenant_id,
                    side="sell",
                    price=price,
                    raw_price=raw_price,
                    size=position.size,
                    notional=notional,
                    fee=fee,
                    reason=decision.reason,
                    fill_time_ms=open_time_ms,
                    source_trigger_id=trigger_id,
                    created_at=now,
                )
            )
        self._logger.info(
            "paper trade applied",
            portfolio_id=portfolio.id,
            action=decision.action,
            symbol=portfolio.symbol,
            price=decision.price,
            size=decision.size,
        )

    async def apply_rule_action(
        self,
        *,
        tenant_id: str,
        portfolio_id: str,
        side: str,
        open_time_ms: int,
        close: float,
        trigger_id: str,
    ) -> None:
        """Apply one alert-rule action (``buy``/``sell``) to a paper portfolio.

        The fill records the trigger id under a unique index, so a redelivered
        event cannot trade the same trigger twice. A buy only opens while flat
        and a sell only closes an open position, mirroring the strategy loop.
        """
        if close <= 0:
            return
        async with self._session_factory() as session:
            duplicate = await session.execute(
                select(PaperFillModel.id).where(
                    PaperFillModel.source_trigger_id == trigger_id
                )
            )
            if duplicate.scalar_one_or_none() is not None:
                return

            result = await session.execute(
                select(PaperPortfolioModel).where(
                    PaperPortfolioModel.id == portfolio_id,
                    PaperPortfolioModel.tenant_id == tenant_id,
                    PaperPortfolioModel.status == "active",
                )
            )
            portfolio = result.scalar_one_or_none()
            if portfolio is None:
                self._logger.warning(
                    "paper action target not found",
                    portfolio_id=portfolio_id,
                    tenant_id=tenant_id,
                )
                return

            position_result = await session.execute(
                select(PaperPositionModel)
                .where(
                    PaperPositionModel.portfolio_id == portfolio.id,
                    PaperPositionModel.status == "open",
                )
                .order_by(PaperPositionModel.created_at.desc())
                .limit(1)
            )
            position = position_result.scalar_one_or_none()
            decision = decide(
                has_position=position is not None,
                entry_triggered=side == "buy",
                exit_triggered=side == "sell",
                cash=portfolio.cash,
                position_size=portfolio.position_size,
                close=close,
                position_units=position.size if position else 0.0,
                fee_bps=portfolio.fee_bps or 0.0,
                slippage_bps=portfolio.slippage_bps or 0.0,
            )
            if decision.action is None:
                return

            self._apply_decision(
                session, portfolio, position, decision, open_time_ms, trigger_id=trigger_id
            )
            portfolio.updated_at = datetime.now(UTC)
            try:
                await session.commit()
            except IntegrityError:
                # A concurrent delivery inserted the same trigger's fill first.
                await session.rollback()
                self._logger.info(
                    "paper action already applied", trigger_id=trigger_id
                )

    def _mark_price(self, tenant_id: str, symbol: str, interval: str) -> float | None:
        closes = self._history.closes(tenant_id, symbol, interval)
        return closes[-1][1] if closes else None

    async def _portfolio_view(
        self, session: AsyncSession, portfolio: PaperPortfolioModel, *, detail: bool
    ) -> PaperPortfolioView:
        position_result = await session.execute(
            select(PaperPositionModel)
            .where(
                PaperPositionModel.portfolio_id == portfolio.id,
                PaperPositionModel.status == "open",
            )
            .order_by(PaperPositionModel.created_at.desc())
            .limit(1)
        )
        open_position = position_result.scalar_one_or_none()

        closed_result = await session.execute(
            select(PaperPositionModel.pnl).where(
                PaperPositionModel.portfolio_id == portfolio.id,
                PaperPositionModel.status == "closed",
            )
        )
        realized = sum(pnl or 0.0 for pnl in closed_result.scalars().all())

        fills: list[PaperFillModel] = []
        if detail:
            fill_result = await session.execute(
                select(PaperFillModel)
                .where(PaperFillModel.portfolio_id == portfolio.id)
                .order_by(PaperFillModel.fill_time_ms.desc())
                .limit(100)
            )
            fills = list(fill_result.scalars().all())

        return _portfolio_view(
            portfolio,
            open_position,
            realized,
            self._mark_price(portfolio.tenant_id, portfolio.symbol, portfolio.interval),
            fills,
        )

    async def list_portfolios(self, tenant_id: str) -> list[PaperPortfolioView]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(PaperPortfolioModel)
                .where(PaperPortfolioModel.tenant_id == tenant_id)
                .order_by(PaperPortfolioModel.created_at.desc())
            )
            portfolios = list(result.scalars().all())
            return [
                await self._portfolio_view(session, portfolio, detail=False)
                for portfolio in portfolios
            ]

    async def get_portfolio(
        self, tenant_id: str, portfolio_id: str
    ) -> PaperPortfolioView | None:
        async with self._session_factory() as session:
            result = await session.execute(
                select(PaperPortfolioModel).where(
                    PaperPortfolioModel.id == portfolio_id,
                    PaperPortfolioModel.tenant_id == tenant_id,
                )
            )
            portfolio = result.scalar_one_or_none()
            if portfolio is None:
                return None
            return await self._portfolio_view(session, portfolio, detail=True)

    async def analytics(
        self, tenant_id: str, portfolio_id: str
    ) -> PaperAnalyticsView | None:
        """Equity, drawdown, win rate, and trade quality for one portfolio.

        Tenant-scoped like every paper read: another tenant's id answers None,
        which the route maps to 404.
        """
        async with self._session_factory() as session:
            result = await session.execute(
                select(PaperPortfolioModel).where(
                    PaperPortfolioModel.id == portfolio_id,
                    PaperPortfolioModel.tenant_id == tenant_id,
                )
            )
            portfolio = result.scalar_one_or_none()
            if portfolio is None:
                return None

            position_result = await session.execute(
                select(PaperPositionModel)
                .where(
                    PaperPositionModel.portfolio_id == portfolio.id,
                    PaperPositionModel.status == "open",
                )
                .order_by(PaperPositionModel.created_at.desc())
                .limit(1)
            )
            open_position = position_result.scalar_one_or_none()
            mark_price = self._mark_price(
                tenant_id, portfolio.symbol, portfolio.interval
            )
            unrealized = 0.0
            equity = portfolio.cash
            if open_position is not None and mark_price is not None:
                unrealized = open_position.size * (mark_price - open_position.entry_price)
                equity = portfolio.cash + open_position.size * mark_price

            closed_result = await session.execute(
                select(PaperPositionModel)
                .where(
                    PaperPositionModel.portfolio_id == portfolio.id,
                    PaperPositionModel.status == "closed",
                )
                .order_by(PaperPositionModel.exit_time_ms)
            )
            closed = list(closed_result.scalars().all())
            trades = [
                ClosedTrade(
                    pnl=position.pnl or 0.0,
                    entry_notional=position.entry_price * position.size,
                    exit_time_ms=position.exit_time_ms or 0,
                )
                for position in closed
                if position.pnl is not None
            ]
            fill_result = await session.execute(
                select(PaperFillModel).where(
                    PaperFillModel.portfolio_id == portfolio.id
                )
            )
            fills = list(fill_result.scalars().all())
            fees_paid = sum(fill.fee or 0.0 for fill in fills)
            slippage_paid = sum(
                abs(fill.price - fill.raw_price) * fill.size
                for fill in fills
                if fill.raw_price is not None
            )
            return PaperAnalyticsView(
                portfolio_id=portfolio.id,
                symbol=portfolio.symbol,
                interval=portfolio.interval,
                created_at_ms=(
                    int(portfolio.created_at.timestamp() * 1000)
                    if getattr(portfolio, "created_at", None) is not None
                    else 0
                ),
                analytics=compute_analytics(
                    initial_equity=portfolio.initial_equity,
                    equity=equity,
                    realized_pnl=sum(position.pnl or 0.0 for position in closed),
                    unrealized_pnl=unrealized,
                    trades=trades,
                    fees_paid=fees_paid,
                    slippage_paid=slippage_paid,
                ),
            )
