"""Shared fixtures.

Unit tests run the write-side use cases against an in-memory fake repository so
they need no database at all. The SQLAlchemy adapter is covered separately by
the integration tests that run against a real Postgres.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.domain import events
from app.domain.models import (
    AlertRule,
    ChartNote,
    ChartWorkspace,
    CopilotConversation,
    CopilotDraft,
    CopilotMessage,
    DashboardLayout,
    LlmUsage,
    PaperPortfolio,
    Portfolio,
    PortfolioPosition,
    ReplayFill,
    ReplayPosition,
    ReplaySession,
    ScreenerScreen,
    ShareLink,
    Strategy,
    Watchlist,
)
from app.main import create_app
from app.settings import Settings

TENANT_ID = "11111111-1111-1111-1111-111111111111"


class FakePublisher:
    def __init__(self) -> None:
        self.published: list[events.DomainEvent] = []

    async def publish(self, event: events.DomainEvent) -> None:
        self.published.append(event)


class FakeRepository:
    """In-memory stand-in for the write repository.

    It mirrors the real adapter closely: writes accumulate in pending lists and
    are moved into the stored maps on commit, and the idempotency ledger is a
    dict keyed by tenant and key.
    """

    def __init__(self) -> None:
        self.watchlists: dict[str, Watchlist] = {}
        self.alert_rules: dict[str, AlertRule] = {}
        self.strategies: dict[str, Strategy] = {}
        self.chart_workspaces: dict[str, ChartWorkspace] = {}
        self.dashboard_layouts: dict[str, DashboardLayout] = {}
        self.chart_notes: dict[str, ChartNote] = {}
        self.copilot_conversations: dict[str, CopilotConversation] = {}
        self.copilot_messages: list[CopilotMessage] = []
        self.copilot_drafts: dict[str, CopilotDraft] = {}
        self.llm_usage: dict[tuple[str, object], LlmUsage] = {}
        self.paper_portfolios: dict[str, PaperPortfolio] = {}
        self.portfolios: dict[str, Portfolio] = {}
        self.portfolio_positions: dict[str, PortfolioPosition] = {}
        self.replay_sessions: dict[str, ReplaySession] = {}
        self.replay_positions: dict[str, ReplayPosition] = {}
        self.replay_fills: list[ReplayFill] = []
        self.share_links: dict[str, ShareLink] = {}
        self.screener_screens: dict[str, ScreenerScreen] = {}
        self._ledger: dict[tuple[str, str], str] = {}
        self._pending: list[object] = []
        self._pending_ledger: list[tuple[str, str, str]] = []

    async def resource_for_key(self, tenant_id: str, key: str) -> str | None:
        return self._ledger.get((tenant_id, key))

    async def add_watchlist(self, watchlist: Watchlist) -> None:
        self._pending.append(watchlist)

    async def add_alert_rule(self, rule: AlertRule) -> None:
        self._pending.append(rule)

    async def record_command(self, tenant_id: str, key: str, resource_id: str) -> None:
        self._pending_ledger.append((tenant_id, key, resource_id))

    async def commit(self) -> None:
        for item in self._pending:
            if isinstance(item, Watchlist):
                self.watchlists[item.id] = item
            elif isinstance(item, AlertRule):
                self.alert_rules[item.id] = item
            elif isinstance(item, Strategy):
                self.strategies[item.id] = item
            elif isinstance(item, ChartWorkspace):
                self.chart_workspaces[item.id] = item
            elif isinstance(item, DashboardLayout):
                self.dashboard_layouts[item.id] = item
            elif isinstance(item, ChartNote):
                self.chart_notes[item.id] = item
            elif isinstance(item, CopilotConversation):
                self.copilot_conversations[item.id] = item
            elif isinstance(item, CopilotMessage):
                self.copilot_messages.append(item)
            elif isinstance(item, CopilotDraft):
                self.copilot_drafts[item.id] = item
            elif isinstance(item, PaperPortfolio):
                self.paper_portfolios[item.id] = item
            elif isinstance(item, Portfolio):
                self.portfolios[item.id] = item
            elif isinstance(item, PortfolioPosition):
                self.portfolio_positions[item.id] = item
            elif isinstance(item, ReplaySession):
                self.replay_sessions[item.id] = item
            elif isinstance(item, ReplayPosition):
                self.replay_positions[item.id] = item
            elif isinstance(item, ReplayFill):
                self.replay_fills.append(item)
            elif isinstance(item, ShareLink):
                self.share_links[item.id] = item
            elif isinstance(item, ScreenerScreen):
                self.screener_screens[item.id] = item
        for tenant_id, key, resource_id in self._pending_ledger:
            self._ledger[(tenant_id, key)] = resource_id
        self._pending.clear()
        self._pending_ledger.clear()

    async def list_watchlists(self, tenant_id: str) -> list[Watchlist]:
        mine = [w for w in self.watchlists.values() if w.tenant_id == tenant_id]
        return sorted(mine, key=lambda w: w.created_at, reverse=True)

    async def get_watchlist(self, tenant_id: str, watchlist_id: str) -> Watchlist | None:
        wl = self.watchlists.get(watchlist_id)
        if wl is not None and wl.tenant_id == tenant_id:
            return wl
        return None

    async def update_watchlist(self, watchlist: Watchlist) -> None:
        self.watchlists[watchlist.id] = watchlist

    async def delete_watchlist(self, watchlist: Watchlist) -> None:
        self.watchlists.pop(watchlist.id, None)

    async def get_alert_rule(self, tenant_id: str, rule_id: str) -> AlertRule | None:
        rule = self.alert_rules.get(rule_id)
        if rule is not None and rule.tenant_id == tenant_id:
            return rule
        return None

    async def soft_delete_alert_rule(self, rule: AlertRule) -> None:
        self.alert_rules[rule.id] = rule

    async def add_strategy(self, strategy: Strategy) -> None:
        self._pending.append(strategy)

    async def list_strategies(self, tenant_id: str) -> list[Strategy]:
        mine = [s for s in self.strategies.values() if s.tenant_id == tenant_id]
        return sorted(mine, key=lambda s: s.created_at, reverse=True)

    async def get_strategy(self, tenant_id: str, strategy_id: str) -> Strategy | None:
        strategy = self.strategies.get(strategy_id)
        if strategy is not None and strategy.tenant_id == tenant_id:
            return strategy
        return None

    async def delete_strategy(self, strategy: Strategy) -> None:
        self.strategies.pop(strategy.id, None)

    async def add_paper_portfolio(self, portfolio: PaperPortfolio) -> None:
        self._pending.append(portfolio)

    async def list_paper_portfolios(self, tenant_id: str) -> list[PaperPortfolio]:
        mine = [p for p in self.paper_portfolios.values() if p.tenant_id == tenant_id]
        # The SQLite adapter orders by created_at; unflushed fakes have no
        # timestamp, so order by id deterministically instead.
        return sorted(mine, key=lambda p: p.id)

    async def get_paper_portfolio(
        self, tenant_id: str, portfolio_id: str
    ) -> PaperPortfolio | None:
        portfolio = self.paper_portfolios.get(portfolio_id)
        if portfolio is not None and portfolio.tenant_id == tenant_id:
            return portfolio
        return None

    async def update_paper_portfolio(self, portfolio: PaperPortfolio) -> None:
        self.paper_portfolios[portfolio.id] = portfolio

    async def reset_paper_portfolio(self, portfolio: PaperPortfolio) -> None:
        portfolio.cash = portfolio.initial_equity
        portfolio.last_open_time_ms = 0
        portfolio.status = "active"
        self.paper_portfolios[portfolio.id] = portfolio

    async def delete_paper_portfolio(self, portfolio: PaperPortfolio) -> None:
        self.paper_portfolios.pop(portfolio.id, None)

    async def add_screener_screen(self, screen: ScreenerScreen) -> None:
        self._pending.append(screen)

    async def list_screener_screens(self, tenant_id: str) -> list[ScreenerScreen]:
        mine = [s for s in self.screener_screens.values() if s.tenant_id == tenant_id]
        return sorted(mine, key=lambda s: s.id)

    async def get_screener_screen(
        self, tenant_id: str, screen_id: str
    ) -> ScreenerScreen | None:
        screen = self.screener_screens.get(screen_id)
        if screen is not None and screen.tenant_id == tenant_id:
            return screen
        return None

    async def delete_screener_screen(self, screen: ScreenerScreen) -> None:
        self.screener_screens.pop(screen.id, None)

    async def add_portfolio(self, portfolio: Portfolio) -> None:
        self._pending.append(portfolio)

    async def list_portfolios(self, tenant_id: str) -> list[Portfolio]:
        mine = [p for p in self.portfolios.values() if p.tenant_id == tenant_id]
        return sorted(mine, key=lambda p: p.id)

    async def get_portfolio(
        self, tenant_id: str, portfolio_id: str
    ) -> Portfolio | None:
        portfolio = self.portfolios.get(portfolio_id)
        if portfolio is not None and portfolio.tenant_id == tenant_id:
            return portfolio
        return None

    async def delete_portfolio(self, portfolio: Portfolio) -> None:
        self.portfolios.pop(portfolio.id, None)
        for position_id, position in list(self.portfolio_positions.items()):
            if position.portfolio_id == portfolio.id:
                self.portfolio_positions.pop(position_id)

    async def add_portfolio_position(self, position: PortfolioPosition) -> None:
        self._pending.append(position)

    async def list_portfolio_positions(
        self, tenant_id: str, portfolio_id: str
    ) -> list[PortfolioPosition]:
        mine = [
            p
            for p in self.portfolio_positions.values()
            if p.tenant_id == tenant_id and p.portfolio_id == portfolio_id
        ]
        return sorted(mine, key=lambda p: (p.symbol, p.side))

    async def clear_portfolio_positions(self, tenant_id: str, portfolio_id: str) -> int:
        to_delete = [
            pid
            for pid, p in self.portfolio_positions.items()
            if p.tenant_id == tenant_id and p.portfolio_id == portfolio_id
        ]
        for pid in to_delete:
            del self.portfolio_positions[pid]
        return len(to_delete)

    async def get_portfolio_position(
        self, tenant_id: str, portfolio_id: str, position_id: str
    ) -> PortfolioPosition | None:
        position = self.portfolio_positions.get(position_id)
        if (
            position is not None
            and position.tenant_id == tenant_id
            and position.portfolio_id == portfolio_id
        ):
            return position
        return None

    async def update_portfolio_position(self, position: PortfolioPosition) -> None:
        self.portfolio_positions[position.id] = position

    async def add_chart_workspace(self, workspace: ChartWorkspace) -> None:
        self._pending.append(workspace)

    async def list_chart_workspaces(self, tenant_id: str) -> list[ChartWorkspace]:
        mine = [w for w in self.chart_workspaces.values() if w.tenant_id == tenant_id]
        # The SQLite adapter orders by updated_at; the fake stores unflushed
        # objects without timestamps, so it orders by name deterministically.
        return sorted(mine, key=lambda w: w.name)

    async def get_chart_workspace(
        self, tenant_id: str, workspace_id: str
    ) -> ChartWorkspace | None:
        workspace = self.chart_workspaces.get(workspace_id)
        if workspace is not None and workspace.tenant_id == tenant_id:
            return workspace
        return None

    async def update_chart_workspace(self, workspace: ChartWorkspace) -> None:
        self.chart_workspaces[workspace.id] = workspace

    async def delete_chart_workspace(self, workspace: ChartWorkspace) -> None:
        self.chart_workspaces.pop(workspace.id, None)

    async def add_dashboard_layout(self, layout: DashboardLayout) -> None:
        self._pending.append(layout)

    async def list_dashboard_layouts(self, tenant_id: str) -> list[DashboardLayout]:
        mine = [layout for layout in self.dashboard_layouts.values() if layout.tenant_id == tenant_id]
        return sorted(mine, key=lambda layout: layout.name)

    async def get_dashboard_layout(
        self, tenant_id: str, layout_id: str
    ) -> DashboardLayout | None:
        layout = self.dashboard_layouts.get(layout_id)
        if layout is not None and layout.tenant_id == tenant_id:
            return layout
        return None

    async def update_dashboard_layout(self, layout: DashboardLayout) -> None:
        self.dashboard_layouts[layout.id] = layout

    async def delete_dashboard_layout(self, layout: DashboardLayout) -> None:
        self.dashboard_layouts.pop(layout.id, None)

    async def add_chart_note(self, note: ChartNote) -> None:
        self._pending.append(note)

    async def list_chart_notes(
        self, tenant_id: str, symbol: str | None, interval: str | None, tag: str | None = None
    ) -> list[ChartNote]:
        mine = [
            note
            for note in self.chart_notes.values()
            if note.tenant_id == tenant_id
            and (symbol is None or note.symbol == symbol)
            and (interval is None or note.interval == interval)
            and (tag is None or note.tag == tag)
        ]
        return sorted(mine, key=lambda note: (note.open_time_ms, note.created_at))

    async def get_chart_note(self, tenant_id: str, note_id: str) -> ChartNote | None:
        note = self.chart_notes.get(note_id)
        if note is not None and note.tenant_id == tenant_id:
            return note
        return None

    async def update_chart_note(self, note: ChartNote) -> None:
        self.chart_notes[note.id] = note

    async def delete_chart_note(self, note: ChartNote) -> None:
        self.chart_notes.pop(note.id, None)

    async def add_copilot_conversation(self, conversation: CopilotConversation) -> None:
        self._pending.append(conversation)

    async def list_copilot_conversations(self, tenant_id: str, limit: int):
        mine = [
            c for c in self.copilot_conversations.values() if c.tenant_id == tenant_id
        ]
        return mine[:limit]

    async def get_copilot_conversation(self, tenant_id: str, conversation_id: str):
        conversation = self.copilot_conversations.get(conversation_id)
        if conversation is not None and conversation.tenant_id == tenant_id:
            return conversation
        return None

    async def add_copilot_message(self, message: CopilotMessage) -> None:
        self._pending.append(message)

    async def list_copilot_messages(
        self, tenant_id: str, conversation_id: str, limit: int
    ):
        mine = [
            m
            for m in self.copilot_messages
            if m.tenant_id == tenant_id and m.conversation_id == conversation_id
        ]
        return mine[:limit]

    async def count_copilot_messages(self, tenant_id: str, conversation_id: str) -> int:
        return sum(
            1
            for m in self.copilot_messages
            if m.tenant_id == tenant_id and m.conversation_id == conversation_id
        )

    async def add_copilot_draft(self, draft: CopilotDraft) -> None:
        self._pending.append(draft)

    async def list_copilot_drafts(
        self, tenant_id: str, conversation_id: str
    ) -> list[CopilotDraft]:
        mine = [
            d
            for d in self.copilot_drafts.values()
            if d.tenant_id == tenant_id and d.conversation_id == conversation_id
        ]
        return sorted(mine, key=lambda d: d.id)

    async def get_copilot_draft(
        self, tenant_id: str, draft_id: str
    ) -> CopilotDraft | None:
        draft = self.copilot_drafts.get(draft_id)
        if draft is not None and draft.tenant_id == tenant_id:
            return draft
        return None

    async def update_copilot_draft(self, draft: CopilotDraft) -> None:
        self.copilot_drafts[draft.id] = draft

    async def get_llm_usage(self, tenant_id: str, day: object) -> LlmUsage | None:
        return self.llm_usage.get((tenant_id, day))

    async def save_llm_usage(self, usage: LlmUsage) -> None:
        self.llm_usage[(usage.tenant_id, usage.day)] = usage

    async def list_llm_usage(self, tenant_id: str, start_day: object, end_day: object) -> list[LlmUsage]:
        rows = [
            usage
            for (owner, _day), usage in self.llm_usage.items()
            if owner == tenant_id and start_day <= usage.day <= end_day
        ]
        return sorted(rows, key=lambda usage: usage.day)

    async def add_share_link(self, link: ShareLink) -> None:
        self._pending.append(link)

    async def list_share_links(self, tenant_id: str) -> list[ShareLink]:
        mine = [s for s in self.share_links.values() if s.tenant_id == tenant_id]
        return sorted(mine, key=lambda s: s.id)

    async def get_share_link(self, share_id: str) -> ShareLink | None:
        return self.share_links.get(share_id)

    async def get_tenant_share_link(
        self, tenant_id: str, share_id: str
    ) -> ShareLink | None:
        link = self.share_links.get(share_id)
        if link is not None and link.tenant_id == tenant_id:
            return link
        return None

    async def add_replay_session(self, session: ReplaySession) -> None:
        self._pending.append(session)

    async def list_replay_sessions(self, tenant_id: str) -> list[ReplaySession]:
        mine = [s for s in self.replay_sessions.values() if s.tenant_id == tenant_id]
        return sorted(mine, key=lambda s: s.id)

    async def get_replay_session(
        self, tenant_id: str, session_id: str
    ) -> ReplaySession | None:
        session = self.replay_sessions.get(session_id)
        if session is not None and session.tenant_id == tenant_id:
            return session
        return None

    async def update_replay_session(self, session: ReplaySession) -> None:
        self.replay_sessions[session.id] = session

    async def add_replay_position(self, position: ReplayPosition) -> None:
        self._pending.append(position)

    async def update_replay_position(self, position: ReplayPosition) -> None:
        self.replay_positions[position.id] = position

    async def get_open_replay_position(
        self, session_id: str
    ) -> ReplayPosition | None:
        open_positions = [
            p
            for p in self.replay_positions.values()
            if p.session_id == session_id and p.status == "open"
        ]
        return open_positions[-1] if open_positions else None

    async def add_replay_fill(self, fill: ReplayFill) -> None:
        self._pending.append(fill)

    async def list_replay_fills(
        self, session_id: str, limit: int
    ) -> list[ReplayFill]:
        mine = [f for f in self.replay_fills if f.session_id == session_id]
        return sorted(mine, key=lambda f: f.fill_time_ms)[:limit]


@pytest.fixture
def repo() -> FakeRepository:
    return FakeRepository()


@pytest.fixture
def publisher() -> FakePublisher:
    return FakePublisher()


@pytest.fixture
def db():
    """An in-memory SQLite session factory plus a table-creation helper."""
    engine = create_async_engine("sqlite+aiosqlite://")
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _make_tables() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(Watchlist.metadata.create_all)

    return factory, _make_tables


@pytest.fixture
def app(db) -> FastAPI:
    """The real app with the SQLite factory and a recording publisher."""
    factory, _ = db
    application = create_app(Settings())
    application.state.session_factory = factory
    application.state.publisher = FakePublisher()
    return application


@pytest.fixture
async def client(app: FastAPI, db) -> AsyncIterator[AsyncClient]:
    _, _make_tables = db
    await _make_tables()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

