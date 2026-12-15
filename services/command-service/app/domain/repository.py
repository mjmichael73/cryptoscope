"""Write-side repository port.

The application service depends on this narrow interface rather than on a
concrete database. That keeps the use cases unit testable with an in-memory
fake and lets the SQLAlchemy adapter live entirely in the infra layer.
"""

from __future__ import annotations

from typing import Protocol

from app.domain.models import (
    AlertRule,
    ChartNote,
    ChartWorkspace,
    CopilotConversation,
    CopilotMessage,
    PaperPortfolio,
    Strategy,
    Watchlist,
)


class WriteRepository(Protocol):
    async def resource_for_key(self, tenant_id: str, key: str) -> str | None:
        """Return the resource id a prior command with this key produced."""
        ...

    async def add_watchlist(self, watchlist: Watchlist) -> None: ...

    async def add_alert_rule(self, rule: AlertRule) -> None: ...

    async def record_command(self, tenant_id: str, key: str, resource_id: str) -> None:
        ...

    async def commit(self) -> None: ...

    async def list_watchlists(self, tenant_id: str) -> list[Watchlist]: ...

    async def get_watchlist(self, tenant_id: str, watchlist_id: str) -> Watchlist | None:
        ...

    async def update_watchlist(self, watchlist: Watchlist) -> None: ...

    async def delete_watchlist(self, watchlist: Watchlist) -> None: ...

    async def get_alert_rule(self, tenant_id: str, rule_id: str) -> AlertRule | None:
        ...

    async def soft_delete_alert_rule(self, rule: AlertRule) -> None: ...

    async def add_strategy(self, strategy: Strategy) -> None: ...

    async def list_strategies(self, tenant_id: str) -> list[Strategy]: ...

    async def get_strategy(self, tenant_id: str, strategy_id: str) -> Strategy | None:
        ...

    async def delete_strategy(self, strategy: Strategy) -> None: ...

    async def add_chart_workspace(self, workspace: ChartWorkspace) -> None: ...

    async def list_chart_workspaces(self, tenant_id: str) -> list[ChartWorkspace]: ...

    async def get_chart_workspace(
        self, tenant_id: str, workspace_id: str
    ) -> ChartWorkspace | None: ...

    async def update_chart_workspace(self, workspace: ChartWorkspace) -> None: ...

    async def delete_chart_workspace(self, workspace: ChartWorkspace) -> None: ...

    async def add_chart_note(self, note: ChartNote) -> None: ...

    async def list_chart_notes(
        self, tenant_id: str, symbol: str | None, interval: str | None
    ) -> list[ChartNote]: ...

    async def get_chart_note(
        self, tenant_id: str, note_id: str
    ) -> ChartNote | None: ...

    async def update_chart_note(self, note: ChartNote) -> None: ...

    async def delete_chart_note(self, note: ChartNote) -> None: ...

    async def add_copilot_conversation(
        self, conversation: CopilotConversation
    ) -> None: ...

    async def list_copilot_conversations(
        self, tenant_id: str, limit: int
    ) -> list[CopilotConversation]: ...

    async def get_copilot_conversation(
        self, tenant_id: str, conversation_id: str
    ) -> CopilotConversation | None: ...

    async def add_copilot_message(self, message: CopilotMessage) -> None: ...

    async def list_copilot_messages(
        self, tenant_id: str, conversation_id: str, limit: int
    ) -> list[CopilotMessage]: ...

    async def count_copilot_messages(
        self, tenant_id: str, conversation_id: str
    ) -> int: ...

    async def add_paper_portfolio(self, portfolio: PaperPortfolio) -> None: ...

    async def list_paper_portfolios(self, tenant_id: str) -> list[PaperPortfolio]: ...

    async def get_paper_portfolio(
        self, tenant_id: str, portfolio_id: str
    ) -> PaperPortfolio | None: ...
