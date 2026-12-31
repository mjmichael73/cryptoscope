from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from typing import Any

from cryptoscope_shared.comparators import (
    BOOK_IMBALANCE_COMPARATORS,
    FUNDING_COMPARATORS,
    LARGE_PRINT_COMPARATORS,
    LIQUIDATION_COMPARATORS,
    Comparator,
)
from cryptoscope_shared.events import (
    ALERT_RULE_DELETED,
    CANDLE_UPDATED,
    DEPTH_UPDATED,
    LARGE_PRINT_UPDATED,
    LIQUIDATION_UPDATED,
    DomainEvent,
)
from cryptoscope_shared.expressions import expression_symbols
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.derivatives import DerivativeSample, evaluate_funding
from app.domain.evaluation import (
    evaluate,
    evaluate_expression,
    evaluate_spread,
    spread_symbols,
)
from app.domain.imbalance import evaluate_imbalance
from app.domain.large_prints import evaluate_large_print
from app.domain.liquidations import evaluate_liquidation
from app.domain.models import AlertRule, AlertRuleStatus
from app.infra.db import AlertRuleModel, AlertTriggerModel
from app.infra.history import PriceHistory
from app.infra.history_store import record_close
from app.infra.imbalance_history import ImbalanceHistory
from app.infra.imbalance_store import record_imbalance
from app.infra.large_print_history import LargePrintHistory
from app.infra.large_print_store import record_large_print
from app.infra.liquidation_history import LiquidationHistory
from app.infra.liquidation_store import record_liquidation
from app.infra.notification_store import enqueue_for_trigger
from app.infra.notify import NotificationDispatcher
from app.infra.paper_store import PaperTrader


class AlertEngine:
    """Consumes domain events, evaluates rules, and fires triggers.

    Rules live in the shared ``alert_rules`` table (owned by the command
    service's migrations); the engine reads them directly and evaluates each
    rule only against candles of the rule's own interval. A per-rule cooldown
    read from the triggers table keeps sustained conditions from becoming
    notification storms.
    """

    def __init__(
        self,
        consumer: Any,
        producer: Any,
        alerts_topic: str,
        session_factory: async_sessionmaker[AsyncSession],
        logger: Any,
        dispatcher: NotificationDispatcher | None = None,
        history: PriceHistory | None = None,
        liquidations: LiquidationHistory | None = None,
        imbalances: ImbalanceHistory | None = None,
        large_prints: LargePrintHistory | None = None,
        paper_trader: PaperTrader | None = None,
    ):
        self._consumer = consumer
        self._producer = producer
        self._alerts_topic = alerts_topic
        self._session_factory = session_factory
        self._logger = logger
        self._dispatcher = dispatcher or NotificationDispatcher()
        self._history = history or PriceHistory()
        self._liquidations = liquidations or LiquidationHistory()
        self._imbalances = imbalances or ImbalanceHistory()
        self._large_prints = large_prints or LargePrintHistory()
        self._paper_trader = paper_trader

    async def run(self) -> None:
        self._logger.info("alert engine starting")
        async for key, payload in self._consumer.messages():
            try:
                await self._process(payload)
            except Exception:
                self._logger.exception("failed to process message, skipping")

    async def _process(self, payload: dict[str, Any]) -> None:
        event = DomainEvent(
            event_type=payload.get("event_type", ""),
            aggregate_id=payload.get("aggregate_id", ""),
            tenant_id=payload.get("tenant_id", ""),
            data=payload.get("data", {}),
            timestamp=payload.get("timestamp", 0),
        )

        if event.event_type == CANDLE_UPDATED:
            await self._evaluate_candle_event(event)
        elif event.event_type == LIQUIDATION_UPDATED:
            await self._evaluate_liquidation_event(event)
        elif event.event_type == DEPTH_UPDATED:
            await self._evaluate_depth_event(event)
        elif event.event_type == LARGE_PRINT_UPDATED:
            await self._evaluate_large_print_event(event)
        elif event.event_type == ALERT_RULE_DELETED:
            await self._mark_rule_deleted(event)
        elif event.event_type in ("watchlist_created", "alert_rule_created"):
            self._logger.info(
                "domain event received",
                event_type=event.event_type,
                tenant_id=event.tenant_id,
            )
        else:
            self._logger.debug("ignoring unknown event type", event_type=event.event_type)

    async def _mark_rule_deleted(self, event: DomainEvent) -> None:
        """Mark a deleted rule as ``deleted`` in the shared rules table.

        The command service already soft-deletes the row before publishing;
        this handler is a defensive consistency measure so a replayed or
        delayed event still disables the rule (e.g. after an outage).
        """
        rule_id = event.aggregate_id or str(event.data.get("id", ""))
        if not rule_id:
            self._logger.warning("alert_rule_deleted without rule id")
            return
        async with self._session_factory() as session:
            await session.execute(
                update(AlertRuleModel)
                .where(AlertRuleModel.id == rule_id)
                .values(status=AlertRuleStatus.DELETED.value)
            )
            await session.commit()
        self._logger.info(
            "alert rule marked deleted",
            rule_id=rule_id,
            tenant_id=event.tenant_id,
        )

    async def _evaluate_candle_event(self, event: DomainEvent) -> None:
        symbol = event.data.get("symbol", "")
        if not symbol:
            return
        interval = event.data.get("interval", "1m")
        open_time_ms = int(event.data.get("open_time_ms") or event.data.get("timestamp") or 0)
        close = float(event.data.get("close", 0.0))
        high = float(event.data.get("high", close) or close)
        low = float(event.data.get("low", close) or close)
        buy_volume = float(event.data.get("buy_volume", 0.0) or 0.0)
        volume = float(event.data.get("volume", 0.0) or 0.0)
        tenant_id = event.tenant_id

        self._history.append(
            tenant_id, symbol, interval, open_time_ms, close, buy_volume, volume
        )
        # Persist the close so a restart does not empty the comparator windows.
        # History is an evaluation aid, not the alert itself: a database error
        # must not stop rule evaluation for the event that just arrived.
        if tenant_id:
            try:
                await record_close(
                    self._session_factory,
                    tenant_id=tenant_id,
                    symbol=symbol,
                    interval=interval,
                    open_time_ms=open_time_ms,
                    close=close,
                    maxlen=self._history.maxlen,
                )
            except Exception:
                self._logger.exception(
                    "failed to persist price history",
                    symbol=symbol,
                    interval=interval,
                )

        # Paper portfolios are independent of alert rules: a failure there
        # must not stop rule evaluation for the same candle.
        if self._paper_trader is not None and tenant_id:
            try:
                await self._paper_trader.on_candle(
                    tenant_id, symbol, interval, open_time_ms, close, high, low
                )
            except Exception:
                self._logger.exception(
                    "paper trading step failed",
                    symbol=symbol,
                    interval=interval,
                )

        closes = self._history.closes(tenant_id, symbol, interval)

        rules = await self._fetch_active_rules(tenant_id, interval)
        for rule in rules:
            if rule.status != AlertRuleStatus.ACTIVE:
                continue
            if self._is_snoozed(rule):
                continue
            if rule.interval != interval:
                continue

            if rule.expression is not None:
                # A composite rule is evaluated when any series it reads gets a
                # new candle, so a condition on ETH can still fire while BTC is
                # the series that ticked. Cooldown is per rule, so re-evaluating
                # on both legs cannot double-notify.
                symbols = set(expression_symbols(rule.expression))
                if symbol not in symbols:
                    continue
                if await self._cooldown_active(rule):
                    self._log_cooldown(rule)
                    continue
                # Spread legs read the full retained baseline; every other
                # condition keeps the evaluation slice it has always read.
                baseline_symbols = spread_symbols(rule.expression)
                series = {
                    name: self._history.closes(
                        tenant_id, name, interval, full=name in baseline_symbols
                    )
                    for name in symbols
                }
                bars = {
                    name: self._history.bars(
                        tenant_id, name, interval, full=name in baseline_symbols
                    )
                    for name in symbols
                }
                result = evaluate_expression(rule.expression, series, bars)
                if result.triggered:
                    await self._fire_trigger(
                        rule,
                        result.value,
                        tenant_id,
                        matched_symbol=result.symbol,
                        candle=(open_time_ms, close),
                    )
                continue

            if rule.symbol != symbol:
                continue
            if await self._cooldown_active(rule):
                self._log_cooldown(rule)
                continue
            if rule.symbol_b:
                closes_b = self._history.closes(
                    tenant_id, rule.symbol_b, interval, full=True
                )
                closes_a = self._history.closes(tenant_id, symbol, interval, full=True)
                # Only compare candles both venues have. If the quote leg has
                # not produced the same candle yet, wait for the next update
                # instead of comparing a stale price.
                if not closes_b or closes_b[-1][0] != closes_a[-1][0]:
                    self._logger.debug(
                        "spread legs are not aligned",
                        rule_id=rule.id,
                        symbol=rule.symbol,
                        symbol_b=rule.symbol_b,
                    )
                    continue
                triggered, current_value = evaluate_spread(
                    rule.comparator.value, rule.threshold, closes_a, closes_b
                )
            else:
                flat_bars = self._history.bars(tenant_id, symbol, interval)
                triggered, current_value = evaluate(
                    rule.comparator.value,
                    rule.threshold,
                    rule.window_seconds,
                    closes,
                    flat_bars,
                )
            if triggered:
                await self._fire_trigger(
                    rule, current_value, tenant_id, candle=(open_time_ms, close)
                )

    async def _evaluate_liquidation_event(self, event: DomainEvent) -> None:
        """Fold one forced order into history and evaluate liquidation rules.

        Liquidation rules are not driven by candle events, so they are matched
        by symbol and comparator across tenants like funding rules: the
        forced-order feed is market-wide, and each tenant's rule evaluates the
        same window while its trigger is written under its own tenant. The
        event carries no candle, so a rule's paper action does not run here.
        """
        symbol = str(event.data.get("symbol", ""))
        side = str(event.data.get("side", ""))
        ts_ms = int(event.data.get("ts_millis") or event.timestamp or 0)
        price = float(event.data.get("price", 0.0) or 0.0)
        size = float(event.data.get("size", 0.0) or 0.0)
        tenant_id = event.tenant_id
        if (
            not symbol
            or side not in ("long", "short")
            or ts_ms <= 0
            or price <= 0
            or size <= 0
        ):
            return

        self._liquidations.append(tenant_id, symbol, ts_ms, side, price, size)
        # Persist so a restart keeps the window; a database error must not
        # stop evaluation for the event that just arrived.
        if tenant_id:
            try:
                await record_liquidation(
                    self._session_factory,
                    tenant_id=tenant_id,
                    symbol=symbol,
                    ts_ms=ts_ms,
                    side=side,
                    price=price,
                    size=size,
                    maxlen=self._liquidations.maxlen,
                )
            except Exception:
                self._logger.exception(
                    "failed to persist liquidation", symbol=symbol
                )

        points = self._liquidations.points(tenant_id, symbol)
        for rule in await self._fetch_liquidation_rules(symbol):
            if self._is_snoozed(rule):
                continue
            if await self._cooldown_active(rule):
                self._log_cooldown(rule)
                continue
            triggered, current_value = evaluate_liquidation(
                rule.comparator.value,
                rule.threshold,
                rule.window_seconds or 0,
                points,
                ts_ms,
            )
            if triggered:
                await self._fire_trigger(rule, current_value, rule.tenant_id)

    async def _fetch_liquidation_rules(self, symbol: str) -> list[AlertRule]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(AlertRuleModel).where(
                    AlertRuleModel.symbol == symbol,
                    AlertRuleModel.comparator.in_(sorted(LIQUIDATION_COMPARATORS)),
                    AlertRuleModel.status == "active",
                )
            )
            return [self._to_rule(m) for m in result.scalars().all()]

    async def _evaluate_large_print_event(self, event: DomainEvent) -> None:
        """Fold one large print into history and evaluate large-print rules.

        Large-print rules are matched by symbol and comparator across tenants
        like liquidation rules: the trade feed is market-wide, and each
        tenant's rule evaluates the same window while its trigger is written
        under its own tenant. The event carries no candle, so a rule's paper
        action does not run here.
        """
        symbol = str(event.data.get("symbol", ""))
        ts_ms = int(event.data.get("ts_millis") or event.timestamp or 0)
        price = float(event.data.get("price", 0.0) or 0.0)
        size = float(event.data.get("size", 0.0) or 0.0)
        buy = bool(event.data.get("buy", False))
        tenant_id = event.tenant_id
        if not symbol or ts_ms <= 0 or price <= 0 or size <= 0:
            return

        self._large_prints.append(tenant_id, symbol, ts_ms, buy, price, size)
        # Persist so a restart keeps the window; a database error must not
        # stop evaluation for the event that just arrived.
        if tenant_id:
            try:
                await record_large_print(
                    self._session_factory,
                    tenant_id=tenant_id,
                    symbol=symbol,
                    ts_ms=ts_ms,
                    buy=buy,
                    price=price,
                    size=size,
                    maxlen=self._large_prints.maxlen,
                )
            except Exception:
                self._logger.exception("failed to persist large print", symbol=symbol)

        points = self._large_prints.points(tenant_id, symbol)
        for rule in await self._fetch_large_print_rules(symbol):
            if self._is_snoozed(rule):
                continue
            if await self._cooldown_active(rule):
                self._log_cooldown(rule)
                continue
            triggered, current_value = evaluate_large_print(
                rule.comparator.value,
                rule.threshold,
                rule.window_seconds or 0,
                points,
                ts_ms,
            )
            if triggered:
                await self._fire_trigger(rule, current_value, rule.tenant_id)

    async def _fetch_large_print_rules(self, symbol: str) -> list[AlertRule]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(AlertRuleModel).where(
                    AlertRuleModel.symbol == symbol,
                    AlertRuleModel.comparator.in_(sorted(LARGE_PRINT_COMPARATORS)),
                    AlertRuleModel.status == "active",
                )
            )
            return [self._to_rule(m) for m in result.scalars().all()]

    async def _evaluate_depth_event(self, event: DomainEvent) -> None:
        """Fold one depth snapshot into history and evaluate imbalance rules.

        Unlike the market-wide forced-order feed, depth series are stored per
        tenant, so only the event tenant's rules are considered: a rule can
        never read another tenant's book history. The event carries no candle,
        so a rule's paper action does not run here.
        """
        symbol = str(event.data.get("symbol", ""))
        ts_ms = int(event.data.get("ts_millis") or event.timestamp or 0)
        imbalance = float(event.data.get("imbalance", 0.0) or 0.0)
        tenant_id = event.tenant_id
        if (
            not symbol
            or not tenant_id
            or ts_ms <= 0
            or math.isnan(imbalance)
            or not -1.0 <= imbalance <= 1.0
        ):
            return

        self._imbalances.append(tenant_id, symbol, ts_ms, imbalance)
        try:
            await record_imbalance(
                self._session_factory,
                tenant_id=tenant_id,
                symbol=symbol,
                ts_ms=ts_ms,
                imbalance=imbalance,
                maxlen=self._imbalances.maxlen,
            )
        except Exception:
            self._logger.exception("failed to persist imbalance", symbol=symbol)

        points = self._imbalances.points(tenant_id, symbol)
        for rule in await self._fetch_imbalance_rules(tenant_id, symbol):
            if self._is_snoozed(rule):
                continue
            if await self._cooldown_active(rule):
                self._log_cooldown(rule)
                continue
            triggered, current_value = evaluate_imbalance(
                rule.comparator.value, rule.threshold, points
            )
            if triggered:
                await self._fire_trigger(rule, current_value, tenant_id)

    async def _fetch_imbalance_rules(
        self, tenant_id: str, symbol: str
    ) -> list[AlertRule]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(AlertRuleModel).where(
                    AlertRuleModel.tenant_id == tenant_id,
                    AlertRuleModel.symbol == symbol,
                    AlertRuleModel.comparator.in_(sorted(BOOK_IMBALANCE_COMPARATORS)),
                    AlertRuleModel.status == "active",
                )
            )
            return [self._to_rule(m) for m in result.scalars().all()]

    def _log_cooldown(self, rule: AlertRule) -> None:
        self._logger.debug(
            "trigger suppressed by cooldown",
            rule_id=rule.id,
            symbol=rule.symbol,
        )

    async def _fetch_active_rules(self, tenant_id: str, interval: str) -> list[AlertRule]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(AlertRuleModel).where(
                    AlertRuleModel.tenant_id == tenant_id,
                    AlertRuleModel.interval == interval,
                    AlertRuleModel.status == "active",
                )
            )
            return [self._to_rule(m) for m in result.scalars().all()]

    @staticmethod
    def _to_rule(m: Any) -> AlertRule:
        return AlertRule(
            id=m.id,
            tenant_id=m.tenant_id,
            symbol=m.symbol,
            comparator=Comparator(m.comparator),
            threshold=m.threshold,
            status=AlertRuleStatus(m.status),
            created_at=m.created_at,
            updated_at=m.updated_at,
            interval=m.interval,
            window_seconds=m.window_seconds,
            cooldown_seconds=m.cooldown_seconds,
            symbol_b=m.symbol_b,
            expression=m.expression,
            paper_action=m.paper_action,
            paper_portfolio_id=m.paper_portfolio_id,
            snoozed_until=m.snoozed_until,
        )

    @staticmethod
    def _is_snoozed(rule: AlertRule, now: datetime | None = None) -> bool:
        until = rule.snoozed_until
        if until is None:
            return False
        if now is None:
            now = datetime.now(UTC)
        # A naive timestamp is treated as UTC (matches DB storage).
        if until.tzinfo is None:
            until = until.replace(tzinfo=UTC)
        return until > now

    async def evaluate_funding(self, sample: DerivativeSample) -> None:
        """Evaluate active funding rules against one derivatives sample.

        Funding rules are not driven by candle events, so they are matched by
        symbol and comparator across tenants. The trigger write and the
        notification enqueue reuse the candle path, cooldown included.
        """
        async with self._session_factory() as session:
            result = await session.execute(
                select(AlertRuleModel).where(
                    AlertRuleModel.symbol == sample.symbol,
                    AlertRuleModel.comparator.in_(sorted(FUNDING_COMPARATORS)),
                    AlertRuleModel.status == "active",
                )
            )
            rules = [self._to_rule(m) for m in result.scalars().all()]

        for rule in rules:
            if self._is_snoozed(rule):
                continue
            if await self._cooldown_active(rule):
                self._log_cooldown(rule)
                continue
            triggered, current_value = evaluate_funding(
                rule.comparator.value, rule.threshold, sample.funding_rate
            )
            if triggered:
                await self._fire_trigger(rule, current_value, rule.tenant_id)

    async def _cooldown_active(self, rule: AlertRule) -> bool:
        """True when the rule fired within its cooldown window."""
        last_triggered_at = await self._last_triggered_at(rule.id)
        if last_triggered_at is None:
            return False
        elapsed = datetime.now(UTC) - last_triggered_at
        return elapsed.total_seconds() < rule.cooldown_seconds

    async def _last_triggered_at(self, rule_id: str) -> datetime | None:
        async with self._session_factory() as session:
            result = await session.execute(
                select(func.max(AlertTriggerModel.triggered_at)).where(
                    AlertTriggerModel.rule_id == rule_id
                )
            )
            return result.scalar()

    async def _fire_trigger(
        self,
        rule: AlertRule,
        current_value: float,
        tenant_id: str,
        matched_symbol: str | None = None,
        candle: tuple[int, float] | None = None,
    ) -> None:
        trigger_id = str(uuid.uuid4())
        now = datetime.now(UTC)

        trigger_data = {
            "id": trigger_id,
            "tenant_id": tenant_id,
            "rule_id": rule.id,
            "symbol": rule.symbol,
            "comparator": rule.comparator.value,
            "threshold": rule.threshold,
            "current_value": current_value,
            "interval": rule.interval,
            "window_seconds": rule.window_seconds,
            "symbol_b": rule.symbol_b,
            "expression": rule.expression,
            "matched_symbol": matched_symbol,
            "triggered_at": now.isoformat(),
        }

        async with self._session_factory() as session:
            trigger = AlertTriggerModel(
                id=trigger_id,
                tenant_id=tenant_id,
                rule_id=rule.id,
                symbol=rule.symbol,
                comparator=rule.comparator.value,
                threshold=rule.threshold,
                current_value=current_value,
                interval=rule.interval,
                window_seconds=rule.window_seconds,
                symbol_b=rule.symbol_b,
                expression=rule.expression,
                matched_symbol=matched_symbol,
                triggered_at=now,
            )
            session.add(trigger)
            # Queue delivery in the trigger's own transaction. Network calls
            # belong to the notification worker, so a slow provider cannot
            # delay or drop this trigger write.
            payload = {
                "trigger_id": trigger_id,
                "tenant_id": tenant_id,
                "rule_id": rule.id,
                "symbol": rule.symbol,
                "comparator": rule.comparator.value,
                "threshold": rule.threshold,
                "current_value": current_value,
                "triggered_at": now.isoformat(),
                "interval": rule.interval,
                "window_seconds": rule.window_seconds,
            }
            await enqueue_for_trigger(
                session,
                tenant_id=tenant_id,
                rule_id=rule.id,
                trigger_id=trigger_id,
                payload=payload,
                now=now,
            )
            await session.commit()

        await self._producer.publish(self._alerts_topic, rule.symbol, trigger_data)
        self._logger.info(
            "alert triggered",
            rule_id=rule.id,
            symbol=rule.symbol,
            value=current_value,
            threshold=rule.threshold,
        )
        await self._execute_paper_action(rule, trigger_id, candle)

    async def _execute_paper_action(
        self, rule: AlertRule, trigger_id: str, candle: tuple[int, float] | None
    ) -> None:
        """Apply the rule's optional paper order after the trigger is durable.

        The fill is keyed by the trigger id, so a redelivered event cannot
        trade twice. A paper failure is logged and never affects alerting.
        """
        if (
            candle is None
            or self._paper_trader is None
            or rule.paper_action is None
            or rule.paper_portfolio_id is None
        ):
            return
        open_time_ms, close = candle
        try:
            await self._paper_trader.apply_rule_action(
                tenant_id=rule.tenant_id,
                portfolio_id=rule.paper_portfolio_id,
                side=rule.paper_action,
                open_time_ms=open_time_ms,
                close=close,
                trigger_id=trigger_id,
            )
        except Exception:
            self._logger.exception(
                "paper action failed",
                rule_id=rule.id,
                portfolio_id=rule.paper_portfolio_id,
            )

