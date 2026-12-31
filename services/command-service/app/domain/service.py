"""Application service holding the write-side use cases.

Each handler is idempotent: it first checks the processed-commands ledger for
the client supplied key and returns the original resource id on a repeat. Only
after the database write commits do we publish the domain event, so a consumer
never sees an event for a change that did not persist.

The service depends on the WriteRepository port and an EventPublisher, so the
use cases are exercised in unit tests without any running infrastructure.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol

from cryptoscope_shared.comparators import (
    ALLOWED_INTERVALS,
    spread_pair_required,
    validate_rule_params,
)
from cryptoscope_shared.expressions import (
    SCHEMA_VERSION,
    ExpressionError,
    canonical_expression,
    expression_symbols,
    primary_condition,
)

from app.domain import copilot, events, journal, usage
from app.domain.commands import (
    AddPortfolioPosition,
    BulkDeleteAlertRules,
    BulkDeleteWatchlists,
    BulkSnoozeAlertRules,
    BulkUpdateAlertRuleStatus,
    ClosePortfolioPosition,
    CloseReplaySession,
    CreateAlertRule,
    CreateChartNote,
    CreateChartWorkspace,
    CreateDashboardLayout,
    CreatePaperPortfolio,
    CreatePortfolio,
    CreateReplaySession,
    CreateScreenerScreen,
    CreateShareLink,
    CreateStrategy,
    CreateWatchlist,
    MergeWatchlistSymbols,
    PlaceReplayOrder,
    RemoveWatchlistSymbols,
    RenameChartWorkspace,
    RenameDashboardLayout,
    RenameScreenerScreen,
    RenameWatchlist,
    UpdateAlertRuleStatus,
    UpdateChartNote,
    UpdateChartWorkspace,
    UpdateDashboardLayout,
    UpdatePortfolio,
    UpdatePortfolioPosition,
    UpdateWatchlist,
)
from app.domain.errors import NotFoundError, RateLimitedError, ValidationError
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
    ReplayFill,
    ReplayPosition,
    ReplaySession,
    ScreenerScreen,
    ShareLink,
    Strategy,
    Watchlist,
)
from app.domain.repository import WriteRepository


class EventPublisher(Protocol):
    async def publish(self, event: events.DomainEvent) -> None: ...


class CommandService:
    def __init__(self, repo: WriteRepository, publisher: EventPublisher) -> None:
        self._repo = repo
        self._publisher = publisher

    async def create_watchlist(self, cmd: CreateWatchlist) -> str:
        if not cmd.name.strip():
            raise ValidationError("watchlist name must not be empty")

        existing = await self._repo.resource_for_key(cmd.tenant_id, cmd.idempotency_key)
        if existing is not None:
            return existing

        watchlist = Watchlist(
            id=str(uuid.uuid4()),
            tenant_id=cmd.tenant_id,
            name=cmd.name.strip(),
            symbols=[s.upper() for s in cmd.symbols],
        )
        await self._repo.add_watchlist(watchlist)
        await self._repo.record_command(cmd.tenant_id, cmd.idempotency_key, watchlist.id)
        await self._repo.commit()

        await self._publisher.publish(
            events.watchlist_created(
                cmd.tenant_id, watchlist.id, watchlist.name, list(watchlist.symbols)
            )
        )
        return watchlist.id

    async def create_alert_rule(self, cmd: CreateAlertRule) -> str:
        rule_params = _validated_rule_params(cmd)
        paper_action, paper_portfolio_id = await self._validated_paper_action(cmd)

        existing = await self._repo.resource_for_key(cmd.tenant_id, cmd.idempotency_key)
        if existing is not None:
            return existing

        rule = AlertRule(
            id=str(uuid.uuid4()),
            tenant_id=cmd.tenant_id,
            symbol=rule_params.symbol,
            comparator=rule_params.comparator,
            threshold=rule_params.threshold,
            interval=rule_params.interval,
            window_seconds=rule_params.window_seconds,
            cooldown_seconds=rule_params.cooldown_seconds,
            symbol_b=rule_params.symbol_b,
            expression=rule_params.expression,
            schema_version=SCHEMA_VERSION if rule_params.expression is not None else 1,
            paper_action=paper_action,
            paper_portfolio_id=paper_portfolio_id,
        )
        await self._repo.add_alert_rule(rule)
        await self._repo.record_command(cmd.tenant_id, cmd.idempotency_key, rule.id)
        await self._repo.commit()

        await self._publisher.publish(
            events.alert_rule_created(
                cmd.tenant_id,
                rule.id,
                rule.symbol,
                rule.comparator,
                rule.threshold,
                interval=rule.interval,
                window_seconds=rule.window_seconds,
                cooldown_seconds=rule.cooldown_seconds,
                symbol_b=rule.symbol_b,
                expression=rule.expression,
            )
        )
        return rule.id

    async def _validated_paper_action(
        self, cmd: CreateAlertRule
    ) -> tuple[str | None, str | None]:
        """Normalize a rule's optional paper action and check its target.

        The portfolio must belong to the rule's tenant; a foreign id reads as
        not found exactly like any other cross-tenant lookup.
        """
        action = (cmd.paper_action or "").strip().lower() or None
        portfolio_id = (cmd.paper_portfolio_id or "").strip() or None
        if action is None and portfolio_id is None:
            return None, None
        if action not in {"buy", "sell"}:
            raise ValidationError("paper_action must be buy or sell")
        if portfolio_id is None:
            raise ValidationError("paper_action requires a paper_portfolio_id")
        if await self._repo.get_paper_portfolio(cmd.tenant_id, portfolio_id) is None:
            raise NotFoundError("paper portfolio not found")
        return action, portfolio_id

    async def list_watchlists(self, tenant_id: str) -> list[Watchlist]:
        return await self._repo.list_watchlists(tenant_id)

    async def get_watchlist(self, tenant_id: str, watchlist_id: str) -> Watchlist:
        watchlist = await self._repo.get_watchlist(tenant_id, watchlist_id)
        if watchlist is None:
            raise NotFoundError("watchlist not found")
        return watchlist

    async def update_watchlist(self, cmd: UpdateWatchlist) -> Watchlist:
        if not cmd.name.strip():
            raise ValidationError("watchlist name must not be empty")

        watchlist = await self._repo.get_watchlist(cmd.tenant_id, cmd.watchlist_id)
        if watchlist is None:
            raise NotFoundError("watchlist not found")

        watchlist.name = cmd.name.strip()
        watchlist.symbols = [s.upper() for s in cmd.symbols]
        await self._repo.update_watchlist(watchlist)
        await self._repo.commit()

        await self._publisher.publish(
            events.watchlist_updated(
                cmd.tenant_id, watchlist.id, watchlist.name, list(watchlist.symbols)
            )
        )
        return watchlist

    async def rename_watchlist(self, cmd: RenameWatchlist) -> Watchlist:
        name = cmd.name.strip()
        if not name:
            raise ValidationError("watchlist name must not be empty")

        watchlist = await self._repo.get_watchlist(cmd.tenant_id, cmd.watchlist_id)
        if watchlist is None:
            raise NotFoundError("watchlist not found")

        watchlist.name = name
        await self._repo.update_watchlist(watchlist)
        await self._repo.commit()

        await self._publisher.publish(
            events.watchlist_updated(
                cmd.tenant_id, watchlist.id, watchlist.name, list(watchlist.symbols)
            )
        )
        return watchlist

    async def merge_watchlist_symbols(self, cmd: MergeWatchlistSymbols) -> Watchlist:
        watchlist = await self._repo.get_watchlist(cmd.tenant_id, cmd.watchlist_id)
        if watchlist is None:
            raise NotFoundError("watchlist not found")

        incoming = [s.strip().upper() for s in cmd.symbols if s and s.strip()]
        if not incoming:
            raise ValidationError("at least one symbol is required")
        # Deduplicate while preserving existing order, then append new ones.
        seen = {s.upper() for s in watchlist.symbols}
        merged = list(watchlist.symbols)
        for sym in incoming:
            if sym not in seen:
                seen.add(sym)
                merged.append(sym)
        if len(merged) > 100:
            raise ValidationError("watchlist cannot contain more than 100 symbols")
        watchlist.symbols = merged
        await self._repo.update_watchlist(watchlist)
        await self._repo.commit()

        await self._publisher.publish(
            events.watchlist_updated(
                cmd.tenant_id, watchlist.id, watchlist.name, list(watchlist.symbols)
            )
        )
        return watchlist

    async def remove_watchlist_symbols(self, cmd: RemoveWatchlistSymbols) -> Watchlist:
        watchlist = await self._repo.get_watchlist(cmd.tenant_id, cmd.watchlist_id)
        if watchlist is None:
            raise NotFoundError("watchlist not found")

        to_remove = {s.strip().upper() for s in cmd.symbols if s and s.strip()}
        if not to_remove:
            raise ValidationError("at least one symbol is required")
        watchlist.symbols = [s for s in watchlist.symbols if s.upper() not in to_remove]
        await self._repo.update_watchlist(watchlist)
        await self._repo.commit()

        await self._publisher.publish(
            events.watchlist_updated(
                cmd.tenant_id, watchlist.id, watchlist.name, list(watchlist.symbols)
            )
        )
        return watchlist

    async def delete_watchlist(self, tenant_id: str, watchlist_id: str) -> None:
        watchlist = await self._repo.get_watchlist(tenant_id, watchlist_id)
        if watchlist is None:
            raise NotFoundError("watchlist not found")

        await self._repo.delete_watchlist(watchlist)
        await self._repo.commit()

        await self._publisher.publish(events.watchlist_deleted(tenant_id, watchlist.id))

    async def bulk_delete_watchlists(self, cmd: BulkDeleteWatchlists) -> dict[str, list[str]]:
        if not cmd.watchlist_ids:
            raise ValidationError("watchlist_ids must not be empty")
        if len(cmd.watchlist_ids) > 100:
            raise ValidationError("watchlist_ids must not exceed 100")
        deleted: list[str] = []
        skipped: list[str] = []
        for watchlist_id in cmd.watchlist_ids:
            watchlist = await self._repo.get_watchlist(cmd.tenant_id, watchlist_id)
            if watchlist is None:
                skipped.append(watchlist_id)
                continue
            await self._repo.delete_watchlist(watchlist)
            deleted.append(watchlist_id)
        if deleted:
            await self._repo.commit()
            for watchlist_id in deleted:
                await self._publisher.publish(events.watchlist_deleted(cmd.tenant_id, watchlist_id))
        return {"deleted": deleted, "skipped": skipped}

    async def duplicate_watchlist(
        self, tenant_id: str, watchlist_id: str, idempotency_key: str
    ) -> str:
        existing = await self._repo.resource_for_key(tenant_id, idempotency_key)
        if existing is not None:
            return existing
        source = await self._repo.get_watchlist(tenant_id, watchlist_id)
        if source is None:
            raise NotFoundError("watchlist not found")

        watchlist = Watchlist(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            name=f"Copy of {source.name}".strip(),
            symbols=list(source.symbols),
        )
        await self._repo.add_watchlist(watchlist)
        await self._repo.record_command(tenant_id, idempotency_key, watchlist.id)
        await self._repo.commit()

        await self._publisher.publish(
            events.watchlist_created(
                tenant_id, watchlist.id, watchlist.name, list(watchlist.symbols)
            )
        )
        return watchlist.id

    async def delete_alert_rule(self, tenant_id: str, rule_id: str) -> None:
        rule = await self._repo.get_alert_rule(tenant_id, rule_id)
        if rule is None:
            raise NotFoundError("alert rule not found")

        rule.status = "deleted"
        await self._repo.soft_delete_alert_rule(rule)
        await self._repo.commit()

        await self._publisher.publish(
            events.alert_rule_deleted(tenant_id, rule.id, rule.symbol)
        )

    async def set_alert_rule_status(
        self, cmd: UpdateAlertRuleStatus
    ) -> AlertRule:
        if cmd.status not in {"active", "paused"}:
            raise ValidationError("status must be 'active' or 'paused'")
        rule = await self._repo.get_alert_rule(cmd.tenant_id, cmd.rule_id)
        if rule is None or rule.status == "deleted":
            raise NotFoundError("alert rule not found")
        now = datetime.now(UTC)
        if cmd.snooze_seconds is not None:
            # Snooze keeps the rule active in storage but alert-service skips it
            # until snoozed_until passes, so it resumes automatically.
            rule.status = "active"
            rule.snoozed_until = now + timedelta(seconds=cmd.snooze_seconds)
        elif cmd.status == "active":
            rule.status = "active"
            rule.snoozed_until = None
        else:
            rule.status = "paused"
            rule.snoozed_until = None
        rule.updated_at = now
        await self._repo.commit()
        return rule

    async def bulk_set_alert_rule_status(self, cmd: BulkUpdateAlertRuleStatus) -> dict[str, list[str]]:
        if cmd.status not in {"active", "paused"}:
            raise ValidationError("status must be 'active' or 'paused'")
        if not cmd.rule_ids:
            raise ValidationError("rule_ids must not be empty")
        if len(cmd.rule_ids) > 100:
            raise ValidationError("rule_ids must not exceed 100")
        updated: list[str] = []
        skipped: list[str] = []
        now = datetime.now(UTC)
        for rule_id in cmd.rule_ids:
            rule = await self._repo.get_alert_rule(cmd.tenant_id, rule_id)
            if rule is None or rule.status == "deleted":
                skipped.append(rule_id)
                continue
            rule.status = cmd.status
            rule.snoozed_until = None
            rule.updated_at = now
            updated.append(rule_id)
        if updated:
            await self._repo.commit()
        return {"updated": updated, "skipped": skipped}

    async def bulk_snooze_alert_rules(self, cmd: BulkSnoozeAlertRules) -> dict[str, list[str]]:
        if not cmd.rule_ids:
            raise ValidationError("rule_ids must not be empty")
        if len(cmd.rule_ids) > 100:
            raise ValidationError("rule_ids must not exceed 100")
        if cmd.snooze_seconds < 60 or cmd.snooze_seconds > 30 * 24 * 3600:
            raise ValidationError("snooze_seconds must be between 60 and 2592000")
        updated: list[str] = []
        skipped: list[str] = []
        now = datetime.now(UTC)
        until = now + timedelta(seconds=cmd.snooze_seconds)
        for rule_id in cmd.rule_ids:
            rule = await self._repo.get_alert_rule(cmd.tenant_id, rule_id)
            if rule is None or rule.status == "deleted":
                skipped.append(rule_id)
                continue
            rule.status = "active"
            rule.snoozed_until = until
            rule.updated_at = now
            updated.append(rule_id)
        if updated:
            await self._repo.commit()
        return {"updated": updated, "skipped": skipped}

    async def bulk_delete_alert_rules(self, cmd: BulkDeleteAlertRules) -> dict[str, list[str]]:
        if not cmd.rule_ids:
            raise ValidationError("rule_ids must not be empty")
        if len(cmd.rule_ids) > 100:
            raise ValidationError("rule_ids must not exceed 100")
        deleted: list[str] = []
        skipped: list[str] = []
        deleted_rules: list[tuple[str, str]] = []
        for rule_id in cmd.rule_ids:
            rule = await self._repo.get_alert_rule(cmd.tenant_id, rule_id)
            if rule is None or rule.status == "deleted":
                skipped.append(rule_id)
                continue
            rule.status = "deleted"
            await self._repo.soft_delete_alert_rule(rule)
            deleted.append(rule_id)
            deleted_rules.append((rule.id, rule.symbol))
        if deleted_rules:
            await self._repo.commit()
            for deleted_id, symbol in deleted_rules:
                await self._publisher.publish(
                    events.alert_rule_deleted(cmd.tenant_id, deleted_id, symbol)
                )
        return {"deleted": deleted, "skipped": skipped}

    async def duplicate_alert_rule(
        self, tenant_id: str, rule_id: str, idempotency_key: str
    ) -> str:
        existing = await self._repo.resource_for_key(tenant_id, idempotency_key)
        if existing is not None:
            return existing
        source = await self._repo.get_alert_rule(tenant_id, rule_id)
        if source is None or source.status == "deleted":
            raise NotFoundError("alert rule not found")

        if source.paper_portfolio_id is not None:
            portfolio = await self._repo.get_paper_portfolio(
                tenant_id, source.paper_portfolio_id
            )
            if portfolio is None:
                raise NotFoundError("paper portfolio not found")

        rule = AlertRule(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            symbol=source.symbol,
            comparator=source.comparator,
            threshold=source.threshold,
            interval=source.interval,
            window_seconds=source.window_seconds,
            cooldown_seconds=source.cooldown_seconds,
            symbol_b=source.symbol_b,
            expression=source.expression,
            schema_version=source.schema_version,
            paper_action=source.paper_action,
            paper_portfolio_id=source.paper_portfolio_id,
        )
        await self._repo.add_alert_rule(rule)
        await self._repo.record_command(tenant_id, idempotency_key, rule.id)
        await self._repo.commit()
        await self._publisher.publish(
            events.alert_rule_created(
                tenant_id,
                rule.id,
                rule.symbol,
                rule.comparator,
                rule.threshold,
                interval=rule.interval,
                window_seconds=rule.window_seconds,
                cooldown_seconds=rule.cooldown_seconds,
                symbol_b=rule.symbol_b,
                expression=rule.expression,
            )
        )
        return rule.id

    async def create_strategy(self, cmd: CreateStrategy) -> str:
        existing = await self._repo.resource_for_key(cmd.tenant_id, cmd.idempotency_key)
        if existing is not None:
            return existing

        name = cmd.name.strip()
        if not name:
            raise ValidationError("strategy name must not be empty")
        if cmd.interval not in ALLOWED_INTERVALS:
            raise ValidationError(
                f"interval must be one of: {', '.join(sorted(ALLOWED_INTERVALS))}"
            )
        if cmd.position_size <= 0 or cmd.position_size > 1:
            raise ValidationError("position_size must be in (0, 1]")
        symbol = cmd.symbol.strip().upper()
        if not symbol:
            raise ValidationError("symbol is required")

        try:
            entry = canonical_expression(cmd.entry_expression)
            exit_ = canonical_expression(cmd.exit_expression)
        except ExpressionError as exc:
            raise ValidationError(str(exc)) from exc
        for label, tree in (("entry", entry), ("exit", exit_)):
            if symbol not in expression_symbols(tree):
                raise ValidationError(
                    f"{label} expression must reference {symbol}"
                )

        strategy = Strategy(
            id=str(uuid.uuid4()),
            tenant_id=cmd.tenant_id,
            name=name,
            symbol=symbol,
            interval=cmd.interval,
            entry_expression=entry,
            exit_expression=exit_,
            position_size=cmd.position_size,
        )
        await self._repo.add_strategy(strategy)
        await self._repo.record_command(cmd.tenant_id, cmd.idempotency_key, strategy.id)
        await self._repo.commit()
        return strategy.id

    async def list_strategies(self, tenant_id: str) -> list[Strategy]:
        return await self._repo.list_strategies(tenant_id)

    async def get_strategy(self, tenant_id: str, strategy_id: str) -> Strategy:
        strategy = await self._repo.get_strategy(tenant_id, strategy_id)
        if strategy is None:
            raise NotFoundError("strategy not found")
        return strategy

    async def delete_strategy(self, tenant_id: str, strategy_id: str) -> None:
        strategy = await self._repo.get_strategy(tenant_id, strategy_id)
        if strategy is None:
            raise NotFoundError("strategy not found")
        await self._repo.delete_strategy(strategy)
        await self._repo.commit()

    async def create_paper_portfolio(self, cmd: CreatePaperPortfolio) -> str:
        """Start paper trading for a strategy, returning the original id on a retry."""
        existing = await self._repo.resource_for_key(cmd.tenant_id, cmd.idempotency_key)
        if existing is not None:
            return existing
        if cmd.initial_equity <= 0:
            raise ValidationError("initial_equity must be positive")
        for name, value in (
            ("stop_loss_pct", cmd.stop_loss_pct),
            ("take_profit_pct", cmd.take_profit_pct),
            ("trailing_stop_pct", cmd.trailing_stop_pct),
        ):
            if value is not None and not 0 < value <= 100:
                raise ValidationError(f"{name} must be between 0 and 100")
        fee_bps = _validated_cost_bps("fee_bps", cmd.fee_bps)
        slippage_bps = _validated_cost_bps("slippage_bps", cmd.slippage_bps)
        strategy = await self._repo.get_strategy(cmd.tenant_id, cmd.strategy_id)
        if strategy is None:
            raise NotFoundError("strategy not found")

        portfolio = PaperPortfolio(
            id=str(uuid.uuid4()),
            tenant_id=cmd.tenant_id,
            strategy_id=strategy.id,
            symbol=strategy.symbol,
            interval=strategy.interval,
            initial_equity=cmd.initial_equity,
            cash=cmd.initial_equity,
            position_size=strategy.position_size,
            status="active",
            last_open_time_ms=0,
            stop_loss_pct=cmd.stop_loss_pct,
            take_profit_pct=cmd.take_profit_pct,
            trailing_stop_pct=cmd.trailing_stop_pct,
            fee_bps=fee_bps,
            slippage_bps=slippage_bps,
        )
        await self._repo.add_paper_portfolio(portfolio)
        await self._repo.record_command(cmd.tenant_id, cmd.idempotency_key, portfolio.id)
        await self._repo.commit()
        return portfolio.id

    async def list_paper_portfolios(self, tenant_id: str) -> list[PaperPortfolio]:
        return await self._repo.list_paper_portfolios(tenant_id)

    async def get_paper_portfolio(
        self, tenant_id: str, portfolio_id: str
    ) -> PaperPortfolio:
        portfolio = await self._repo.get_paper_portfolio(tenant_id, portfolio_id)
        if portfolio is None:
            raise NotFoundError("paper portfolio not found")
        return portfolio

    async def update_paper_portfolio(
        self, tenant_id: str, portfolio_id: str, name: str
    ) -> PaperPortfolio:
        portfolio = await self.get_paper_portfolio(tenant_id, portfolio_id)
        cleaned = name.strip()
        if not cleaned:
            raise ValidationError("paper portfolio name must not be empty")
        if len(cleaned) > 120:
            raise ValidationError("paper portfolio name must be at most 120 characters")
        portfolio.name = cleaned
        await self._repo.update_paper_portfolio(portfolio)
        await self._repo.commit()
        return portfolio

    async def stop_paper_portfolio(
        self, tenant_id: str, portfolio_id: str
    ) -> PaperPortfolio:
        """Stop applying candles; open positions and fills stay for the record."""
        portfolio = await self.get_paper_portfolio(tenant_id, portfolio_id)
        portfolio.status = "stopped"
        await self._repo.commit()
        return portfolio

    async def reset_paper_portfolio(
        self, tenant_id: str, portfolio_id: str
    ) -> PaperPortfolio:
        """Clear fills/positions and restart the portfolio from its initial equity."""
        portfolio = await self.get_paper_portfolio(tenant_id, portfolio_id)
        await self._repo.reset_paper_portfolio(portfolio)
        await self._repo.commit()
        return portfolio

    async def duplicate_paper_portfolio(
        self, tenant_id: str, portfolio_id: str, idempotency_key: str
    ) -> str:
        existing = await self._repo.resource_for_key(tenant_id, idempotency_key)
        if existing is not None:
            return existing
        source = await self._repo.get_paper_portfolio(tenant_id, portfolio_id)
        if source is None:
            raise NotFoundError("paper portfolio not found")

        portfolio = PaperPortfolio(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            strategy_id=source.strategy_id,
            name=f"Copy of {source.name or source.symbol}".strip(),
            symbol=source.symbol,
            interval=source.interval,
            initial_equity=source.initial_equity,
            cash=source.initial_equity,
            position_size=source.position_size,
            status="active",
            last_open_time_ms=0,
            stop_loss_pct=source.stop_loss_pct,
            take_profit_pct=source.take_profit_pct,
            trailing_stop_pct=source.trailing_stop_pct,
            fee_bps=source.fee_bps,
            slippage_bps=source.slippage_bps,
        )
        await self._repo.add_paper_portfolio(portfolio)
        await self._repo.record_command(tenant_id, idempotency_key, portfolio.id)
        await self._repo.commit()
        return portfolio.id

    async def delete_paper_portfolio(self, tenant_id: str, portfolio_id: str) -> None:
        """Delete a paper portfolio and its fills/positions."""
        portfolio = await self.get_paper_portfolio(tenant_id, portfolio_id)
        await self._repo.delete_paper_portfolio(portfolio)
        await self._repo.commit()

    async def create_screener_screen(self, cmd: CreateScreenerScreen) -> str:
        """Save a named screener filter set, returning the original id on a retry."""
        existing = await self._repo.resource_for_key(cmd.tenant_id, cmd.idempotency_key)
        if existing is not None:
            return existing
        name = cmd.name.strip()
        if not name:
            raise ValidationError("screener screen name must not be empty")
        screen = ScreenerScreen(
            id=str(uuid.uuid4()),
            tenant_id=cmd.tenant_id,
            name=name,
            filters=dict(cmd.filters),
        )
        await self._repo.add_screener_screen(screen)
        await self._repo.record_command(cmd.tenant_id, cmd.idempotency_key, screen.id)
        await self._repo.commit()
        return screen.id

    async def list_screener_screens(self, tenant_id: str) -> list[ScreenerScreen]:
        return await self._repo.list_screener_screens(tenant_id)

    async def delete_screener_screen(self, tenant_id: str, screen_id: str) -> None:
        screen = await self._repo.get_screener_screen(tenant_id, screen_id)
        if screen is None:
            raise NotFoundError("screener screen not found")
        await self._repo.delete_screener_screen(screen)
        await self._repo.commit()

    async def duplicate_screener_screen(
        self, tenant_id: str, screen_id: str, idempotency_key: str
    ) -> str:
        existing = await self._repo.resource_for_key(tenant_id, idempotency_key)
        if existing is not None:
            return existing
        source = await self._repo.get_screener_screen(tenant_id, screen_id)
        if source is None:
            raise NotFoundError("screener screen not found")
        name = _unique_copy_name(
            source.name,
            [screen.name for screen in await self._repo.list_screener_screens(tenant_id)],
            max_length=120,
        )
        screen = ScreenerScreen(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            name=name,
            filters=dict(source.filters),
        )
        await self._repo.add_screener_screen(screen)
        await self._repo.record_command(tenant_id, idempotency_key, screen.id)
        await self._repo.commit()
        return screen.id

    async def rename_screener_screen(
        self, cmd: RenameScreenerScreen
    ) -> ScreenerScreen:
        screen = await self._repo.get_screener_screen(cmd.tenant_id, cmd.screen_id)
        if screen is None:
            raise NotFoundError("screener screen not found")
        name = cmd.name.strip()
        if not name:
            raise ValidationError("screener screen name must not be empty")
        screen.name = name
        await self._repo.commit()
        return screen

    async def create_replay_session(self, cmd: CreateReplaySession) -> str:
        """Open a practice account for a replay, returning the original id on retry."""
        existing = await self._repo.resource_for_key(cmd.tenant_id, cmd.idempotency_key)
        if existing is not None:
            return existing
        symbol, interval, initial_equity = _validated_replay_session(
            cmd.symbol, cmd.interval, cmd.initial_equity
        )
        fee_bps = _validated_cost_bps("fee_bps", cmd.fee_bps)
        slippage_bps = _validated_cost_bps("slippage_bps", cmd.slippage_bps)
        session = ReplaySession(
            id=str(uuid.uuid4()),
            tenant_id=cmd.tenant_id,
            symbol=symbol,
            interval=interval,
            initial_equity=initial_equity,
            cash=initial_equity,
            realized_pnl=0.0,
            status="active",
            last_price=0.0,
            last_time_ms=0,
            fee_bps=fee_bps,
            slippage_bps=slippage_bps,
        )
        await self._repo.add_replay_session(session)
        await self._repo.record_command(cmd.tenant_id, cmd.idempotency_key, session.id)
        await self._repo.commit()
        return session.id

    async def list_replay_sessions(self, tenant_id: str) -> list[ReplaySession]:
        return await self._repo.list_replay_sessions(tenant_id)

    async def get_replay_session(
        self, tenant_id: str, session_id: str
    ) -> ReplaySession:
        session = await self._repo.get_replay_session(tenant_id, session_id)
        if session is None:
            raise NotFoundError("replay session not found")
        return session

    async def delete_replay_session(self, tenant_id: str, session_id: str) -> None:
        deleted = await self._repo.delete_replay_session(tenant_id, session_id)
        if not deleted:
            raise NotFoundError("replay session not found")
        await self._repo.commit()

    async def get_open_replay_position(
        self, tenant_id: str, session_id: str
    ) -> ReplayPosition | None:
        await self.get_replay_session(tenant_id, session_id)
        return await self._repo.get_open_replay_position(session_id)

    async def list_replay_fills(
        self, tenant_id: str, session_id: str, limit: int = 100
    ) -> list[ReplayFill]:
        await self.get_replay_session(tenant_id, session_id)
        return await self._repo.list_replay_fills(session_id, limit)

    async def place_replay_order(self, cmd: PlaceReplayOrder) -> ReplaySession:
        """Fill a manual order at the replay clock's price.

        Buys open or average into the single long position; a sell closes it
        whole. The order's time must not travel backwards, so a fill can never
        use a price the replay has not reached yet.
        """
        session = await self.get_replay_session(cmd.tenant_id, cmd.session_id)
        if session.status != "active":
            raise ValidationError("replay session is closed")
        side, raw_price, time_ms = _validated_replay_order(cmd.side, cmd.price, cmd.time_ms)
        if time_ms < session.last_time_ms:
            raise ValidationError("order time precedes the replay clock")

        fee_rate = (session.fee_bps or 0.0) / 10_000.0
        slip = (session.slippage_bps or 0.0) / 10_000.0
        # Costs are booked on every fill: slippage moves the fill price against
        # the trader and the fee is charged on its notional. Position prices are
        # cost bases (entry includes the fee, exit is net of it), so PnL is net.
        price = raw_price * (1 + slip) if side == "buy" else raw_price * (1 - slip)

        position = await self._repo.get_open_replay_position(session.id)
        if side == "buy":
            size = _validated_replay_size(cmd.size)
            notional = size * price
            fee = notional * fee_rate
            if notional + fee > session.cash + 1e-9:
                raise ValidationError("insufficient cash for this order")
            basis = (notional + fee) / size
            if position is None:
                position = ReplayPosition(
                    id=str(uuid.uuid4()),
                    session_id=session.id,
                    tenant_id=session.tenant_id,
                    symbol=session.symbol,
                    size=size,
                    entry_price=basis,
                    entry_time_ms=time_ms,
                    status="open",
                )
                await self._repo.add_replay_position(position)
            else:
                total = position.size + size
                position.entry_price = (
                    position.entry_price * position.size + basis * size
                ) / total
                position.size = total
                await self._repo.update_replay_position(position)
            session.cash -= notional + fee
        else:
            if position is None:
                raise ValidationError("no open position to sell")
            size = position.size if cmd.size is None else _validated_replay_size(cmd.size)
            if size > position.size + 1e-9:
                raise ValidationError("sell size exceeds the open position")
            notional = size * price
            fee = notional * fee_rate
            net = notional - fee
            session.cash += net
            session.realized_pnl += net - size * position.entry_price
            if size >= position.size - 1e-9:
                position.exit_price = price * (1 - fee_rate)
                position.exit_time_ms = time_ms
                position.pnl = (position.exit_price - position.entry_price) * position.size
                position.status = "closed"
            else:
                position.size -= size
            await self._repo.update_replay_position(position)

        await self._repo.add_replay_fill(
            ReplayFill(
                id=str(uuid.uuid4()),
                session_id=session.id,
                position_id=position.id,
                tenant_id=session.tenant_id,
                side=side,
                price=price,
                raw_price=raw_price,
                size=size,
                notional=size * price,
                fee=fee,
                reason="entry" if side == "buy" else "exit",
                fill_time_ms=time_ms,
            )
        )
        session.last_price = raw_price
        session.last_time_ms = time_ms
        await self._repo.update_replay_session(session)
        await self._repo.commit()
        return session

    async def close_replay_session(self, cmd: CloseReplaySession) -> ReplaySession:
        """Exit any open position at ``price`` and stop accepting orders."""
        session = await self.get_replay_session(cmd.tenant_id, cmd.session_id)
        raw_price, time_ms = _validated_replay_mark(cmd.price, cmd.time_ms)
        if session.status != "active":
            raise ValidationError("replay session is closed")
        if time_ms < session.last_time_ms:
            raise ValidationError("order time precedes the replay clock")

        position = await self._repo.get_open_replay_position(session.id)
        if position is not None:
            fee_rate = (session.fee_bps or 0.0) / 10_000.0
            slip = (session.slippage_bps or 0.0) / 10_000.0
            price = raw_price * (1 - slip)
            notional = position.size * price
            fee = notional * fee_rate
            net = notional - fee
            session.cash += net
            pnl = net - position.size * position.entry_price
            session.realized_pnl += pnl
            position.exit_price = price * (1 - fee_rate)
            position.exit_time_ms = time_ms
            position.pnl = pnl
            position.status = "closed"
            await self._repo.update_replay_position(position)
            await self._repo.add_replay_fill(
                ReplayFill(
                    id=str(uuid.uuid4()),
                    session_id=session.id,
                    position_id=position.id,
                    tenant_id=session.tenant_id,
                    side="sell",
                    price=price,
                    raw_price=raw_price,
                    size=position.size,
                    notional=notional,
                    fee=fee,
                    reason="exit",
                    fill_time_ms=time_ms,
                )
            )
        session.status = "closed"
        session.last_price = raw_price
        session.last_time_ms = time_ms
        await self._repo.update_replay_session(session)
        await self._repo.commit()
        return session

    async def create_portfolio(self, cmd: CreatePortfolio) -> str:
        """Open a holdings book, returning the original id on a retried key."""
        existing = await self._repo.resource_for_key(cmd.tenant_id, cmd.idempotency_key)
        if existing is not None:
            return existing

        name = _validated_portfolio_name(cmd.name)
        await self._reject_duplicate_portfolio(cmd.tenant_id, name)
        portfolio = Portfolio(
            id=str(uuid.uuid4()), tenant_id=cmd.tenant_id, name=name
        )
        await self._repo.add_portfolio(portfolio)
        await self._repo.record_command(cmd.tenant_id, cmd.idempotency_key, portfolio.id)
        await self._repo.commit()
        return portfolio.id

    async def list_portfolios(self, tenant_id: str) -> list[Portfolio]:
        return await self._repo.list_portfolios(tenant_id)

    async def get_portfolio(self, tenant_id: str, portfolio_id: str) -> Portfolio:
        portfolio = await self._repo.get_portfolio(tenant_id, portfolio_id)
        if portfolio is None:
            raise NotFoundError("portfolio not found")
        return portfolio

    async def update_portfolio(self, cmd: UpdatePortfolio) -> Portfolio:
        portfolio = await self.get_portfolio(cmd.tenant_id, cmd.portfolio_id)
        name = _validated_portfolio_name(cmd.name)
        await self._reject_duplicate_portfolio(
            cmd.tenant_id, name, exclude_id=portfolio.id
        )
        portfolio.name = name
        await self._repo.commit()
        return portfolio

    async def delete_portfolio(self, tenant_id: str, portfolio_id: str) -> None:
        portfolio = await self.get_portfolio(tenant_id, portfolio_id)
        await self._repo.delete_portfolio(portfolio)
        await self._repo.commit()

    async def duplicate_portfolio(
        self, tenant_id: str, portfolio_id: str, idempotency_key: str
    ) -> str:
        existing = await self._repo.resource_for_key(tenant_id, idempotency_key)
        if existing is not None:
            return existing
        source = await self.get_portfolio(tenant_id, portfolio_id)
        positions = await self._repo.list_portfolio_positions(tenant_id, portfolio_id)
        name = _unique_copy_name(
            source.name,
            [p.name for p in await self._repo.list_portfolios(tenant_id)],
            max_length=128,
        )
        portfolio = Portfolio(id=str(uuid.uuid4()), tenant_id=tenant_id, name=name)
        await self._repo.add_portfolio(portfolio)
        for pos in positions:
            await self._repo.add_portfolio_position(
                PortfolioPosition(
                    id=str(uuid.uuid4()),
                    portfolio_id=portfolio.id,
                    tenant_id=tenant_id,
                    symbol=pos.symbol,
                    side=pos.side,
                    quantity=pos.quantity,
                    average_cost=pos.average_cost,
                    realized_pnl=pos.realized_pnl,
                    opened_at=pos.opened_at,
                    closed_at=pos.closed_at,
                )
            )
        await self._repo.record_command(tenant_id, idempotency_key, portfolio.id)
        await self._repo.commit()
        return portfolio.id

    async def _reject_duplicate_portfolio(
        self, tenant_id: str, name: str, exclude_id: str | None = None
    ) -> None:
        for portfolio in await self._repo.list_portfolios(tenant_id):
            if portfolio.name == name and portfolio.id != exclude_id:
                raise ValidationError("a portfolio with that name already exists")

    async def list_portfolio_positions(
        self, tenant_id: str, portfolio_id: str
    ) -> list[PortfolioPosition]:
        await self.get_portfolio(tenant_id, portfolio_id)
        return await self._repo.list_portfolio_positions(tenant_id, portfolio_id)

    async def clear_portfolio_positions(
        self, tenant_id: str, portfolio_id: str
    ) -> None:
        await self.get_portfolio(tenant_id, portfolio_id)
        await self._repo.clear_portfolio_positions(tenant_id, portfolio_id)
        await self._repo.commit()

    async def create_portfolio_snapshot(
        self,
        tenant_id: str,
        portfolio_id: str,
        idempotency_key: str,
        *,
        total_market_value: float,
        total_cost_basis: float,
        total_unrealized_pnl: float,
        as_of_ms: int,
    ) -> PortfolioSnapshot:
        existing = await self._repo.resource_for_key(tenant_id, idempotency_key)
        if existing is not None:
            snap = await self._repo.get_portfolio_snapshot(tenant_id, portfolio_id, existing)
            if snap is not None:
                return snap
            # fall through if somehow mismatched; create new record is unsafe so just return not found
        await self.get_portfolio(tenant_id, portfolio_id)
        snapshot = PortfolioSnapshot(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            portfolio_id=portfolio_id,
            total_market_value=total_market_value,
            total_cost_basis=total_cost_basis,
            total_unrealized_pnl=total_unrealized_pnl,
            as_of_ms=as_of_ms,
        )
        await self._repo.add_portfolio_snapshot(snapshot)
        await self._repo.record_command(tenant_id, idempotency_key, snapshot.id)
        await self._repo.commit()
        return snapshot

    async def list_portfolio_snapshots(
        self, tenant_id: str, portfolio_id: str, limit: int = 200
    ) -> list[PortfolioSnapshot]:
        await self.get_portfolio(tenant_id, portfolio_id)
        limit = max(1, min(limit, 1000))
        return await self._repo.list_portfolio_snapshots(tenant_id, portfolio_id, limit)

    async def delete_portfolio_snapshot(
        self, tenant_id: str, portfolio_id: str, snapshot_id: str
    ) -> None:
        await self.get_portfolio(tenant_id, portfolio_id)
        snapshot = await self._repo.get_portfolio_snapshot(
            tenant_id, portfolio_id, snapshot_id
        )
        if snapshot is None:
            raise NotFoundError("portfolio snapshot not found")
        await self._repo.delete_portfolio_snapshot(snapshot)
        await self._repo.commit()

    async def clear_portfolio_snapshots(self, tenant_id: str, portfolio_id: str) -> int:
        await self.get_portfolio(tenant_id, portfolio_id)
        snapshots = await self._repo.list_portfolio_snapshots(tenant_id, portfolio_id, 1000)
        for snap in snapshots:
            await self._repo.delete_portfolio_snapshot(snap)
        if snapshots:
            await self._repo.commit()
        return len(snapshots)

    async def get_portfolio_position(
        self, tenant_id: str, portfolio_id: str, position_id: str
    ) -> PortfolioPosition:
        position = await self._repo.get_portfolio_position(
            tenant_id, portfolio_id, position_id
        )
        if position is None:
            raise NotFoundError("position not found")
        return position

    async def add_portfolio_position(
        self, cmd: AddPortfolioPosition
    ) -> PortfolioPosition:
        """Enter a holding; an open position on the same side is averaged into."""
        await self.get_portfolio(cmd.tenant_id, cmd.portfolio_id)
        symbol, side, quantity, price = _validated_position_entry(
            cmd.symbol, cmd.side, cmd.quantity, cmd.price
        )

        existing = next(
            (
                position
                for position in await self._repo.list_portfolio_positions(
                    cmd.tenant_id, cmd.portfolio_id
                )
                if position.symbol == symbol
                and position.side == side
                and position.closed_at is None
            ),
            None,
        )
        if existing is not None:
            total = existing.quantity + quantity
            existing.average_cost = (
                existing.average_cost * existing.quantity + price * quantity
            ) / total
            existing.quantity = total
            await self._repo.update_portfolio_position(existing)
            position = existing
        else:
            position = PortfolioPosition(
                id=str(uuid.uuid4()),
                tenant_id=cmd.tenant_id,
                portfolio_id=cmd.portfolio_id,
                symbol=symbol,
                side=side,
                quantity=quantity,
                average_cost=price,
                realized_pnl=0.0,
            )
            await self._repo.add_portfolio_position(position)
        await self._repo.commit()

        await self._publisher.publish(
            events.portfolio_position_opened(
                cmd.tenant_id,
                cmd.portfolio_id,
                position.id,
                symbol,
                side,
                quantity,
                price,
            )
        )
        return position

    async def import_portfolio_positions(
        self, tenant_id: str, portfolio_id: str, items: list[dict[str, Any]]
    ) -> tuple[list[PortfolioPosition], int, int]:
        await self.get_portfolio(tenant_id, portfolio_id)
        if not items:
            raise ValidationError("positions must not be empty")
        if len(items) > 200:
            raise ValidationError("positions must not exceed 200")

        # Deduplicate by symbol+side (last wins) so an import is deterministic.
        deduped: dict[tuple[str, str], tuple[float, float]] = {}
        for raw in items:
            symbol, side, quantity, price = _validated_position_entry(
                str(raw.get("symbol", "")),
                str(raw.get("side", "")),
                float(raw.get("quantity", 0.0)),
                float(raw.get("average_cost", 0.0)),
            )
            deduped[(symbol, side)] = (quantity, price)

        existing_open = {
            (p.symbol.upper(), p.side): p
            for p in await self._repo.list_portfolio_positions(tenant_id, portfolio_id)
            if p.closed_at is None
        }
        created = 0
        updated = 0
        for (symbol, side), (quantity, price) in deduped.items():
            position = existing_open.get((symbol, side))
            if position is not None:
                position.quantity = quantity
                position.average_cost = price
                await self._repo.update_portfolio_position(position)
                updated += 1
            else:
                position = PortfolioPosition(
                    id=str(uuid.uuid4()),
                    tenant_id=tenant_id,
                    portfolio_id=portfolio_id,
                    symbol=symbol,
                    side=side,
                    quantity=quantity,
                    average_cost=price,
                    realized_pnl=0.0,
                )
                await self._repo.add_portfolio_position(position)
                existing_open[(symbol, side)] = position
                created += 1
        await self._repo.commit()
        positions = await self._repo.list_portfolio_positions(tenant_id, portfolio_id)
        return positions, created, updated

    async def update_portfolio_position(
        self, cmd: UpdatePortfolioPosition
    ) -> PortfolioPosition:
        """Reconcile a position with the broker record (absolute values)."""
        position = await self.get_portfolio_position(
            cmd.tenant_id, cmd.portfolio_id, cmd.position_id
        )
        if cmd.quantity < 0:
            raise ValidationError("quantity must not be negative")
        if cmd.average_cost < 0:
            raise ValidationError("average_cost must not be negative")

        position.quantity = cmd.quantity
        position.average_cost = cmd.average_cost
        position.closed_at = datetime.now(UTC) if cmd.quantity == 0 else None
        await self._repo.update_portfolio_position(position)
        await self._repo.commit()
        return position

    async def close_portfolio_position(
        self, cmd: ClosePortfolioPosition
    ) -> PortfolioPosition:
        """Close part or all of a position, realizing PnL against its cost."""
        position = await self.get_portfolio_position(
            cmd.tenant_id, cmd.portfolio_id, cmd.position_id
        )
        if cmd.quantity <= 0:
            raise ValidationError("quantity must be positive")
        if cmd.price <= 0:
            raise ValidationError("price must be positive")
        # Float quantities come from decimal user input, so allow a hair of
        # rounding slack before rejecting a full close.
        if cmd.quantity - position.quantity > 1e-9:
            raise ValidationError("close quantity exceeds the open position")

        if position.side == "long":
            realized = (cmd.price - position.average_cost) * cmd.quantity
        else:
            realized = (position.average_cost - cmd.price) * cmd.quantity
        position.quantity = max(position.quantity - cmd.quantity, 0.0)
        if position.quantity == 0:
            position.closed_at = datetime.now(UTC)
        position.realized_pnl += realized
        await self._repo.update_portfolio_position(position)
        await self._repo.commit()

        await self._publisher.publish(
            events.portfolio_position_closed(
                cmd.tenant_id,
                cmd.portfolio_id,
                position.id,
                position.symbol,
                position.side,
                cmd.quantity,
                cmd.price,
                realized,
            )
        )
        return position

    async def create_share_link(self, cmd: CreateShareLink) -> ShareLink:
        """Capture a snapshot behind a signed, revocable link."""
        existing = await self._repo.resource_for_key(cmd.tenant_id, cmd.idempotency_key)
        if existing is not None:
            link = await self._repo.get_tenant_share_link(cmd.tenant_id, existing)
            if link is not None:
                return link

        target_type = cmd.target_type.strip().lower()
        if target_type not in SHARE_TARGET_TYPES:
            raise ValidationError(
                "target_type must be one of: "
                + ", ".join(sorted(SHARE_TARGET_TYPES))
            )
        title = cmd.title.strip()
        if not title:
            raise ValidationError("title must not be empty")
        if len(title) > 128:
            raise ValidationError("title must be at most 128 characters")
        size = len(json.dumps(cmd.snapshot).encode())
        if size > MAX_SHARE_SNAPSHOT_BYTES:
            raise ValidationError(
                f"snapshot must be at most {MAX_SHARE_SNAPSHOT_BYTES} bytes"
            )

        expires_at = None
        if cmd.expires_in_days is not None:
            if not 1 <= cmd.expires_in_days <= 365:
                raise ValidationError("expires_in_days must be between 1 and 365")
            expires_at = datetime.now(UTC) + timedelta(days=cmd.expires_in_days)

        link = ShareLink(
            id=str(uuid.uuid4()),
            tenant_id=cmd.tenant_id,
            target_type=target_type,
            target_id=cmd.target_id or None,
            title=title,
            snapshot=cmd.snapshot,
            expires_at=expires_at,
        )
        await self._repo.add_share_link(link)
        await self._repo.record_command(cmd.tenant_id, cmd.idempotency_key, link.id)
        await self._repo.commit()
        return link

    async def list_share_links(self, tenant_id: str) -> list[ShareLink]:
        return await self._repo.list_share_links(tenant_id)

    async def revoke_share_link(self, tenant_id: str, share_id: str) -> None:
        link = await self._repo.get_tenant_share_link(tenant_id, share_id)
        if link is None:
            raise NotFoundError("share link not found")
        link.revoked_at = datetime.now(UTC)
        await self._repo.commit()

    async def resolve_public_share(self, share_id: str) -> ShareLink:
        """The snapshot a valid token names, hiding revoked and expired links.

        The token signature is verified by the caller; this only applies the
        row's own gates so an unknown, revoked, or expired id all read as 404.
        """
        link = await self._repo.get_share_link(share_id)
        if link is None or link.revoked_at is not None:
            raise NotFoundError("share link not found")
        if link.expires_at is not None and link.expires_at <= datetime.now(UTC):
            raise NotFoundError("share link not found")
        return link

    async def create_chart_workspace(self, cmd: CreateChartWorkspace) -> str:
        """Save a Market Data view, returning the original id on a retried key."""
        existing = await self._repo.resource_for_key(cmd.tenant_id, cmd.idempotency_key)
        if existing is not None:
            return existing

        name, symbol, interval, indicators = _validated_workspace(
            cmd.name, cmd.symbol, cmd.interval, cmd.indicators
        )
        await self._reject_duplicate_workspace(cmd.tenant_id, name)
        workspace = ChartWorkspace(
            id=str(uuid.uuid4()),
            tenant_id=cmd.tenant_id,
            name=name,
            symbol=symbol,
            interval=interval,
            indicators=indicators,
        )
        await self._repo.add_chart_workspace(workspace)
        await self._repo.record_command(cmd.tenant_id, cmd.idempotency_key, workspace.id)
        await self._repo.commit()
        return workspace.id

    async def list_chart_workspaces(self, tenant_id: str) -> list[ChartWorkspace]:
        return await self._repo.list_chart_workspaces(tenant_id)

    async def get_chart_workspace(
        self, tenant_id: str, workspace_id: str
    ) -> ChartWorkspace:
        workspace = await self._repo.get_chart_workspace(tenant_id, workspace_id)
        if workspace is None:
            raise NotFoundError("chart workspace not found")
        return workspace

    async def update_chart_workspace(self, cmd: UpdateChartWorkspace) -> ChartWorkspace:
        workspace = await self.get_chart_workspace(cmd.tenant_id, cmd.workspace_id)
        name, symbol, interval, indicators = _validated_workspace(
            cmd.name, cmd.symbol, cmd.interval, cmd.indicators
        )
        await self._reject_duplicate_workspace(
            cmd.tenant_id, name, exclude_id=workspace.id
        )
        workspace.name = name
        workspace.symbol = symbol
        workspace.interval = interval
        workspace.indicators = indicators
        await self._repo.update_chart_workspace(workspace)
        await self._repo.commit()
        return workspace

    async def rename_chart_workspace(self, cmd: RenameChartWorkspace) -> ChartWorkspace:
        workspace = await self.get_chart_workspace(cmd.tenant_id, cmd.workspace_id)
        name = cmd.name.strip()
        if not name:
            raise ValidationError("chart workspace name must not be empty")
        if len(name) > 64:
            raise ValidationError("chart workspace name is too long")
        await self._reject_duplicate_workspace(cmd.tenant_id, name, exclude_id=workspace.id)
        workspace.name = name
        await self._repo.update_chart_workspace(workspace)
        await self._repo.commit()
        return workspace

    async def duplicate_chart_workspace(
        self, tenant_id: str, workspace_id: str, idempotency_key: str
    ) -> str:
        existing = await self._repo.resource_for_key(tenant_id, idempotency_key)
        if existing is not None:
            return existing
        source = await self.get_chart_workspace(tenant_id, workspace_id)
        name = _unique_copy_name(
            source.name,
            [workspace.name for workspace in await self._repo.list_chart_workspaces(tenant_id)],
            max_length=64,
        )
        workspace = ChartWorkspace(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            name=name,
            symbol=source.symbol,
            interval=source.interval,
            indicators=list(source.indicators),
        )
        await self._repo.add_chart_workspace(workspace)
        await self._repo.record_command(tenant_id, idempotency_key, workspace.id)
        await self._repo.commit()
        return workspace.id

    async def delete_chart_workspace(self, tenant_id: str, workspace_id: str) -> None:
        workspace = await self.get_chart_workspace(tenant_id, workspace_id)
        await self._repo.delete_chart_workspace(workspace)
        await self._repo.commit()

    async def _reject_duplicate_workspace(
        self, tenant_id: str, name: str, exclude_id: str | None = None
    ) -> None:
        for workspace in await self._repo.list_chart_workspaces(tenant_id):
            if workspace.name == name and workspace.id != exclude_id:
                raise ValidationError("a workspace with that name already exists")

    async def create_dashboard_layout(self, cmd: CreateDashboardLayout) -> str:
        """Save a Dashboard view, returning the original id on a retried key."""
        existing = await self._repo.resource_for_key(cmd.tenant_id, cmd.idempotency_key)
        if existing is not None:
            return existing

        name, symbol, interval, widgets = _validated_dashboard_layout(
            cmd.name, cmd.symbol, cmd.interval, cmd.widgets
        )
        await self._reject_duplicate_dashboard_layout(cmd.tenant_id, name)
        layout = DashboardLayout(
            id=str(uuid.uuid4()),
            tenant_id=cmd.tenant_id,
            name=name,
            symbol=symbol,
            interval=interval,
            widgets=widgets,
        )
        await self._repo.add_dashboard_layout(layout)
        await self._repo.record_command(cmd.tenant_id, cmd.idempotency_key, layout.id)
        await self._repo.commit()
        return layout.id

    async def list_dashboard_layouts(self, tenant_id: str) -> list[DashboardLayout]:
        return await self._repo.list_dashboard_layouts(tenant_id)

    async def get_dashboard_layout(
        self, tenant_id: str, layout_id: str
    ) -> DashboardLayout:
        layout = await self._repo.get_dashboard_layout(tenant_id, layout_id)
        if layout is None:
            raise NotFoundError("dashboard layout not found")
        return layout

    async def update_dashboard_layout(self, cmd: UpdateDashboardLayout) -> DashboardLayout:
        layout = await self.get_dashboard_layout(cmd.tenant_id, cmd.layout_id)
        name, symbol, interval, widgets = _validated_dashboard_layout(
            cmd.name, cmd.symbol, cmd.interval, cmd.widgets
        )
        await self._reject_duplicate_dashboard_layout(
            cmd.tenant_id, name, exclude_id=layout.id
        )
        layout.name = name
        layout.symbol = symbol
        layout.interval = interval
        layout.widgets = widgets
        await self._repo.update_dashboard_layout(layout)
        await self._repo.commit()
        return layout

    async def delete_dashboard_layout(self, tenant_id: str, layout_id: str) -> None:
        layout = await self.get_dashboard_layout(tenant_id, layout_id)
        await self._repo.delete_dashboard_layout(layout)
        await self._repo.commit()

    async def duplicate_dashboard_layout(
        self, tenant_id: str, layout_id: str, idempotency_key: str
    ) -> str:
        existing = await self._repo.resource_for_key(tenant_id, idempotency_key)
        if existing is not None:
            return existing
        source = await self.get_dashboard_layout(tenant_id, layout_id)
        name = _unique_copy_name(
            source.name,
            [layout.name for layout in await self._repo.list_dashboard_layouts(tenant_id)],
            max_length=64,
        )
        layout = DashboardLayout(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            name=name,
            symbol=source.symbol,
            interval=source.interval,
            widgets=list(source.widgets),
        )
        await self._repo.add_dashboard_layout(layout)
        await self._repo.record_command(tenant_id, idempotency_key, layout.id)
        await self._repo.commit()
        return layout.id

    async def rename_dashboard_layout(
        self, cmd: RenameDashboardLayout
    ) -> DashboardLayout:
        layout = await self.get_dashboard_layout(cmd.tenant_id, cmd.layout_id)
        name = cmd.name.strip()
        if not name:
            raise ValidationError("dashboard layout name must not be empty")
        if len(name) > 64:
            raise ValidationError("dashboard layout name is too long")
        await self._reject_duplicate_dashboard_layout(
            cmd.tenant_id, name, exclude_id=layout.id
        )
        layout.name = name
        await self._repo.update_dashboard_layout(layout)
        await self._repo.commit()
        return layout

    async def _reject_duplicate_dashboard_layout(
        self, tenant_id: str, name: str, exclude_id: str | None = None
    ) -> None:
        for layout in await self._repo.list_dashboard_layouts(tenant_id):
            if layout.name == name and layout.id != exclude_id:
                raise ValidationError("a dashboard layout with that name already exists")

    async def create_chart_note(self, cmd: CreateChartNote) -> str:
        """Record a note at a candle anchor, returning the original id on retry."""
        existing = await self._repo.resource_for_key(cmd.tenant_id, cmd.idempotency_key)
        if existing is not None:
            return existing

        symbol, interval, open_time_ms, price, note, tag = _validated_note(
            cmd.symbol, cmd.interval, cmd.open_time_ms, cmd.price, cmd.note, cmd.tag
        )
        row = ChartNote(
            id=str(uuid.uuid4()),
            tenant_id=cmd.tenant_id,
            symbol=symbol,
            interval=interval,
            open_time_ms=open_time_ms,
            price=price,
            note=note,
            tag=tag,
        )
        await self._repo.add_chart_note(row)
        await self._repo.record_command(cmd.tenant_id, cmd.idempotency_key, row.id)
        await self._repo.commit()
        return row.id

    async def list_chart_notes(
        self,
        tenant_id: str,
        symbol: str | None = None,
        interval: str | None = None,
        tag: str | None = None,
    ) -> list[ChartNote]:
        """Notes for a tenant, optionally narrowed to one chart series/tag."""
        clean_symbol = symbol.strip().upper() if symbol and symbol.strip() else None
        if interval is not None and interval not in ALLOWED_INTERVALS:
            raise ValidationError(
                f"interval must be one of: {', '.join(sorted(ALLOWED_INTERVALS))}"
            )
        clean_tag = tag.strip() if tag and tag.strip() else None
        return await self._repo.list_chart_notes(tenant_id, clean_symbol, interval, clean_tag)

    async def get_chart_note(self, tenant_id: str, note_id: str) -> ChartNote:
        note = await self._repo.get_chart_note(tenant_id, note_id)
        if note is None:
            raise NotFoundError("chart note not found")
        return note

    async def update_chart_note(self, cmd: UpdateChartNote) -> ChartNote:
        note = await self.get_chart_note(cmd.tenant_id, cmd.note_id)
        text, tag = _validated_note_text(cmd.note, cmd.tag)
        note.note = text
        note.tag = tag
        await self._repo.update_chart_note(note)
        await self._repo.commit()
        return note

    async def delete_chart_note(self, tenant_id: str, note_id: str) -> None:
        note = await self.get_chart_note(tenant_id, note_id)
        await self._repo.delete_chart_note(note)
        await self._repo.commit()

    async def journal_insights(self, tenant_id: str) -> journal.JournalInsights:
        """Aggregate the tenant's chart notes into journal statistics.

        Reads through the same tenant-scoped note listing the API uses, so the
        insights can never include another tenant's notes. No schema change and
        no writes: this is a pure read folded by the domain module.
        """
        notes = await self._repo.list_chart_notes(tenant_id, None, None)
        return journal.build(notes)

    async def create_copilot_conversation(
        self, tenant_id: str, title: str = ""
    ) -> str:
        conversation = CopilotConversation(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            title=title.strip()[:128],
        )
        await self._repo.add_copilot_conversation(conversation)
        await self._repo.commit()
        return conversation.id

    async def list_copilot_conversations(
        self, tenant_id: str, limit: int = 50
    ) -> list[CopilotConversation]:
        return await self._repo.list_copilot_conversations(tenant_id, limit)

    async def get_copilot_conversation(
        self, tenant_id: str, conversation_id: str
    ) -> CopilotConversation:
        conversation = await self._repo.get_copilot_conversation(
            tenant_id, conversation_id
        )
        if conversation is None:
            raise NotFoundError("copilot conversation not found")
        return conversation

    async def append_copilot_message(
        self,
        tenant_id: str,
        conversation_id: str,
        role: str,
        content: str,
        tool: dict[str, object] | None = None,
    ) -> CopilotMessage:
        """Persist one turn, refusing to grow a conversation without bound."""
        await self.get_copilot_conversation(tenant_id, conversation_id)
        count = await self._repo.count_copilot_messages(tenant_id, conversation_id)
        if count >= copilot.MAX_CONVERSATION_MESSAGES:
            raise ValidationError("conversation is full; start a new one")

        message = CopilotMessage(
            id=str(uuid.uuid4()),
            conversation_id=conversation_id,
            tenant_id=tenant_id,
            role=role,
            content=content,
            tool=tool,
        )
        await self._repo.add_copilot_message(message)
        await self._repo.commit()
        return message

    async def list_copilot_messages(
        self, tenant_id: str, conversation_id: str, limit: int = 200
    ) -> list[CopilotMessage]:
        await self.get_copilot_conversation(tenant_id, conversation_id)
        return await self._repo.list_copilot_messages(
            tenant_id, conversation_id, limit
        )

    async def add_copilot_draft(
        self, tenant_id: str, conversation_id: str, call: copilot.ToolCall
    ) -> CopilotDraft:
        """Persist a write proposal; the model itself never performs the write."""
        await self.get_copilot_conversation(tenant_id, conversation_id)
        payload = copilot.draft_payload(call)
        if payload is None:
            raise ValidationError("draft is missing required fields")
        draft = CopilotDraft(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            kind=call.tool,
            payload=payload,
            status="pending",
        )
        await self._repo.add_copilot_draft(draft)
        await self._repo.commit()
        return draft

    async def list_copilot_drafts(
        self, tenant_id: str, conversation_id: str
    ) -> list[CopilotDraft]:
        await self.get_copilot_conversation(tenant_id, conversation_id)
        return await self._repo.list_copilot_drafts(tenant_id, conversation_id)

    async def get_copilot_draft(
        self, tenant_id: str, draft_id: str
    ) -> CopilotDraft:
        draft = await self._repo.get_copilot_draft(tenant_id, draft_id)
        if draft is None:
            raise NotFoundError("copilot draft not found")
        return draft

    async def confirm_copilot_draft(
        self, tenant_id: str, draft_id: str, conversation_id: str | None = None
    ) -> dict[str, object]:
        """Execute a pending draft through the ordinary command use case.

        The status check makes confirmation single-shot: a second click cannot
        repeat the write, and a cancelled draft can never run. When the route
        supplies a conversation id, a draft from another thread is a 404.
        """
        draft = await self.get_copilot_draft(tenant_id, draft_id)
        if conversation_id is not None and draft.conversation_id != conversation_id:
            raise NotFoundError("copilot draft not found")
        if draft.status != "pending":
            raise ValidationError("draft is already resolved")
        resource_id = await self._apply_copilot_draft(draft)
        draft.status = "confirmed"
        await self._repo.update_copilot_draft(draft)
        await self._repo.commit()
        return {
            "draft_id": draft.id,
            "kind": draft.kind,
            "status": draft.status,
            "resource_id": resource_id,
        }

    async def _apply_copilot_draft(self, draft: CopilotDraft) -> str:
        payload = draft.payload or {}
        if draft.kind == "draft_watchlist_item":
            watchlist = await self.get_watchlist(
                draft.tenant_id, str(payload.get("watchlist_id", ""))
            )
            symbol = str(payload.get("symbol", "")).upper()
            if not symbol:
                raise ValidationError("draft is missing a symbol")
            if symbol not in watchlist.symbols:
                await self.update_watchlist(
                    UpdateWatchlist(
                        tenant_id=draft.tenant_id,
                        watchlist_id=watchlist.id,
                        name=watchlist.name,
                        symbols=[*watchlist.symbols, symbol],
                    )
                )
            return watchlist.id
        if draft.kind == "draft_alert_rule":
            threshold = payload.get("threshold")
            if threshold is None:
                raise ValidationError("draft is missing a threshold")
            return await self.create_alert_rule(
                CreateAlertRule(
                    tenant_id=draft.tenant_id,
                    # The draft id is the idempotency key, so a retried confirm
                    # can never create a second rule.
                    idempotency_key=f"copilot-draft-{draft.id}",
                    symbol=str(payload.get("symbol") or ""),
                    comparator=str(payload.get("comparator") or ""),
                    threshold=float(threshold),
                    interval=str(payload.get("interval") or "1m"),
                )
            )
        raise ValidationError("unknown draft kind")

    async def cancel_copilot_draft(
        self, tenant_id: str, draft_id: str, conversation_id: str | None = None
    ) -> CopilotDraft:
        draft = await self.get_copilot_draft(tenant_id, draft_id)
        if conversation_id is not None and draft.conversation_id != conversation_id:
            raise NotFoundError("copilot draft not found")
        if draft.status != "pending":
            raise ValidationError("draft is already resolved")
        draft.status = "cancelled"
        await self._repo.update_copilot_draft(draft)
        await self._repo.commit()
        return draft

    async def check_llm_budget(
        self,
        tenant_id: str,
        *,
        projected_tokens: int,
        projected_cost_usd: float,
        token_limit: int,
        cost_limit_usd: float,
    ) -> None:
        """Refuse a call that would push the tenant past today's budget.

        The ledger is read per tenant and UTC day; a zero limit disables that
        cap. The projection is the prompt plus the provider's output cap, so an
        over-limit call is rejected before any money is spent.
        """
        usage = await self._repo.get_llm_usage(tenant_id, datetime.now(UTC).date())
        used_tokens = usage.tokens if usage else 0
        used_cost = usage.cost_usd if usage else 0.0
        if token_limit > 0 and used_tokens + projected_tokens > token_limit:
            raise RateLimitedError("daily copilot token budget exhausted")
        if cost_limit_usd > 0 and used_cost + projected_cost_usd > cost_limit_usd:
            raise RateLimitedError("daily copilot cost budget exhausted")

    async def record_llm_usage(
        self, tenant_id: str, *, tokens: int, cost_usd: float
    ) -> None:
        """Accumulate one call into the tenant's daily ledger row."""
        today = datetime.now(UTC).date()
        usage = await self._repo.get_llm_usage(tenant_id, today)
        if usage is None:
            usage = LlmUsage(tenant_id=tenant_id, day=today, tokens=0, cost_usd=0.0)
        usage.tokens += tokens
        usage.cost_usd = round(usage.cost_usd + cost_usd, 6)
        await self._repo.save_llm_usage(usage)
        await self._repo.commit()

    async def copilot_usage(
        self,
        tenant_id: str,
        days: int = usage.DEFAULT_DAYS,
        *,
        token_limit: int = 0,
        cost_limit_usd: float = 0.0,
        today: date | None = None,
    ) -> usage.UsageReport:
        """Read the tenant's bounded daily LLM usage series and budget state."""
        if not isinstance(days, int) or isinstance(days, bool):
            raise ValidationError("days must be an integer")
        if days < usage.MIN_DAYS or days > usage.MAX_DAYS:
            raise ValidationError(
                f"days must be between {usage.MIN_DAYS} and {usage.MAX_DAYS}"
            )
        current_day = today or datetime.now(UTC).date()
        start_day = usage.window_start(days, current_day)
        rows = await self._repo.list_llm_usage(tenant_id, start_day, current_day)
        return usage.build(
            rows,
            days=days,
            today=current_day,
            token_limit=token_limit,
            cost_limit_usd=cost_limit_usd,
        )


@dataclass(frozen=True)
class _RuleParams:
    symbol: str
    comparator: str
    threshold: float
    interval: str
    window_seconds: int | None
    cooldown_seconds: int
    symbol_b: str | None
    expression: dict[str, object] | None


def _validated_rule_params(cmd: CreateAlertRule) -> _RuleParams:
    """Validate a flat or composite rule and derive the flat rule columns.

    A composite rule keeps ``symbol``/``comparator``/``threshold`` populated
    from its first condition so listings, cooldowns, and single-series readers
    keep working; the full tree is what the engine evaluates.
    """
    if cmd.interval not in ALLOWED_INTERVALS:
        raise ValidationError(
            f"interval must be one of: {', '.join(sorted(ALLOWED_INTERVALS))}"
        )
    if cmd.cooldown_seconds <= 0:
        raise ValidationError("cooldown_seconds must be positive")

    if cmd.expression is not None:
        if (
            cmd.symbol is not None
            or cmd.comparator is not None
            or cmd.threshold is not None
            or cmd.symbol_b is not None
            or cmd.window_seconds is not None
        ):
            raise ValidationError(
                "a composite rule derives symbol, comparator, threshold, "
                "window_seconds and symbol_b from its conditions"
            )
        try:
            expression = canonical_expression(cmd.expression)
            primary = primary_condition(expression)
            symbols = expression_symbols(expression)
        except ExpressionError as exc:
            raise ValidationError(str(exc)) from exc
        # Every symbol in a composite rule is read from the same tenant and
        # interval, so the cost limit also bounds how many series one candle
        # event may touch.
        for symbol in symbols:
            if not symbol.strip():
                raise ValidationError("expression symbols must not be empty")
        return _RuleParams(
            symbol=primary["symbol"],
            comparator=primary["comparator"],
            threshold=primary["threshold"],
            interval=cmd.interval,
            window_seconds=primary["window_seconds"],
            cooldown_seconds=cmd.cooldown_seconds,
            symbol_b=primary["symbol_b"],
            expression=expression,
        )

    comparator = cmd.comparator or ""
    threshold = cmd.threshold if cmd.threshold is not None else 0.0
    try:
        validate_rule_params(comparator, cmd.window_seconds, threshold)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    symbol = (cmd.symbol or "").strip().upper()
    if not symbol:
        raise ValidationError("symbol must not be empty")
    symbol_b = (cmd.symbol_b or "").strip().upper() or None
    if spread_pair_required(comparator):
        if symbol_b is None:
            raise ValidationError(f"{comparator} requires symbol_b")
        if symbol_b == symbol:
            raise ValidationError("symbol_b must differ from symbol")
    elif symbol_b is not None:
        raise ValidationError(
            f"{comparator} compares one series and does not take symbol_b"
        )

    return _RuleParams(
        symbol=symbol,
        comparator=comparator,
        threshold=threshold,
        interval=cmd.interval,
        window_seconds=cmd.window_seconds,
        cooldown_seconds=cmd.cooldown_seconds,
        symbol_b=symbol_b,
        expression=None,
    )


# One workspace may list this many indicator series; the Market Data page
# supports fewer, so the cap bounds the stored document without limiting use.
MAX_WORKSPACE_INDICATORS = 20


def _validated_workspace(
    name: str, symbol: str, interval: str, indicators: list[str]
) -> tuple[str, str, str, list[str]]:
    """Normalize and bound a saved view before it is stored.

    Indicators are trimmed, de-duplicated in order, and capped; the list is
    client configuration, so an unknown series key is kept rather than
    rejected (the page simply has nothing to draw for it).
    """
    clean_name = name.strip()
    if not clean_name:
        raise ValidationError("workspace name must not be empty")
    if len(clean_name) > 64:
        raise ValidationError("workspace name must be at most 64 characters")
    clean_symbol = symbol.strip().upper()
    if not clean_symbol:
        raise ValidationError("symbol is required")
    if len(clean_symbol) > 32:
        raise ValidationError("symbol must be at most 32 characters")
    if interval not in ALLOWED_INTERVALS:
        raise ValidationError(
            f"interval must be one of: {', '.join(sorted(ALLOWED_INTERVALS))}"
        )

    cleaned: list[str] = []
    for indicator in indicators:
        key = indicator.strip()
        if not key:
            raise ValidationError("indicator names must not be empty")
        if len(key) > 32:
            raise ValidationError("indicator names must be at most 32 characters")
        if key not in cleaned:
            cleaned.append(key)
    if len(cleaned) > MAX_WORKSPACE_INDICATORS:
        raise ValidationError(
            f"at most {MAX_WORKSPACE_INDICATORS} indicators per workspace"
        )
    return clean_name, clean_symbol, interval, cleaned


DASHBOARD_WIDGETS = {
    "stats",
    "latest_candle",
    "recent_trigger",
    "top_movers",
    "watchlist",
}
MAX_DASHBOARD_WIDGETS = 10


def _unique_copy_name(source: str, existing: list[str], *, max_length: int) -> str:
    base = f"Copy of {source}".strip()
    if len(base) > max_length:
        base = base[:max_length].rstrip()
    if not base:
        base = "Copy"
    candidate = base
    suffix = 2
    existing_set = set(existing)
    while candidate in existing_set:
        tail = f" ({suffix})"
        trimmed = base[: max_length - len(tail)].rstrip()
        candidate = f"{trimmed}{tail}"
        suffix += 1
    return candidate


def _validated_dashboard_layout(
    name: str, symbol: str, interval: str, widgets: list[str]
) -> tuple[str, str, str, list[str]]:
    clean_name = name.strip()
    if not clean_name:
        raise ValidationError("dashboard layout name must not be empty")
    if len(clean_name) > 64:
        raise ValidationError("dashboard layout name must be at most 64 characters")
    clean_symbol = symbol.strip().upper()
    if not clean_symbol:
        raise ValidationError("symbol is required")
    if len(clean_symbol) > 32:
        raise ValidationError("symbol must be at most 32 characters")
    if interval not in ALLOWED_INTERVALS:
        raise ValidationError(
            f"interval must be one of: {', '.join(sorted(ALLOWED_INTERVALS))}"
        )
    cleaned: list[str] = []
    for widget in widgets:
        key = widget.strip().lower()
        if not key:
            raise ValidationError("widget names must not be empty")
        if key not in DASHBOARD_WIDGETS:
            raise ValidationError(
                "widget must be one of: " + ", ".join(sorted(DASHBOARD_WIDGETS))
            )
        if key not in cleaned:
            cleaned.append(key)
    if not cleaned:
        cleaned = sorted(DASHBOARD_WIDGETS)
    if len(cleaned) > MAX_DASHBOARD_WIDGETS:
        raise ValidationError(f"at most {MAX_DASHBOARD_WIDGETS} widgets per layout")
    return clean_name, clean_symbol, interval, cleaned


# A note is a short journal entry, not a document; the bound keeps one row
# small enough to return with a whole chart series.
MAX_NOTE_LENGTH = 1000
MAX_NOTE_TAG_LENGTH = 32


def _validated_note(
    symbol: str,
    interval: str,
    open_time_ms: int,
    price: float,
    note: str,
    tag: str,
) -> tuple[str, str, int, float, str, str]:
    """Normalize a note and its anchor before it is stored."""
    clean_symbol = symbol.strip().upper()
    if not clean_symbol:
        raise ValidationError("symbol is required")
    if len(clean_symbol) > 32:
        raise ValidationError("symbol must be at most 32 characters")
    if interval not in ALLOWED_INTERVALS:
        raise ValidationError(
            f"interval must be one of: {', '.join(sorted(ALLOWED_INTERVALS))}"
        )
    if open_time_ms < 0:
        raise ValidationError("open_time_ms must not be negative")
    if price < 0:
        raise ValidationError("price must not be negative")
    text, clean_tag = _validated_note_text(note, tag)
    return clean_symbol, interval, open_time_ms, price, text, clean_tag


def _validated_note_text(note: str, tag: str) -> tuple[str, str]:
    text = note.strip()
    if not text:
        raise ValidationError("note must not be empty")
    if len(text) > MAX_NOTE_LENGTH:
        raise ValidationError(f"note must be at most {MAX_NOTE_LENGTH} characters")
    clean_tag = tag.strip().lower()
    if len(clean_tag) > MAX_NOTE_TAG_LENGTH:
        raise ValidationError(
            f"tag must be at most {MAX_NOTE_TAG_LENGTH} characters"
        )
    return text, clean_tag


# A portfolio name is a short label shown in lists and selects.
MAX_PORTFOLIO_NAME_LENGTH = 128
POSITION_SIDES = {"long", "short"}

# A share snapshot is one rendered view, not a data export; the bound keeps a
# public response small and the stored document cheap to serve.
MAX_SHARE_SNAPSHOT_BYTES = 65_536
SHARE_TARGET_TYPES = {"watchlist", "chart", "strategy", "portfolio"}


def _validated_portfolio_name(name: str) -> str:
    clean = name.strip()
    if not clean:
        raise ValidationError("portfolio name must not be empty")
    if len(clean) > MAX_PORTFOLIO_NAME_LENGTH:
        raise ValidationError(
            f"portfolio name must be at most {MAX_PORTFOLIO_NAME_LENGTH} characters"
        )
    return clean


def _validated_position_entry(
    symbol: str, side: str, quantity: float, price: float
) -> tuple[str, str, float, float]:
    """Normalize one entry before it is averaged into a holding."""
    clean_symbol = symbol.strip().upper()
    if not clean_symbol:
        raise ValidationError("symbol is required")
    if len(clean_symbol) > 32:
        raise ValidationError("symbol must be at most 32 characters")
    clean_side = side.strip().lower()
    if clean_side not in POSITION_SIDES:
        raise ValidationError("side must be long or short")
    if quantity <= 0:
        raise ValidationError("quantity must be positive")
    if price <= 0:
        raise ValidationError("price must be positive")
    return clean_symbol, clean_side, quantity, price


# A practice account starts with a bounded amount of virtual equity.
MAX_REPLAY_EQUITY = 1_000_000_000.0
REPLAY_SIDES = {"buy", "sell"}


def _validated_replay_session(
    symbol: str, interval: str, initial_equity: float
) -> tuple[str, str, float]:
    """Normalize a practice session before it is stored."""
    clean_symbol = symbol.strip().upper()
    if not clean_symbol:
        raise ValidationError("symbol is required")
    if len(clean_symbol) > 32:
        raise ValidationError("symbol must be at most 32 characters")
    if interval not in ALLOWED_INTERVALS:
        raise ValidationError(
            f"interval must be one of: {', '.join(sorted(ALLOWED_INTERVALS))}"
        )
    if not 0 < initial_equity <= MAX_REPLAY_EQUITY:
        raise ValidationError(
            f"initial_equity must be positive and at most {MAX_REPLAY_EQUITY:g}"
        )
    return clean_symbol, interval, initial_equity


def _validated_replay_order(
    side: str, price: float, time_ms: int
) -> tuple[str, float, int]:
    clean_side = side.strip().lower()
    if clean_side not in REPLAY_SIDES:
        raise ValidationError("side must be buy or sell")
    clean_price, clean_time = _validated_replay_mark(price, time_ms)
    return clean_side, clean_price, clean_time


def _validated_replay_mark(price: float, time_ms: int) -> tuple[float, int]:
    if price <= 0:
        raise ValidationError("price must be positive")
    if time_ms < 0:
        raise ValidationError("time_ms must not be negative")
    return price, time_ms


def _validated_replay_size(size: float | None) -> float:
    if size is None or size <= 0:
        raise ValidationError("size must be positive")
    return size


MAX_COST_BPS = 1_000.0


def _validated_cost_bps(name: str, value: float) -> float:
    """Bound a fee or slippage rate; 1,000 bps (10%) is the sanity ceiling."""
    if value < 0 or value > MAX_COST_BPS:
        raise ValidationError(f"{name} must be between 0 and {MAX_COST_BPS:g}")
    return value
