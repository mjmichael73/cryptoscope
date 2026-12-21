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


@dataclass(frozen=True)
class PaperAnalyticsView:
    portfolio_id: str
    analytics: PaperAnalytics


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
    )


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
        """Persist one entry or exit, optionally attributed to an alert trigger."""
        now = datetime.now(UTC)
        if decision.action == "entry":
            position = PaperPositionModel(
                id=str(uuid.uuid4()),
                portfolio_id=portfolio.id,
                tenant_id=portfolio.tenant_id,
                symbol=portfolio.symbol,
                size=decision.size,
                entry_price=decision.price,
                entry_time_ms=open_time_ms,
                status="open",
                peak_price=decision.price,
                created_at=now,
                updated_at=now,
            )
            session.add(position)
            portfolio.cash -= decision.size * decision.price
            session.add(
                PaperFillModel(
                    id=str(uuid.uuid4()),
                    portfolio_id=portfolio.id,
                    position_id=position.id,
                    tenant_id=portfolio.tenant_id,
                    side="buy",
                    price=decision.price,
                    size=decision.size,
                    notional=decision.size * decision.price,
                    reason=decision.reason,
                    fill_time_ms=open_time_ms,
                    source_trigger_id=trigger_id,
                    created_at=now,
                )
            )
        else:
            assert position is not None
            position.status = "closed"
            position.exit_price = decision.price
            position.exit_time_ms = open_time_ms
            position.pnl = position.size * (decision.price - position.entry_price)
            position.updated_at = now
            portfolio.cash += position.size * decision.price
            session.add(
                PaperFillModel(
                    id=str(uuid.uuid4()),
                    portfolio_id=portfolio.id,
                    position_id=position.id,
                    tenant_id=portfolio.tenant_id,
                    side="sell",
                    price=decision.price,
                    size=position.size,
                    notional=position.size * decision.price,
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
            return PaperAnalyticsView(
                portfolio_id=portfolio.id,
                analytics=compute_analytics(
                    initial_equity=portfolio.initial_equity,
                    equity=equity,
                    realized_pnl=sum(position.pnl or 0.0 for position in closed),
                    unrealized_pnl=unrealized,
                    trades=trades,
                ),
            )
