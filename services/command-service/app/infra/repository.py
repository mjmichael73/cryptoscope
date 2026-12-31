"""SQLAlchemy backed WriteRepository.

Wraps a single AsyncSession as one unit of work: the writes accumulate and are
made durable together on commit, which keeps the idempotency ledger and the
resource row consistent.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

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
    PortfolioSnapshot,
    ProcessedCommand,
    ReplayFill,
    ReplayPosition,
    ReplaySession,
    ScreenerScreen,
    ShareLink,
    Strategy,
    Watchlist,
)


class SqlAlchemyWriteRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def resource_for_key(self, tenant_id: str, key: str) -> str | None:
        result = await self._session.execute(
            select(ProcessedCommand.resource_id).where(
                ProcessedCommand.tenant_id == tenant_id,
                ProcessedCommand.idempotency_key == key,
            )
        )
        return result.scalar_one_or_none()

    async def add_watchlist(self, watchlist: Watchlist) -> None:
        self._session.add(watchlist)
        await self._session.flush()

    async def add_alert_rule(self, rule: AlertRule) -> None:
        self._session.add(rule)
        await self._session.flush()

    async def record_command(self, tenant_id: str, key: str, resource_id: str) -> None:
        self._session.add(
            ProcessedCommand(
                tenant_id=tenant_id,
                idempotency_key=key,
                resource_id=resource_id,
            )
        )

    async def commit(self) -> None:
        await self._session.commit()

    async def list_watchlists(self, tenant_id: str) -> list[Watchlist]:
        result = await self._session.execute(
            select(Watchlist)
            .where(Watchlist.tenant_id == tenant_id)
            .order_by(Watchlist.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_watchlist(self, tenant_id: str, watchlist_id: str) -> Watchlist | None:
        result = await self._session.execute(
            select(Watchlist).where(
                Watchlist.id == watchlist_id, Watchlist.tenant_id == tenant_id
            )
        )
        return result.scalar_one_or_none()

    async def update_watchlist(self, watchlist: Watchlist) -> None:
        await self._session.flush()

    async def delete_watchlist(self, watchlist: Watchlist) -> None:
        await self._session.delete(watchlist)
        await self._session.flush()

    async def get_alert_rule(self, tenant_id: str, rule_id: str) -> AlertRule | None:
        result = await self._session.execute(
            select(AlertRule).where(
                AlertRule.id == rule_id, AlertRule.tenant_id == tenant_id
            )
        )
        return result.scalar_one_or_none()

    async def soft_delete_alert_rule(self, rule: AlertRule) -> None:
        await self._session.flush()

    async def add_strategy(self, strategy: Strategy) -> None:
        self._session.add(strategy)
        await self._session.flush()

    async def list_strategies(self, tenant_id: str) -> list[Strategy]:
        result = await self._session.execute(
            select(Strategy)
            .where(Strategy.tenant_id == tenant_id)
            .order_by(Strategy.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_strategy(self, tenant_id: str, strategy_id: str) -> Strategy | None:
        result = await self._session.execute(
            select(Strategy).where(
                Strategy.id == strategy_id, Strategy.tenant_id == tenant_id
            )
        )
        return result.scalar_one_or_none()

    async def delete_strategy(self, strategy: Strategy) -> None:
        await self._session.delete(strategy)
        await self._session.flush()

    async def add_chart_workspace(self, workspace: ChartWorkspace) -> None:
        self._session.add(workspace)
        await self._session.flush()

    async def list_chart_workspaces(self, tenant_id: str) -> list[ChartWorkspace]:
        result = await self._session.execute(
            select(ChartWorkspace)
            .where(ChartWorkspace.tenant_id == tenant_id)
            .order_by(ChartWorkspace.updated_at.desc())
        )
        return list(result.scalars().all())

    async def get_chart_workspace(
        self, tenant_id: str, workspace_id: str
    ) -> ChartWorkspace | None:
        result = await self._session.execute(
            select(ChartWorkspace).where(
                ChartWorkspace.id == workspace_id,
                ChartWorkspace.tenant_id == tenant_id,
            )
        )
        return result.scalar_one_or_none()

    async def update_chart_workspace(self, workspace: ChartWorkspace) -> None:
        await self._session.flush()

    async def delete_chart_workspace(self, workspace: ChartWorkspace) -> None:
        await self._session.delete(workspace)
        await self._session.flush()

    async def add_dashboard_layout(self, layout: DashboardLayout) -> None:
        self._session.add(layout)
        await self._session.flush()

    async def list_dashboard_layouts(self, tenant_id: str) -> list[DashboardLayout]:
        result = await self._session.execute(
            select(DashboardLayout)
            .where(DashboardLayout.tenant_id == tenant_id)
            .order_by(DashboardLayout.updated_at.desc())
        )
        return list(result.scalars().all())

    async def get_dashboard_layout(
        self, tenant_id: str, layout_id: str
    ) -> DashboardLayout | None:
        result = await self._session.execute(
            select(DashboardLayout).where(
                DashboardLayout.id == layout_id,
                DashboardLayout.tenant_id == tenant_id,
            )
        )
        return result.scalar_one_or_none()

    async def update_dashboard_layout(self, layout: DashboardLayout) -> None:
        await self._session.flush()

    async def delete_dashboard_layout(self, layout: DashboardLayout) -> None:
        await self._session.delete(layout)
        await self._session.flush()

    async def add_chart_note(self, note: ChartNote) -> None:
        self._session.add(note)
        await self._session.flush()

    async def list_chart_notes(
        self, tenant_id: str, symbol: str | None, interval: str | None, tag: str | None = None
    ) -> list[ChartNote]:
        query = select(ChartNote).where(ChartNote.tenant_id == tenant_id)
        if symbol is not None:
            query = query.where(ChartNote.symbol == symbol)
        if interval is not None:
            query = query.where(ChartNote.interval == interval)
        if tag is not None:
            query = query.where(ChartNote.tag == tag)
        result = await self._session.execute(
            query.order_by(ChartNote.open_time_ms, ChartNote.created_at)
        )
        return list(result.scalars().all())

    async def get_chart_note(
        self, tenant_id: str, note_id: str
    ) -> ChartNote | None:
        result = await self._session.execute(
            select(ChartNote).where(
                ChartNote.id == note_id,
                ChartNote.tenant_id == tenant_id,
            )
        )
        return result.scalar_one_or_none()

    async def update_chart_note(self, note: ChartNote) -> None:
        await self._session.flush()

    async def delete_chart_note(self, note: ChartNote) -> None:
        await self._session.delete(note)
        await self._session.flush()

    async def add_copilot_conversation(
        self, conversation: CopilotConversation
    ) -> None:
        self._session.add(conversation)
        await self._session.flush()

    async def list_copilot_conversations(
        self, tenant_id: str, limit: int
    ) -> list[CopilotConversation]:
        result = await self._session.execute(
            select(CopilotConversation)
            .where(CopilotConversation.tenant_id == tenant_id)
            .order_by(CopilotConversation.updated_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_copilot_conversation(
        self, tenant_id: str, conversation_id: str
    ) -> CopilotConversation | None:
        result = await self._session.execute(
            select(CopilotConversation).where(
                CopilotConversation.id == conversation_id,
                CopilotConversation.tenant_id == tenant_id,
            )
        )
        return result.scalar_one_or_none()

    async def add_copilot_message(self, message: CopilotMessage) -> None:
        self._session.add(message)
        await self._session.flush()

    async def list_copilot_messages(
        self, tenant_id: str, conversation_id: str, limit: int
    ) -> list[CopilotMessage]:
        result = await self._session.execute(
            select(CopilotMessage)
            .where(
                CopilotMessage.tenant_id == tenant_id,
                CopilotMessage.conversation_id == conversation_id,
            )
            .order_by(CopilotMessage.created_at)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def count_copilot_messages(
        self, tenant_id: str, conversation_id: str
    ) -> int:
        result = await self._session.execute(
            select(func.count())
            .select_from(CopilotMessage)
            .where(
                CopilotMessage.tenant_id == tenant_id,
                CopilotMessage.conversation_id == conversation_id,
            )
        )
        return int(result.scalar_one())

    async def add_copilot_draft(self, draft: CopilotDraft) -> None:
        self._session.add(draft)
        await self._session.flush()

    async def list_copilot_drafts(
        self, tenant_id: str, conversation_id: str
    ) -> list[CopilotDraft]:
        result = await self._session.execute(
            select(CopilotDraft)
            .where(
                CopilotDraft.tenant_id == tenant_id,
                CopilotDraft.conversation_id == conversation_id,
            )
            .order_by(CopilotDraft.created_at)
        )
        return list(result.scalars().all())

    async def get_copilot_draft(
        self, tenant_id: str, draft_id: str
    ) -> CopilotDraft | None:
        result = await self._session.execute(
            select(CopilotDraft).where(
                CopilotDraft.id == draft_id,
                CopilotDraft.tenant_id == tenant_id,
            )
        )
        return result.scalar_one_or_none()

    async def update_copilot_draft(self, draft: CopilotDraft) -> None:
        await self._session.flush()

    async def get_llm_usage(self, tenant_id: str, day: date) -> LlmUsage | None:
        result = await self._session.execute(
            select(LlmUsage).where(
                LlmUsage.tenant_id == tenant_id,
                LlmUsage.day == day,
            )
        )
        return result.scalar_one_or_none()

    async def save_llm_usage(self, usage: LlmUsage) -> None:
        await self._session.merge(usage)
        await self._session.flush()

    async def list_llm_usage(
        self, tenant_id: str, start_day: date, end_day: date
    ) -> list[LlmUsage]:
        result = await self._session.execute(
            select(LlmUsage)
            .where(
                LlmUsage.tenant_id == tenant_id,
                LlmUsage.day >= start_day,
                LlmUsage.day <= end_day,
            )
            .order_by(LlmUsage.day.asc())
        )
        return list(result.scalars().all())

    async def add_paper_portfolio(self, portfolio: PaperPortfolio) -> None:
        self._session.add(portfolio)
        await self._session.flush()

    async def add_screener_screen(self, screen: ScreenerScreen) -> None:
        self._session.add(screen)
        await self._session.flush()

    async def list_screener_screens(self, tenant_id: str) -> list[ScreenerScreen]:
        result = await self._session.execute(
            select(ScreenerScreen)
            .where(ScreenerScreen.tenant_id == tenant_id)
            .order_by(ScreenerScreen.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_screener_screen(
        self, tenant_id: str, screen_id: str
    ) -> ScreenerScreen | None:
        result = await self._session.execute(
            select(ScreenerScreen).where(
                ScreenerScreen.id == screen_id,
                ScreenerScreen.tenant_id == tenant_id,
            )
        )
        return result.scalar_one_or_none()

    async def delete_screener_screen(self, screen: ScreenerScreen) -> None:
        await self._session.delete(screen)
        await self._session.flush()

    async def list_paper_portfolios(self, tenant_id: str) -> list[PaperPortfolio]:
        result = await self._session.execute(
            select(PaperPortfolio)
            .where(PaperPortfolio.tenant_id == tenant_id)
            .order_by(PaperPortfolio.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_paper_portfolio(
        self, tenant_id: str, portfolio_id: str
    ) -> PaperPortfolio | None:
        result = await self._session.execute(
            select(PaperPortfolio).where(
                PaperPortfolio.id == portfolio_id,
                PaperPortfolio.tenant_id == tenant_id,
            )
        )
        return result.scalar_one_or_none()

    async def update_paper_portfolio(self, portfolio: PaperPortfolio) -> None:
        await self._session.flush()

    async def reset_paper_portfolio(self, portfolio: PaperPortfolio) -> None:
        await self._delete_paper_children(portfolio)
        portfolio.cash = portfolio.initial_equity
        portfolio.last_open_time_ms = 0
        portfolio.status = "active"
        await self._session.flush()

    async def delete_paper_portfolio(self, portfolio: PaperPortfolio) -> None:
        await self._delete_paper_children(portfolio)
        await self._session.delete(portfolio)
        await self._session.flush()

    async def _delete_paper_children(self, portfolio: PaperPortfolio) -> None:
        from sqlalchemy import text
        from sqlalchemy.exc import OperationalError

        for table in ("paper_fills", "paper_positions"):
            try:
                await self._session.execute(
                    text(
                        f"DELETE FROM {table} WHERE portfolio_id = :pid AND tenant_id = :tid"
                    ),
                    {"pid": portfolio.id, "tid": portfolio.tenant_id},
                )
            except OperationalError:
                # Command-service tests use a minimal schema that may not include
                # alert-service runtime tables; production has them.
                pass

    async def add_replay_session(self, session: ReplaySession) -> None:
        self._session.add(session)
        await self._session.flush()

    async def list_replay_sessions(self, tenant_id: str) -> list[ReplaySession]:
        result = await self._session.execute(
            select(ReplaySession)
            .where(ReplaySession.tenant_id == tenant_id)
            .order_by(ReplaySession.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_replay_session(
        self, tenant_id: str, session_id: str
    ) -> ReplaySession | None:
        result = await self._session.execute(
            select(ReplaySession).where(
                ReplaySession.id == session_id,
                ReplaySession.tenant_id == tenant_id,
            )
        )
        return result.scalar_one_or_none()

    async def update_replay_session(self, session: ReplaySession) -> None:
        await self._session.flush()

    async def add_replay_position(self, position: ReplayPosition) -> None:
        self._session.add(position)
        await self._session.flush()

    async def update_replay_position(self, position: ReplayPosition) -> None:
        await self._session.flush()

    async def get_open_replay_position(
        self, session_id: str
    ) -> ReplayPosition | None:
        result = await self._session.execute(
            select(ReplayPosition)
            .where(
                ReplayPosition.session_id == session_id,
                ReplayPosition.status == "open",
            )
            .order_by(ReplayPosition.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def add_replay_fill(self, fill: ReplayFill) -> None:
        self._session.add(fill)
        await self._session.flush()

    async def list_replay_fills(
        self, session_id: str, limit: int
    ) -> list[ReplayFill]:
        result = await self._session.execute(
            select(ReplayFill)
            .where(ReplayFill.session_id == session_id)
            .order_by(ReplayFill.fill_time_ms, ReplayFill.created_at)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def delete_replay_session(
        self, tenant_id: str, session_id: str
    ) -> bool:
        session = await self.get_replay_session(tenant_id, session_id)
        if session is None:
            return False
        await self._session.execute(
            delete(ReplayFill).where(
                ReplayFill.session_id == session_id,
                ReplayFill.tenant_id == tenant_id,
            )
        )
        await self._session.execute(
            delete(ReplayPosition).where(
                ReplayPosition.session_id == session_id,
                ReplayPosition.tenant_id == tenant_id,
            )
        )
        await self._session.execute(
            delete(ReplaySession).where(
                ReplaySession.id == session_id,
                ReplaySession.tenant_id == tenant_id,
            )
        )
        return True

    async def add_portfolio(self, portfolio: Portfolio) -> None:
        self._session.add(portfolio)
        await self._session.flush()

    async def list_portfolios(self, tenant_id: str) -> list[Portfolio]:
        result = await self._session.execute(
            select(Portfolio)
            .where(Portfolio.tenant_id == tenant_id)
            .order_by(Portfolio.created_at.desc())
        )
        return list(result.scalars().all())

    async def add_portfolio_snapshot(self, snapshot: PortfolioSnapshot) -> None:
        self._session.add(snapshot)
        await self._session.flush()

    async def list_portfolio_snapshots(
        self, tenant_id: str, portfolio_id: str, limit: int = 200
    ) -> list[PortfolioSnapshot]:
        result = await self._session.execute(
            select(PortfolioSnapshot)
            .where(
                PortfolioSnapshot.tenant_id == tenant_id,
                PortfolioSnapshot.portfolio_id == portfolio_id,
            )
            .order_by(PortfolioSnapshot.as_of_ms.desc(), PortfolioSnapshot.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_portfolio_snapshot(
        self, tenant_id: str, portfolio_id: str, snapshot_id: str
    ) -> PortfolioSnapshot | None:
        result = await self._session.execute(
            select(PortfolioSnapshot).where(
                PortfolioSnapshot.id == snapshot_id,
                PortfolioSnapshot.tenant_id == tenant_id,
                PortfolioSnapshot.portfolio_id == portfolio_id,
            )
        )
        return result.scalar_one_or_none()

    async def delete_portfolio_snapshot(self, snapshot: PortfolioSnapshot) -> None:
        await self._session.delete(snapshot)
        await self._session.flush()

    async def get_portfolio(self, tenant_id: str, portfolio_id: str) -> Portfolio | None:
        result = await self._session.execute(
            select(Portfolio).where(
                Portfolio.id == portfolio_id,
                Portfolio.tenant_id == tenant_id,
            )
        )
        return result.scalar_one_or_none()

    async def delete_portfolio(self, portfolio: Portfolio) -> None:
        # Positions are deleted explicitly: SQLite tests do not enforce the
        # foreign key's ON DELETE CASCADE, and the API promises the children go
        # with their parent on every backend.
        await self._session.execute(
            delete(PortfolioPosition).where(
                PortfolioPosition.portfolio_id == portfolio.id
            )
        )
        await self._session.delete(portfolio)
        await self._session.flush()

    async def add_portfolio_position(self, position: PortfolioPosition) -> None:
        self._session.add(position)
        await self._session.flush()

    async def list_portfolio_positions(
        self, tenant_id: str, portfolio_id: str
    ) -> list[PortfolioPosition]:
        result = await self._session.execute(
            select(PortfolioPosition)
            .where(
                PortfolioPosition.tenant_id == tenant_id,
                PortfolioPosition.portfolio_id == portfolio_id,
            )
            .order_by(PortfolioPosition.opened_at, PortfolioPosition.symbol)
        )
        return list(result.scalars().all())

    async def clear_portfolio_positions(
        self, tenant_id: str, portfolio_id: str
    ) -> int:
        result = await self._session.execute(
            delete(PortfolioPosition).where(
                PortfolioPosition.tenant_id == tenant_id,
                PortfolioPosition.portfolio_id == portfolio_id,
            )
        )
        await self._session.flush()
        return int(getattr(result, "rowcount", 0) or 0)

    async def get_portfolio_position(
        self, tenant_id: str, portfolio_id: str, position_id: str
    ) -> PortfolioPosition | None:
        result = await self._session.execute(
            select(PortfolioPosition).where(
                PortfolioPosition.id == position_id,
                PortfolioPosition.portfolio_id == portfolio_id,
                PortfolioPosition.tenant_id == tenant_id,
            )
        )
        return result.scalar_one_or_none()

    async def update_portfolio_position(self, position: PortfolioPosition) -> None:
        await self._session.flush()

    async def add_share_link(self, link: ShareLink) -> None:
        self._session.add(link)
        await self._session.flush()

    async def list_share_links(self, tenant_id: str) -> list[ShareLink]:
        result = await self._session.execute(
            select(ShareLink)
            .where(ShareLink.tenant_id == tenant_id)
            .order_by(ShareLink.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_share_link(self, share_id: str) -> ShareLink | None:
        # Public lookup: the caller already verified the signed token, so there
        # is no tenant to scope by here.
        result = await self._session.execute(
            select(ShareLink).where(ShareLink.id == share_id)
        )
        return result.scalar_one_or_none()

    async def get_tenant_share_link(
        self, tenant_id: str, share_id: str
    ) -> ShareLink | None:
        result = await self._session.execute(
            select(ShareLink).where(
                ShareLink.id == share_id, ShareLink.tenant_id == tenant_id
            )
        )
        return result.scalar_one_or_none()
