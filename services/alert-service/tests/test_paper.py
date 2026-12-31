"""Paper-trading decisions, the candle loop, and the marked readout."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, Self

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.routes import router
from app.domain.paper import bracket_exit, decide
from app.domain.paper_analytics import ClosedTrade, compute_analytics
from app.infra.db import (
    PaperFillModel,
    PaperPortfolioModel,
    PaperPositionModel,
)
from app.infra.history import PriceHistory
from app.infra.paper_store import (
    PaperAnalyticsView,
    PaperTrader,
    list_symbol_fills,
)

TENANT = "11111111-1111-1111-1111-111111111111"
T0 = 1_700_000_040_000
MINUTE = 60_000


class TestDecide:
    def test_entry_sizes_from_cash_and_position_fraction(self) -> None:
        decision = decide(
            has_position=False,
            entry_triggered=True,
            exit_triggered=False,
            cash=1_000.0,
            position_size=0.5,
            close=100.0,
        )
        assert decision.action == "entry"
        assert decision.size == 5.0
        assert decision.price == 100.0

    def test_exit_closes_the_whole_position(self) -> None:
        decision = decide(
            has_position=True,
            entry_triggered=False,
            exit_triggered=True,
            cash=0.0,
            position_size=1.0,
            close=110.0,
            position_units=2.0,
        )
        assert decision.action == "exit"
        assert decision.size == 2.0

    def test_flat_without_a_signal_does_nothing(self) -> None:
        decision = decide(
            has_position=False,
            entry_triggered=False,
            exit_triggered=True,
            cash=1_000.0,
            position_size=1.0,
            close=100.0,
        )
        assert decision.action is None

    def test_a_zero_price_never_trades(self) -> None:
        decision = decide(
            has_position=False,
            entry_triggered=True,
            exit_triggered=False,
            cash=1_000.0,
            position_size=1.0,
            close=0.0,
        )
        assert decision.action is None

    def test_entry_sizing_reserves_fee_and_slippage(self) -> None:
        decision = decide(
            has_position=False,
            entry_triggered=True,
            exit_triggered=False,
            cash=1_000.0,
            position_size=1.0,
            close=100.0,
            fee_bps=10.0,
            slippage_bps=20.0,
        )
        assert decision.action == "entry"
        # The price the decision names stays the raw close; sizing uses the
        # slipped fill and leaves room for the fee inside the budget.
        assert decision.price == 100.0
        entry_price = 100.0 * 1.002
        committed = decision.size * entry_price * 1.001
        assert committed == pytest.approx(1_000.0)
        assert decision.size < 10.0


class TestBracketExit:
    def test_no_brackets_configured_never_exits(self) -> None:
        assert (
            bracket_exit(
                entry_price=100.0,
                peak_price=None,
                low=1.0,
                high=1_000.0,
                stop_loss_pct=None,
                take_profit_pct=None,
                trailing_stop_pct=None,
            )
            is None
        )

    def test_stop_loss_books_the_stop_level(self) -> None:
        exit_ = bracket_exit(
            entry_price=100.0,
            peak_price=None,
            low=97.0,
            high=101.0,
            stop_loss_pct=2.0,
            take_profit_pct=None,
            trailing_stop_pct=None,
        )
        assert exit_ is not None
        assert exit_.reason == "stop_loss"
        assert exit_.price == pytest.approx(98.0)

    def test_take_profit_books_the_target(self) -> None:
        exit_ = bracket_exit(
            entry_price=100.0,
            peak_price=None,
            low=99.0,
            high=106.0,
            stop_loss_pct=None,
            take_profit_pct=5.0,
            trailing_stop_pct=None,
        )
        assert exit_ is not None
        assert exit_.reason == "take_profit"
        assert exit_.price == pytest.approx(105.0)

    def test_trailing_stop_follows_the_peak(self) -> None:
        exit_ = bracket_exit(
            entry_price=100.0,
            peak_price=110.0,
            low=106.0,
            high=111.0,
            stop_loss_pct=None,
            take_profit_pct=None,
            trailing_stop_pct=3.0,
        )
        assert exit_ is not None
        assert exit_.reason == "trailing_stop"
        assert exit_.price == pytest.approx(111.0 * 0.97)

    def test_a_bar_that_could_hit_both_books_the_stop(self) -> None:
        exit_ = bracket_exit(
            entry_price=100.0,
            peak_price=None,
            low=95.0,
            high=110.0,
            stop_loss_pct=2.0,
            take_profit_pct=5.0,
            trailing_stop_pct=None,
        )
        assert exit_ is not None
        assert exit_.reason == "stop_loss"

    def test_unusable_prices_never_exit(self) -> None:
        assert (
            bracket_exit(
                entry_price=0.0,
                peak_price=None,
                low=1.0,
                high=2.0,
                stop_loss_pct=2.0,
                take_profit_pct=5.0,
                trailing_stop_pct=3.0,
            )
            is None
        )


class FakeScalars:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return list(self._rows)


class FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return list(self._rows)

    def scalars(self) -> FakeScalars:
        return FakeScalars(self._rows)

    def scalar_one_or_none(self) -> Any | None:
        return self._rows[0] if self._rows else None


def _where_values(clause: Any) -> dict[str, Any]:
    """The column -> bound value pairs of a WHERE clause, best effort."""
    values: dict[str, Any] = {}
    if clause is None:
        return values
    clauses = getattr(clause, "clauses", None)
    if clauses is not None:
        for part in clauses:
            values.update(_where_values(part))
        return values
    left = getattr(clause, "left", None)
    right = getattr(clause, "right", None)
    name = getattr(left, "name", None)
    if name and hasattr(right, "value"):
        values[name] = right.value
    return values


class FakeSession:
    """Routes each query shape the paper store issues to its in-memory rows."""

    def __init__(self, portfolio: Any, strategy: Any) -> None:
        self.portfolio = portfolio
        self.strategy = strategy
        self.positions: list[Any] = []
        self.fills: list[Any] = []
        self.commits = 0

    async def execute(self, query: Any) -> FakeResult:
        descriptions = query.column_descriptions
        if len(descriptions) == 2:
            return FakeResult([(self.portfolio, self.strategy)])
        entity = descriptions[0].get("entity")
        expr = descriptions[0].get("expr")
        criteria = _where_values(query.whereclause)
        if expr is PaperFillModel.id:
            trigger_id = criteria.get("source_trigger_id")
            if trigger_id is None:
                return FakeResult([])
            return FakeResult(
                [f for f in self.fills if f.source_trigger_id == trigger_id]
            )
        if descriptions[0].get("expr") is PaperPositionModel.pnl:
            # Realized P&L of the closed positions.
            return FakeResult([p.pnl for p in self.positions if p.status == "closed"])
        if entity is PaperPositionModel:
            status = criteria.get("status")
            rows = [
                p for p in self.positions if status is None or p.status == status
            ]
            return FakeResult(rows[:1] if status == "open" else rows)
        if entity is PaperFillModel:
            return FakeResult(sorted(self.fills, key=lambda f: -f.fill_time_ms))
        if entity is PaperPortfolioModel:
            if criteria.get("id", self.portfolio.id) != self.portfolio.id:
                return FakeResult([])
            if (
                criteria.get("tenant_id", self.portfolio.tenant_id)
                != self.portfolio.tenant_id
            ):
                return FakeResult([])
            if criteria.get("status", self.portfolio.status) != self.portfolio.status:
                return FakeResult([])
            return FakeResult([self.portfolio])
        return FakeResult([])

    def add(self, obj: Any) -> None:
        if isinstance(obj, PaperPositionModel):
            self.positions.append(obj)
        elif isinstance(obj, PaperFillModel):
            self.fills.append(obj)

    async def commit(self) -> None:
        self.commits += 1

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        pass


def condition(comparator: str, threshold: float) -> dict[str, Any]:
    return {
        "type": "condition",
        "symbol": "BTCUSDT",
        "comparator": comparator,
        "threshold": threshold,
    }


class FakeLogger:
    """Accepts the structured keyword fields the paper store logs."""

    def info(self, *args: Any, **kwargs: Any) -> None:
        pass

    def warning(self, *args: Any, **kwargs: Any) -> None:
        pass


def _setup() -> tuple[PriceHistory, FakeSession, PaperTrader]:
    history = PriceHistory()
    for offset, close in ((0, 100.0), (MINUTE, 101.0)):
        history.append(TENANT, "BTCUSDT", "1m", T0 + offset, close, buy_volume=1.0, volume=2.0)

    portfolio = SimpleNamespace(
        id="paper-1",
        tenant_id=TENANT,
        strategy_id="strategy-1",
        symbol="BTCUSDT",
        interval="1m",
        initial_equity=10_000.0,
        cash=10_000.0,
        position_size=1.0,
        status="active",
        last_open_time_ms=0,
        stop_loss_pct=None,
        take_profit_pct=None,
        trailing_stop_pct=None,
        fee_bps=0.0,
        slippage_bps=0.0,
        name=None,
        created_at=datetime(2023, 11, 14, 22, 13, 20, tzinfo=UTC),
        updated_at=None,
    )
    strategy = SimpleNamespace(
        id="strategy-1",
        entry_expression=condition("above", 100.5),
        exit_expression=condition("above", 0.0),
    )
    session = FakeSession(portfolio, strategy)
    trader = PaperTrader(
        session_factory=lambda: session,
        history=history,
        logger=FakeLogger(),
    )
    return history, session, trader


class TestPaperTrader:
    async def test_opens_then_closes_a_position(self) -> None:
        history, session, trader = _setup()

        await trader.on_candle(TENANT, "BTCUSDT", "1m", T0 + MINUTE, 101.0)
        assert len(session.positions) == 1
        position = session.positions[0]
        assert position.status == "open"
        assert position.size == 10_000.0 / 101.0
        assert session.portfolio.cash == 0.0
        assert session.portfolio.last_open_time_ms == T0 + MINUTE
        assert [fill.side for fill in session.fills] == ["buy"]

        # A redelivered candle is not applied twice.
        await trader.on_candle(TENANT, "BTCUSDT", "1m", T0 + MINUTE, 101.0)
        assert len(session.positions) == 1
        assert len(session.fills) == 1

        history.append(TENANT, "BTCUSDT", "1m", T0 + 2 * MINUTE, 105.0)
        await trader.on_candle(TENANT, "BTCUSDT", "1m", T0 + 2 * MINUTE, 105.0)

        assert position.status == "closed"
        assert position.exit_price == 105.0
        assert position.pnl == position.size * 4.0
        assert session.portfolio.cash == position.size * 105.0
        assert [fill.side for fill in session.fills] == ["buy", "sell"]

    async def test_marks_the_portfolio_to_the_latest_close(self) -> None:
        _, _session, trader = _setup()
        await trader.on_candle(TENANT, "BTCUSDT", "1m", T0 + MINUTE, 101.0)

        views = await trader.list_portfolios(TENANT)

        assert len(views) == 1
        view = views[0]
        assert view.mark_price == 101.0
        assert view.equity == view.cash + view.open_position.size * 101.0
        assert view.unrealized_pnl == 0.0
        assert view.fills == []

    async def test_detail_includes_fills_and_realized_pnl(self) -> None:
        _, session, trader = _setup()
        await trader.on_candle(TENANT, "BTCUSDT", "1m", T0 + MINUTE, 101.0)
        session.positions[0].status = "closed"
        session.positions[0].pnl = 12.5

        view = await trader.get_portfolio(TENANT, "paper-1")

        assert view is not None
        assert view.realized_pnl == 12.5
        assert [fill.side for fill in view.fills] == ["buy"]

    async def test_unknown_portfolio_is_none(self) -> None:
        _, _, trader = _setup()
        assert await trader.get_portfolio(TENANT, "missing") is None


class TestRulePaperActions:
    async def test_buy_opens_a_position_and_records_the_trigger(self) -> None:
        _, session, trader = _setup()

        await trader.apply_rule_action(
            tenant_id=TENANT,
            portfolio_id="paper-1",
            side="buy",
            open_time_ms=T0 + MINUTE,
            close=101.0,
            trigger_id="trigger-1",
        )

        assert len(session.positions) == 1
        assert session.positions[0].status == "open"
        assert session.fills[0].source_trigger_id == "trigger-1"
        assert session.portfolio.cash == 0.0

    async def test_a_redelivered_trigger_does_not_trade_twice(self) -> None:
        _, session, trader = _setup()

        for _ in range(2):
            await trader.apply_rule_action(
                tenant_id=TENANT,
                portfolio_id="paper-1",
                side="buy",
                open_time_ms=T0 + MINUTE,
                close=101.0,
                trigger_id="trigger-1",
            )

        assert len(session.positions) == 1
        assert len(session.fills) == 1

    async def test_sell_closes_the_open_position(self) -> None:
        _, session, trader = _setup()

        await trader.apply_rule_action(
            tenant_id=TENANT,
            portfolio_id="paper-1",
            side="buy",
            open_time_ms=T0 + MINUTE,
            close=101.0,
            trigger_id="trigger-1",
        )
        await trader.apply_rule_action(
            tenant_id=TENANT,
            portfolio_id="paper-1",
            side="sell",
            open_time_ms=T0 + 2 * MINUTE,
            close=105.0,
            trigger_id="trigger-2",
        )

        assert session.positions[0].status == "closed"
        assert session.positions[0].pnl == pytest.approx(
            session.positions[0].size * 4.0
        )
        assert [fill.side for fill in session.fills] == ["buy", "sell"]

    async def test_another_tenants_portfolio_is_ignored(self) -> None:
        _, session, trader = _setup()

        await trader.apply_rule_action(
            tenant_id="22222222-2222-2222-2222-222222222222",
            portfolio_id="paper-1",
            side="buy",
            open_time_ms=T0 + MINUTE,
            close=101.0,
            trigger_id="trigger-1",
        )

        assert session.positions == []
        assert session.fills == []


class TestPaperAnalyticsStore:
    async def test_summarizes_closed_trades(self) -> None:
        _, session, trader = _setup()
        session.portfolio.cash = 10_150.0
        session.positions.append(
            SimpleNamespace(
                status="closed",
                pnl=150.0,
                entry_price=100.0,
                size=2.0,
                exit_time_ms=T0 + MINUTE,
            )
        )

        view = await trader.analytics(TENANT, "paper-1")

        assert view is not None
        assert view.portfolio_id == "paper-1"
        assert view.symbol == "BTCUSDT"
        assert view.interval == "1m"
        assert view.created_at_ms == int(
            datetime(2023, 11, 14, 22, 13, 20, tzinfo=UTC).timestamp() * 1000
        )
        assert view.analytics.closed_trades == 1
        assert view.analytics.realized_pnl == 150.0
        assert view.analytics.equity == 10_150.0
        assert view.analytics.win_rate_pct == 100.0
        assert view.analytics.total_return_pct == pytest.approx(1.5)

    async def test_another_tenants_portfolio_is_none(self) -> None:
        _, _, trader = _setup()

        assert (
            await trader.analytics(
                "22222222-2222-2222-2222-222222222222", "paper-1"
            )
            is None
        )


class TestPaperBrackets:
    """Protective exits close a paper position before the strategy decides."""

    def _quiet_strategy(self, session: FakeSession) -> None:
        # An exit threshold the market can never reach, so only brackets close.
        session.strategy.exit_expression = condition("above", 10_000.0)

    async def _enter(self, history: PriceHistory, trader: PaperTrader) -> None:
        await trader.on_candle(
            TENANT, "BTCUSDT", "1m", T0 + MINUTE, 101.0, high=101.0, low=100.5
        )

    async def test_take_profit_closes_the_position(self) -> None:
        history, session, trader = _setup()
        self._quiet_strategy(session)
        session.portfolio.take_profit_pct = 5.0
        await self._enter(history, trader)

        history.append(TENANT, "BTCUSDT", "1m", T0 + 2 * MINUTE, 106.0)
        await trader.on_candle(
            TENANT, "BTCUSDT", "1m", T0 + 2 * MINUTE, 106.0, high=107.0, low=105.8
        )

        position = session.positions[0]
        assert position.status == "closed"
        assert position.exit_price == pytest.approx(101.0 * 1.05)
        assert session.fills[-1].reason == "take_profit"

    async def test_stop_loss_closes_the_position(self) -> None:
        history, session, trader = _setup()
        self._quiet_strategy(session)
        session.portfolio.stop_loss_pct = 2.0
        await self._enter(history, trader)

        history.append(TENANT, "BTCUSDT", "1m", T0 + 2 * MINUTE, 99.0)
        await trader.on_candle(
            TENANT, "BTCUSDT", "1m", T0 + 2 * MINUTE, 99.0, high=99.5, low=98.0
        )

        position = session.positions[0]
        assert position.status == "closed"
        assert position.exit_price == pytest.approx(101.0 * 0.98)
        assert session.fills[-1].reason == "stop_loss"

    async def test_trailing_stop_closes_from_the_peak(self) -> None:
        history, session, trader = _setup()
        self._quiet_strategy(session)
        session.portfolio.trailing_stop_pct = 3.0
        await self._enter(history, trader)

        history.append(TENANT, "BTCUSDT", "1m", T0 + 2 * MINUTE, 107.0)
        await trader.on_candle(
            TENANT, "BTCUSDT", "1m", T0 + 2 * MINUTE, 107.0, high=110.0, low=105.0
        )

        position = session.positions[0]
        assert position.status == "closed"
        assert position.exit_price == pytest.approx(110.0 * 0.97)
        assert session.fills[-1].reason == "trailing_stop"

    async def test_a_redelivered_candle_does_not_exit_twice(self) -> None:
        history, session, trader = _setup()
        self._quiet_strategy(session)
        session.portfolio.stop_loss_pct = 2.0
        await self._enter(history, trader)

        history.append(TENANT, "BTCUSDT", "1m", T0 + 2 * MINUTE, 99.0)
        await trader.on_candle(
            TENANT, "BTCUSDT", "1m", T0 + 2 * MINUTE, 99.0, high=99.5, low=98.0
        )
        await trader.on_candle(
            TENANT, "BTCUSDT", "1m", T0 + 2 * MINUTE, 99.0, high=99.5, low=98.0
        )

        assert [fill.side for fill in session.fills] == ["buy", "sell"]


class TestTradingCosts:
    """Fees and slippage are booked on every fill, so results are net."""

    async def test_entry_and_exit_book_costs(self) -> None:
        history, session, trader = _setup()
        session.portfolio.fee_bps = 10.0
        session.portfolio.slippage_bps = 10.0

        await trader.on_candle(TENANT, "BTCUSDT", "1m", T0 + MINUTE, 101.0)
        position = session.positions[0]
        buy = session.fills[0]
        entry_exec = 101.0 * 1.001
        assert buy.raw_price == 101.0
        assert buy.price == pytest.approx(entry_exec)
        assert buy.fee == pytest.approx(buy.notional * 0.001)
        assert position.entry_price == pytest.approx(entry_exec * 1.001)
        assert session.portfolio.cash == pytest.approx(0.0, abs=1e-9)

        history.append(TENANT, "BTCUSDT", "1m", T0 + 2 * MINUTE, 105.0)
        await trader.on_candle(TENANT, "BTCUSDT", "1m", T0 + 2 * MINUTE, 105.0)

        sell = session.fills[1]
        assert sell.raw_price == 105.0
        assert sell.price == pytest.approx(105.0 * 0.999)
        assert sell.fee == pytest.approx(sell.notional * 0.001)
        assert position.status == "closed"
        # Flat again: every cost is reflected in the final cash.
        assert position.pnl == pytest.approx(session.portfolio.cash - 10_000.0)

    async def test_analytics_splits_fees_from_slippage(self) -> None:
        _, session, trader = _setup()
        session.fills.append(
            SimpleNamespace(
                price=100.5,
                raw_price=100.0,
                size=2.0,
                fee=0.25,
                fill_time_ms=T0,
            )
        )

        view = await trader.analytics(TENANT, "paper-1")

        assert view is not None
        assert view.analytics.fees_paid == pytest.approx(0.25)
        assert view.analytics.slippage_paid == pytest.approx(1.0)


class _FakePaperTrader:
    def __init__(self, view: PaperAnalyticsView | None) -> None:
        self._view = view

    async def analytics(
        self, tenant_id: str, portfolio_id: str
    ) -> PaperAnalyticsView | None:
        return self._view


def _analytics_view() -> PaperAnalyticsView:
    return PaperAnalyticsView(
        portfolio_id="paper-1",
        symbol="BTCUSDT",
        interval="1m",
        created_at_ms=0,
        analytics=compute_analytics(
            initial_equity=10_000.0,
            equity=10_150.0,
            realized_pnl=150.0,
            unrealized_pnl=0.0,
            trades=[
                ClosedTrade(
                    pnl=150.0, entry_notional=10_000.0, exit_time_ms=MINUTE
                )
            ],
        ),
    )


class TestPaperAnalyticsRoute:
    """The analytics route prices a buy-and-hold benchmark from candles."""

    async def _get(self) -> Any:
        application = FastAPI()
        application.include_router(router)
        application.state.settings = SimpleNamespace(
            query_service_url="http://query-service:8000",
            internal_auth_token="shared",
        )
        application.state.paper_trader = _FakePaperTrader(_analytics_view())
        async with AsyncClient(
            transport=ASGITransport(app=application),
            base_url="http://test",
            headers={"X-Tenant-Id": TENANT},
        ) as client:
            return await client.get("/v1/paper-portfolios/paper-1/analytics")

    async def test_benchmark_is_priced_from_candles(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: dict[str, Any] = {}

        async def fake_fetch(
            client: Any, settings: Any, **kwargs: Any
        ) -> list[tuple[int, float]]:
            calls.update(kwargs)
            return [(0, 100.0), (MINUTE, 110.0)]

        monkeypatch.setattr("app.api.routes.fetch_closes", fake_fetch)
        resp = await self._get()

        assert resp.status_code == 200
        body = resp.json()
        assert body["benchmark_return_pct"] == pytest.approx(10.0)
        assert body["alpha_pct"] == pytest.approx(1.5 - 10.0)
        assert len(body["benchmark_curve"]) == len(body["equity_curve"])
        assert calls["tenant_id"] == TENANT
        assert calls["symbol"] == "BTCUSDT"

    async def test_query_failure_leaves_the_benchmark_empty(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def failing(*args: Any, **kwargs: Any) -> Any:
            raise httpx.ConnectError("unreachable")

        monkeypatch.setattr("app.api.routes.fetch_closes", failing)
        resp = await self._get()

        assert resp.status_code == 200
        assert resp.json()["benchmark_return_pct"] is None
        assert resp.json()["benchmark_curve"] == []


class _ComparingPaperTrader:
    def __init__(self, views: dict[str, PaperAnalyticsView | None]) -> None:
        self._views = views
        self.calls: list[tuple[str, str]] = []

    async def analytics(
        self, tenant_id: str, portfolio_id: str
    ) -> PaperAnalyticsView | None:
        self.calls.append((tenant_id, portfolio_id))
        return self._views.get(portfolio_id)


def _view(portfolio_id: str, equity: float) -> PaperAnalyticsView:
    return PaperAnalyticsView(
        portfolio_id=portfolio_id,
        symbol="BTCUSDT",
        interval="1m",
        created_at_ms=0,
        analytics=compute_analytics(
            initial_equity=10_000.0,
            equity=equity,
            realized_pnl=equity - 10_000.0,
            unrealized_pnl=0.0,
            trades=[],
        ),
    )


class TestPaperComparisonRoute:
    """One read ranks several tenant-owned paper portfolios by return."""

    async def _get(self, trader: Any, ids: str = "paper-1,paper-2") -> Any:
        application = FastAPI()
        application.include_router(router)
        application.state.paper_trader = trader
        async with AsyncClient(
            transport=ASGITransport(app=application),
            base_url="http://test",
            headers={"X-Tenant-Id": TENANT},
        ) as client:
            return await client.get(
                "/v1/paper-portfolios/comparison", params={"ids": ids}
            )

    async def test_ranks_by_return_and_scopes_every_read_to_the_tenant(self) -> None:
        trader = _ComparingPaperTrader(
            {"paper-1": _view("paper-1", 10_100.0), "paper-2": _view("paper-2", 10_500.0)}
        )

        resp = await self._get(trader)

        assert resp.status_code == 200
        body = resp.json()
        assert [row["portfolio_id"] for row in body] == ["paper-2", "paper-1"]
        assert body[0]["total_return_pct"] == pytest.approx(5.0)
        assert trader.calls == [(TENANT, "paper-1"), (TENANT, "paper-2")]

    async def test_unknown_or_foreign_id_is_404(self) -> None:
        trader = _ComparingPaperTrader(
            {"paper-1": _view("paper-1", 10_100.0), "paper-2": None}
        )

        resp = await self._get(trader)

        assert resp.status_code == 404

    async def test_needs_between_two_and_ten_ids(self) -> None:
        trader = _ComparingPaperTrader({"paper-1": _view("paper-1", 10_100.0)})

        assert (await self._get(trader, ids="paper-1")).status_code == 422
        too_many = ",".join(f"paper-{index}" for index in range(11))
        assert (await self._get(trader, ids=too_many)).status_code == 422


class TestPaperFillsBySymbol:
    """The chart overlay read: recent fills across a tenant's portfolios."""

    OTHER = "b2222222-2222-2222-2222-222222222222"
    # SQLite gives UUID columns numeric affinity, so an all-digit UUID would
    # be coerced to a float. Letter-leading ids stay text.
    TENANT_A = "a1111111-1111-1111-1111-111111111111"
    BTC_A = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaa1"
    BTC_B = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbb2"
    ETH_A = "cccccccc-cccc-cccc-cccc-ccccccccccc3"

    async def _factory(self) -> Any:
        pytest.importorskip("aiosqlite")
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as connection:
            await connection.run_sync(PaperPortfolioModel.__table__.create)
            await connection.run_sync(PaperFillModel.__table__.create)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        now = datetime.now(UTC)
        async with factory() as session:
            for portfolio_id, tenant_id, symbol in (
                (self.BTC_A, self.TENANT_A, "BTCUSDT"),
                (self.BTC_B, self.OTHER, "BTCUSDT"),
                (self.ETH_A, self.TENANT_A, "ETHUSDT"),
            ):
                session.add(
                    PaperPortfolioModel(
                        id=portfolio_id,
                        tenant_id=tenant_id,
                        strategy_id="eeeeeeee-eeee-eeee-eeee-eeeeeeeeeee5",
                        symbol=symbol,
                        interval="1m",
                        initial_equity=10_000.0,
                        cash=10_000.0,
                        created_at=now,
                        updated_at=now,
                    )
                )
            for index, (portfolio_id, tenant_id, ts) in enumerate(
                (
                    (self.BTC_A, self.TENANT_A, 100),
                    (self.BTC_B, self.OTHER, 200),
                    (self.ETH_A, self.TENANT_A, 300),
                    (self.BTC_A, self.TENANT_A, 400),
                )
            ):
                session.add(
                    PaperFillModel(
                        id=f"ffffffff-ffff-ffff-ffff-ffffffff{index:04d}",
                        portfolio_id=portfolio_id,
                        position_id="dddddddd-dddd-dddd-dddd-dddddddddd4",
                        tenant_id=tenant_id,
                        side="buy",
                        price=100.0,
                        size=1.0,
                        notional=100.0,
                        reason="entry",
                        fill_time_ms=ts,
                        created_at=now,
                    )
                )
            await session.commit()
        return engine, factory

    async def test_returns_only_the_tenants_fills_for_the_symbol(self) -> None:
        engine, factory = await self._factory()
        try:
            fills = await list_symbol_fills(
                factory, self.TENANT_A, "BTCUSDT", limit=100
            )

            assert [fill.fill_time_ms for fill in fills] == [100, 400]
            assert {str(fill.portfolio_id) for fill in fills} == {self.BTC_A}
        finally:
            await engine.dispose()

    async def test_keeps_the_newest_fills_within_the_limit(self) -> None:
        engine, factory = await self._factory()
        try:
            fills = await list_symbol_fills(factory, self.TENANT_A, "BTCUSDT", limit=1)

            assert [fill.fill_time_ms for fill in fills] == [400]
        finally:
            await engine.dispose()


class TestPaperFillsRoute:
    async def test_scopes_the_read_to_the_tenant_and_symbol(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[tuple[str, str, int]] = []

        async def fake_list(
            session_factory: Any, tenant_id: str, symbol: str, limit: int
        ) -> list[Any]:
            calls.append((tenant_id, symbol, limit))
            return [
                SimpleNamespace(
                    portfolio_id="paper-1",
                    side="buy",
                    price=100.0,
                    size=1.0,
                    notional=100.0,
                    fill_time_ms=5,
                )
            ]

        monkeypatch.setattr("app.api.routes.list_symbol_fills", fake_list)
        application = FastAPI()
        application.include_router(router)
        application.state.session_factory = lambda: None
        async with AsyncClient(
            transport=ASGITransport(app=application),
            base_url="http://test",
            headers={"X-Tenant-Id": TENANT},
        ) as client:
            resp = await client.get(
                "/v1/paper-fills", params={"symbol": "btcusdt", "limit": 25}
            )

        assert resp.status_code == 200
        assert calls == [(TENANT, "BTCUSDT", 25)]
        assert resp.json()[0]["portfolio_id"] == "paper-1"


class TestPaperFillsExportRoute:
    async def test_export_fills_csv_scoped_to_tenant(self) -> None:
        from app.api.routes import get_session_factory

        class _R:
            def __init__(self, one=None, rows=None):
                self._one = one
                self._rows = rows or []
            def scalar_one_or_none(self):
                return self._one
            def scalars(self):
                return self
            def all(self):
                return self._rows

        class _Session:
            def __init__(self, results):
                self._results = list(results)
            async def execute(self, *a, **k):
                return self._results.pop(0)
            async def __aenter__(self):
                return self
            async def __aexit__(self, *a):
                return False

        class _Factory:
            def __init__(self, results):
                self._results = results
            def __call__(self):
                return _Session(self._results)

        portfolio = SimpleNamespace(id="paper-1", tenant_id=TENANT)
        fills = [
            SimpleNamespace(side="buy", price=100.0, raw_price=100.0, size=1.0, notional=100.0, fee=0.1, reason="entry", fill_time_ms=100, portfolio_id="paper-1"),
            SimpleNamespace(side="sell", price=110.0, raw_price=110.0, size=1.0, notional=110.0, fee=0.11, reason="exit", fill_time_ms=200, portfolio_id="paper-1"),
        ]
        factory = _Factory([_R(one=portfolio), _R(rows=fills)])

        application = FastAPI()
        application.include_router(router)
        application.dependency_overrides[get_session_factory] = lambda: factory
        async with AsyncClient(
            transport=ASGITransport(app=application),
            base_url="http://test",
            headers={"X-Tenant-Id": TENANT},
        ) as client:
            resp = await client.get("/v1/paper-portfolios/paper-1/fills/export?format=csv")
            assert resp.status_code == 200
            assert "text/csv" in resp.headers["content-type"]
            body = resp.text
            assert "side,price,raw_price" in body
            lines = [line for line in body.strip().splitlines() if line]
            assert len(lines) == 3

            # json
            factory2 = _Factory([_R(one=portfolio), _R(rows=fills)])
            application.dependency_overrides[get_session_factory] = lambda: factory2
            resp_json = await client.get("/v1/paper-portfolios/paper-1/fills/export?format=json")
            assert resp_json.status_code == 200
            data = resp_json.json()
            assert len(data["fills"]) == 2

            # missing/foreign
            factory3 = _Factory([_R(one=None)])
            application.dependency_overrides[get_session_factory] = lambda: factory3
            missing = await client.get("/v1/paper-portfolios/missing/fills/export?format=csv")
            assert missing.status_code == 404
