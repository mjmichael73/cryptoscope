from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, Self

import pytest
from cryptoscope_shared.comparators import Comparator
from cryptoscope_shared.events import DomainEvent

from app.domain.models import AlertRule, AlertRuleStatus
from app.infra.consumer import AlertEngine
from app.infra.history import PriceHistory

# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeConsumer:
    def __init__(self, messages: list[tuple[str, dict[str, Any]]]) -> None:
        self._messages = messages

    async def start(self) -> None:
        pass

    async def messages(self) -> Any:
        for msg in self._messages:
            yield msg

    async def stop(self) -> None:
        pass


class FakeProducer:
    def __init__(self) -> None:
        self.published: list[tuple[str, str, dict[str, Any]]] = []

    async def start(self) -> None:
        pass

    async def publish(self, topic: str, key: str, value: dict[str, Any]) -> None:
        self.published.append((topic, key, value))

    async def stop(self) -> None:
        pass


class FakePaperTrader:
    """Records the paper actions the engine asks for."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def apply_rule_action(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)


class FailingPaperTrader:
    async def apply_rule_action(self, **kwargs: Any) -> None:
        raise RuntimeError("paper database unavailable")


class FakeResult:
    def __init__(self, rows: list[dict[str, Any]], scalar_value: Any = None) -> None:
        self._rows = rows
        self._scalar_value = scalar_value

    def scalars(self) -> FakeResult:
        return self

    def all(self) -> list[SimpleNamespace]:
        return [SimpleNamespace(**r) for r in self._rows]

    def scalar_one_or_none(self) -> SimpleNamespace | None:
        if not self._rows:
            return None
        return SimpleNamespace(**self._rows[0])

    def scalar(self) -> Any:
        return self._scalar_value


class FakeSession:
    """Dispatches by queried table: rule selects vs trigger-timestamp selects."""

    def __init__(
        self,
        rules: list[dict[str, Any]],
        last_triggered_at: datetime | None = None,
        added: list[Any] | None = None,
    ) -> None:
        self._rules = rules
        self._last_triggered_at = last_triggered_at
        self._added = added if added is not None else []

    async def execute(self, query: Any) -> FakeResult:
        if "alert_triggers" in str(query):
            return FakeResult([], scalar_value=self._last_triggered_at)
        if "notification_channels" in str(query) or "alert_rule_channels" in str(query):
            return FakeResult([])
        return FakeResult(self._rules)

    async def commit(self) -> None:
        pass

    async def close(self) -> None:
        pass

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        pass

    def add(self, obj: Any) -> None:
        self._added.append(obj)


class FakeSessionFactory:
    def __init__(
        self,
        rules: list[dict[str, Any]],
        last_triggered_at: datetime | None = None,
        filter_fn: Any | None = None,
    ) -> None:
        self._rules = rules
        self._last_triggered_at = last_triggered_at
        self._filter_fn = filter_fn
        self.added: list[Any] = []

    def _session(self) -> FakeSession:
        rules = self._filter_fn(self._rules) if self._filter_fn else self._rules
        return FakeSession(rules, self._last_triggered_at, added=self.added)

    async def __aenter__(self) -> FakeSession:
        return self._session()

    async def __aexit__(self, *args: object) -> None:
        pass

    def __call__(self) -> FakeSession:
        return self._session()


@pytest.mark.asyncio
async def test_candle_event_persists_close(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded: list[dict[str, Any]] = []

    async def fake_record(*args: Any, **kwargs: Any) -> None:
        recorded.append(kwargs)

    monkeypatch.setattr("app.infra.consumer.record_close", fake_record)
    engine = make_engine([rule_dict()])

    await engine._process(candle_payload(close=51000.0))

    assert len(recorded) == 1
    assert recorded[0]["tenant_id"] == "tenant-1"
    assert recorded[0]["symbol"] == "BTCUSDT"
    assert recorded[0]["interval"] == "1m"
    assert recorded[0]["open_time_ms"] == 1_710_000_000_000
    assert recorded[0]["close"] == 51000.0
    assert recorded[0]["maxlen"] == PriceHistory().maxlen


@pytest.mark.asyncio
async def test_history_persistence_failure_does_not_stop_evaluation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def failing_record(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("database unavailable")

    monkeypatch.setattr("app.infra.consumer.record_close", failing_record)
    producer = FakeProducer()
    logger = FakeLogger()
    engine = make_engine([rule_dict()], producer=producer, logger=logger)

    await engine._process(candle_payload(close=51000.0))

    assert len(producer.published) == 1, "a history write failure must not suppress the alert"
    assert any(m["level"] == "exception" for m in logger.messages)


class FakeLogger:
    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []

    def info(self, *args: Any, **kwargs: Any) -> None:
        self.messages.append({"level": "info", "args": args, "kwargs": kwargs})

    def debug(self, *args: Any, **kwargs: Any) -> None:
        self.messages.append({"level": "debug", "args": args, "kwargs": kwargs})

    def warning(self, *args: Any, **kwargs: Any) -> None:
        self.messages.append({"level": "warning", "args": args, "kwargs": kwargs})

    def error(self, *args: Any, **kwargs: Any) -> None:
        self.messages.append({"level": "error", "args": args, "kwargs": kwargs})

    def exception(self, *args: Any, **kwargs: Any) -> None:
        self.messages.append({"level": "exception", "args": args, "kwargs": kwargs})


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------


def make_rule(
    comparator: Comparator = Comparator.ABOVE,
    threshold: float = 100.0,
    interval: str = "1m",
    window_seconds: int | None = None,
    cooldown_seconds: int = 300,
) -> AlertRule:
    now = datetime.now(UTC)
    return AlertRule(
        id="test-rule",
        tenant_id="tenant-1",
        symbol="BTCUSDT",
        comparator=comparator,
        threshold=threshold,
        status=AlertRuleStatus.ACTIVE,
        interval=interval,
        window_seconds=window_seconds,
        cooldown_seconds=cooldown_seconds,
        created_at=now,
        updated_at=now,
    )


def make_engine(
    rules: list[dict[str, Any]] | None = None,
    producer: FakeProducer | None = None,
    last_triggered_at: datetime | None = None,
    filter_fn: Any | None = None,
    logger: FakeLogger | None = None,
) -> AlertEngine:
    return AlertEngine(
        consumer=FakeConsumer([]),
        producer=producer or FakeProducer(),
        alerts_topic="alerts.triggers",
        session_factory=FakeSessionFactory(
            rules or [], last_triggered_at=last_triggered_at, filter_fn=filter_fn
        ),
        logger=logger or FakeLogger(),
    )


def rule_dict(**overrides: Any) -> dict[str, Any]:
    now = datetime.now(UTC)
    defaults: dict[str, Any] = {
        "id": "rule-1",
        "tenant_id": "tenant-1",
        "symbol": "BTCUSDT",
        "comparator": "above",
        "threshold": 50000.0,
        "status": "active",
        "interval": "1m",
        "window_seconds": None,
        "cooldown_seconds": 300,
        "symbol_b": None,
        "expression": None,
        "paper_action": None,
        "paper_portfolio_id": None,
        "snoozed_until": None,
        "created_at": now,
        "updated_at": now,
    }
    defaults.update(overrides)
    return defaults


def candle_payload(
    symbol: str = "BTCUSDT",
    interval: str = "1m",
    open_time_ms: int = 1_710_000_000_000,
    close: float = 51000.0,
    tenant_id: str = "tenant-1",
) -> dict[str, Any]:
    return DomainEvent(
        event_type="candle_updated",
        aggregate_id=f"{symbol}:{interval}:{open_time_ms}",
        tenant_id=tenant_id,
        data={
            "symbol": symbol,
            "interval": interval,
            "open_time_ms": open_time_ms,
            "open": close - 1000.0,
            "high": close + 500.0,
            "low": close - 1500.0,
            "close": close,
            "volume": 100.0,
            "trade_count": 10,
        },
    ).to_message()


def liquidation_payload(
    symbol: str = "BTCUSDT",
    side: str = "long",
    price: float = 50_000.0,
    size: float = 2.0,
    ts_ms: int = 1_710_000_000_000,
    tenant_id: str = "tenant-1",
) -> dict[str, Any]:
    return DomainEvent(
        event_type="liquidation_updated",
        aggregate_id=f"{symbol}:{ts_ms}",
        tenant_id=tenant_id,
        data={
            "symbol": symbol,
            "source": "binance",
            "side": side,
            "price": price,
            "size": size,
            "ts_millis": ts_ms,
        },
    ).to_message()


def depth_payload(
    symbol: str = "BTCUSDT",
    imbalance: float = 0.6,
    ts_ms: int = 1_710_000_000_000,
    tenant_id: str = "tenant-1",
) -> dict[str, Any]:
    return DomainEvent(
        event_type="depth_updated",
        aggregate_id=f"{symbol}:{ts_ms}",
        tenant_id=tenant_id,
        data={
            "symbol": symbol,
            "ts_millis": ts_ms,
            "imbalance": imbalance,
            "bid_size": 3.0,
            "ask_size": 1.0,
        },
    ).to_message()


def large_print_payload(
    symbol: str = "BTCUSDT",
    buy: bool = True,
    price: float = 50_000.0,
    size: float = 2.0,
    ts_ms: int = 1_710_000_000_000,
    tenant_id: str = "tenant-1",
) -> dict[str, Any]:
    return DomainEvent(
        event_type="large_print_updated",
        aggregate_id=f"{symbol}:{ts_ms}",
        tenant_id=tenant_id,
        data={
            "symbol": symbol,
            "ts_millis": ts_ms,
            "price": price,
            "size": size,
            "buy": buy,
            "notional": price * size,
        },
    ).to_message()


# ---------------------------------------------------------------------------
# Engine flow
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_above_rule_triggers_on_matching_close() -> None:
    producer = FakeProducer()
    engine = make_engine([rule_dict()], producer=producer)

    await engine._process(candle_payload(close=51000.0))

    assert len(producer.published) == 1
    topic, key, data = producer.published[0]
    assert topic == "alerts.triggers"
    assert key == "BTCUSDT"
    assert data["threshold"] == 50000.0
    assert data["current_value"] == 51000.0
    assert data["interval"] == "1m"


@pytest.mark.asyncio
async def test_above_rule_does_not_trigger_below_threshold() -> None:
    producer = FakeProducer()
    engine = make_engine([rule_dict(threshold=60000.0)], producer=producer)

    await engine._process(candle_payload(close=51000.0))

    assert len(producer.published) == 0, "should not fire when threshold not met"


@pytest.mark.asyncio
async def test_below_rule_triggers_on_low_close() -> None:
    producer = FakeProducer()
    engine = make_engine([rule_dict(comparator="below", threshold=52000.0)], producer=producer)

    await engine._process(candle_payload(close=51000.0))

    assert len(producer.published) == 1


@pytest.mark.asyncio
async def test_spread_rule_triggers_on_aligned_closes() -> None:
    producer = FakeProducer()
    engine = make_engine(
        [rule_dict(comparator="spread_above", threshold=50.0, symbol_b="BTCUSD")],
        producer=producer,
    )
    # The quote leg's matching candle is already in history; the base leg arrives
    # with the event at 100 bps above it.
    engine._history.append("tenant-1", "BTCUSD", "1m", 1_710_000_000_000, 51_000.0)

    await engine._process(candle_payload(close=51_510.0))

    assert len(producer.published) == 1
    _, key, data = producer.published[0]
    assert key == "BTCUSDT"
    assert data["symbol_b"] == "BTCUSD"
    assert data["current_value"] == pytest.approx(100.0)


@pytest.mark.asyncio
async def test_spread_rule_waits_for_the_quote_leg() -> None:
    producer = FakeProducer()
    engine = make_engine(
        [rule_dict(comparator="spread_above", threshold=1.0, symbol_b="BTCUSD")],
        producer=producer,
    )
    # The quote leg has only an older candle, so the legs are not aligned.
    engine._history.append(
        "tenant-1", "BTCUSD", "1m", 1_710_000_000_000 - 60_000, 51_000.0
    )

    await engine._process(candle_payload(close=52_000.0))

    assert producer.published == []


@pytest.mark.asyncio
async def test_spread_rule_without_the_quote_leg_never_fires() -> None:
    producer = FakeProducer()
    engine = make_engine(
        [rule_dict(comparator="spread_above", threshold=1.0, symbol_b="BTCUSD")],
        producer=producer,
    )

    await engine._process(candle_payload(close=52_000.0))

    assert producer.published == []


@pytest.mark.asyncio
async def test_rule_is_only_evaluated_on_its_own_interval() -> None:
    """A 5m rule must not fire from a 1m candle event."""
    producer = FakeProducer()
    engine = make_engine([rule_dict(interval="5m")], producer=producer)

    await engine._process(candle_payload(interval="1m", close=51000.0))

    assert len(producer.published) == 0


@pytest.mark.asyncio
async def test_rule_fires_on_matching_interval() -> None:
    producer = FakeProducer()
    engine = make_engine([rule_dict(interval="5m")], producer=producer)

    await engine._process(candle_payload(interval="5m", close=51000.0))

    assert len(producer.published) == 1


@pytest.mark.asyncio
async def test_crossing_rule_uses_previous_close_from_history() -> None:
    """crosses_above fires only when the previous close was below threshold."""
    producer = FakeProducer()
    engine = make_engine([rule_dict(comparator="crosses_above", threshold=50000.0)], producer=producer)
    history: PriceHistory = engine._history

    history.append("tenant-1", "BTCUSDT", "1m", 1_710_000_000_000, 49000.0)
    await engine._process(candle_payload(open_time_ms=1_710_000_060_000, close=50100.0))
    assert len(producer.published) == 1

    # Stays above: no new crossing.
    await engine._process(candle_payload(open_time_ms=1_710_000_120_000, close=50200.0))
    assert len(producer.published) == 1


# ---------------------------------------------------------------------------
# Cooldown
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cooldown_suppresses_repeat_trigger() -> None:
    """A trigger fired seconds ago suppresses the next evaluation."""
    producer = FakeProducer()
    recent = datetime.now(UTC) - timedelta(seconds=10)
    engine = make_engine([rule_dict()], producer=producer, last_triggered_at=recent)

    await engine._process(candle_payload(close=51000.0))
    await engine._process(candle_payload(open_time_ms=1_710_000_060_000, close=51100.0))

    assert len(producer.published) == 0, "trigger within cooldown must be suppressed"


@pytest.mark.asyncio
async def test_trigger_fires_after_cooldown_elapsed() -> None:
    producer = FakeProducer()
    stale = datetime.now(UTC) - timedelta(seconds=400)
    engine = make_engine([rule_dict(cooldown_seconds=300)], producer=producer, last_triggered_at=stale)

    await engine._process(candle_payload(close=51000.0))

    assert len(producer.published) == 1


@pytest.mark.asyncio
async def test_no_prior_trigger_fires_immediately() -> None:
    producer = FakeProducer()
    engine = make_engine([rule_dict()], producer=producer, last_triggered_at=None)

    await engine._process(candle_payload(close=51000.0))

    assert len(producer.published) == 1


# ---------------------------------------------------------------------------
# Event routing
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_process_recognizes_watchlist_created_event() -> None:
    """A watchlist_created event produced by command-service using the shared
    schema should be accepted (not dropped as unknown)."""
    logger = FakeLogger()
    engine = make_engine(logger=logger)

    payload = DomainEvent(
        event_type="watchlist_created",
        aggregate_id="wl-1",
        tenant_id="tenant-1",
        data={"id": "wl-1", "name": "Majors", "symbols": ["BTCUSDT"]},
    ).to_message()

    await engine._process(payload)

    assert any(
        m["level"] == "info" and "watchlist_created" in str(m["kwargs"])
        for m in logger.messages
    ), "expected info log for watchlist_created"


@pytest.mark.asyncio
async def test_process_recognizes_alert_rule_created_event() -> None:
    """An alert_rule_created event should be recognized and logged."""
    logger = FakeLogger()
    engine = make_engine(logger=logger)

    payload = DomainEvent(
        event_type="alert_rule_created",
        aggregate_id="rule-1",
        tenant_id="tenant-1",
        data={
            "id": "rule-1",
            "symbol": "BTCUSDT",
            "comparator": "above",
            "threshold": 50000.0,
            "interval": "1m",
            "window_seconds": None,
            "cooldown_seconds": 300,
        },
    ).to_message()

    await engine._process(payload)

    assert any(
        m["level"] == "info" and "alert_rule_created" in str(m["kwargs"])
        for m in logger.messages
    ), "expected info log for alert_rule_created"


@pytest.mark.asyncio
async def test_process_ignores_unknown_event_type() -> None:
    """Unknown event types should be logged at debug level and ignored."""
    logger = FakeLogger()
    engine = make_engine(logger=logger)

    payload = DomainEvent(
        event_type="unknown.event",
        aggregate_id="",
        tenant_id="tenant-1",
        data={},
    ).to_message()

    await engine._process(payload)

    assert any(
        m["level"] == "debug" and "unknown" in str(m["kwargs"]).lower()
        for m in logger.messages
    ), "expected debug log for unknown event type"


# ---------------------------------------------------------------------------
# Notification outbox: full engine flow
# ---------------------------------------------------------------------------
#
# The engine no longer calls providers. It writes the trigger and one outbox
# row in the same transaction; the notification worker owns delivery. These
# tests pin that hand-off, including the legacy env-channel fallback.

from app.infra.db import NotificationOutboxModel


def _active_only(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in rules if r.get("status") == "active"]


def _build_engine(
    rules: list[dict[str, Any]],
    filter_rules: bool = True,
) -> tuple[AlertEngine, FakeSessionFactory]:
    filter_fn = _active_only if filter_rules else None
    factory = FakeSessionFactory(rules, filter_fn=filter_fn)
    engine = AlertEngine(
        consumer=FakeConsumer([]),
        producer=FakeProducer(),
        alerts_topic="alerts.triggers",
        session_factory=factory,
        logger=FakeLogger(),
    )
    return engine, factory


def _outbox(factory: FakeSessionFactory) -> list[NotificationOutboxModel]:
    return [row for row in factory.added if isinstance(row, NotificationOutboxModel)]


@pytest.mark.asyncio
async def test_trigger_enqueues_a_delivery_in_the_same_session() -> None:
    engine, factory = _build_engine([rule_dict()])

    await engine._process(candle_payload(close=51000.0))

    rows = _outbox(factory)
    assert len(rows) == 1
    row = rows[0]
    assert row.tenant_id == "tenant-1"
    assert row.rule_id == "rule-1"
    assert row.channel_id is None, "no route means the legacy env channels"
    assert row.status == "pending"
    assert row.payload["symbol"] == "BTCUSDT"
    assert row.payload["rule_id"] == "rule-1"
    assert row.payload["current_value"] == 51000.0
    assert row.payload["trigger_id"]
    # The trigger row itself is written in the same session.
    assert any(type(obj).__name__ == "AlertTriggerModel" for obj in factory.added)


@pytest.mark.asyncio
async def test_no_outbox_row_when_no_rule_matches() -> None:
    engine, factory = _build_engine([rule_dict(threshold=60000.0)])

    await engine._process(candle_payload(close=51000.0))

    assert _outbox(factory) == []


@pytest.mark.asyncio
async def test_multiple_matching_rules_get_their_own_delivery() -> None:
    rules = [
        rule_dict(id="rule-above", comparator="above", threshold=50000.0),
        rule_dict(id="rule-below", comparator="below", threshold=52000.0),
        rule_dict(id="rule-below-2", comparator="below", threshold=51500.0),
    ]
    engine, factory = _build_engine(rules)

    await engine._process(candle_payload(close=51000.0))

    assert {row.rule_id for row in _outbox(factory)} == {
        "rule-above",
        "rule-below",
        "rule-below-2",
    }


@pytest.mark.asyncio
async def test_delivery_is_scoped_to_the_rules_own_symbol() -> None:
    btc_engine, btc_factory = _build_engine([rule_dict(id="rule-btc")])
    await btc_engine._process(candle_payload(symbol="BTCUSDT", close=51000.0))
    eth_engine, eth_factory = _build_engine(
        [rule_dict(id="rule-eth", symbol="ETHUSDT", threshold=2000.0)]
    )
    await eth_engine._process(candle_payload(symbol="ETHUSDT", close=2100.0))

    assert [row.rule_id for row in _outbox(btc_factory)] == ["rule-btc"]
    assert [row.rule_id for row in _outbox(eth_factory)] == ["rule-eth"]


@pytest.mark.asyncio
async def test_each_trigger_gets_a_unique_delivery_and_trigger_id() -> None:
    engine, factory = _build_engine(
        [rule_dict(id="rule-a", threshold=1.0), rule_dict(id="rule-b", threshold=2.0)]
    )

    await engine._process(candle_payload(close=51000.0))

    trigger_ids = {row.trigger_id for row in _outbox(factory)}
    assert len(trigger_ids) == 2
    assert len({row.id for row in _outbox(factory)}) == 2


@pytest.mark.asyncio
async def test_non_candle_event_does_not_queue_a_delivery() -> None:
    engine, factory = _build_engine([rule_dict()])

    await engine._process(
        DomainEvent(
            event_type="alert_rule_created",
            aggregate_id="rule-1",
            tenant_id="tenant-1",
            data={},
        ).to_message()
    )

    assert _outbox(factory) == []


@pytest.mark.asyncio
async def test_paused_rule_does_not_queue_a_delivery() -> None:
    engine, factory = _build_engine([rule_dict(status="paused")])

    await engine._process(candle_payload(close=51000.0))

    assert _outbox(factory) == []


# ---------------------------------------------------------------------------
# Phase 5: alert_rule_deleted handling
# ---------------------------------------------------------------------------


class MutatingFakeSession(FakeSession):
    """Fake session that applies UPDATE alert_rules SET status='deleted'."""

    def __init__(
        self,
        rules: list[dict[str, Any]],
        last_triggered_at: datetime | None = None,
    ) -> None:
        super().__init__(rules=rules, last_triggered_at=last_triggered_at)

    async def execute(self, query: Any) -> FakeResult:
        text = str(query)
        if text.lstrip().upper().startswith("UPDATE"):
            for rule in self._rules:
                if ":status" in text:
                    rule["status"] = "deleted"
            return FakeResult([])
        return await super().execute(query)


class MutatingFakeSessionFactory(FakeSessionFactory):
    def __init__(
        self,
        rules: list[dict[str, Any]],
        last_triggered_at: datetime | None = None,
    ) -> None:
        self._rules = rules
        self._last_triggered_at = last_triggered_at

    def _session(self) -> MutatingFakeSession:
        return MutatingFakeSession(self._rules, self._last_triggered_at)


@pytest.mark.asyncio
async def test_alert_rule_deleted_marks_rule_deleted() -> None:
    rules = [rule_dict()]
    factory = MutatingFakeSessionFactory(rules)
    engine = AlertEngine(
        consumer=FakeConsumer([]),
        producer=FakeProducer(),
        alerts_topic="alerts.triggers",
        session_factory=factory,
        logger=FakeLogger(),
    )

    payload = DomainEvent(
        event_type="alert_rule_deleted",
        aggregate_id="test-rule",
        tenant_id="tenant-1",
        data={"id": "test-rule", "symbol": "BTCUSDT"},
    ).to_message()

    await engine._process(payload)

    assert rules[0]["status"] == "deleted"


@pytest.mark.asyncio
async def test_deleted_rule_does_not_fire_trigger() -> None:
    rules = [rule_dict()]
    factory = MutatingFakeSessionFactory(rules)
    engine = AlertEngine(
        consumer=FakeConsumer([]),
        producer=FakeProducer(),
        alerts_topic="alerts.triggers",
        session_factory=factory,
        logger=FakeLogger(),
    )

    delete_payload = DomainEvent(
        event_type="alert_rule_deleted",
        aggregate_id="test-rule",
        tenant_id="tenant-1",
        data={"id": "test-rule", "symbol": "BTCUSDT"},
    ).to_message()
    await engine._process(delete_payload)

    candle = candle_payload(close=51000.0)
    await engine._process(candle)

    assert engine._producer.published == []


# ---------------------------------------------------------------------------
# HP-6: composite rules
# ---------------------------------------------------------------------------

COMPOSITE = {
    "type": "and",
    "children": [
        {
            "type": "condition",
            "symbol": "BTCUSDT",
            "comparator": "above",
            "threshold": 50000.0,
            "window_seconds": None,
        },
        {
            "type": "condition",
            "symbol": "ETHUSDT",
            "comparator": "below",
            "threshold": 3000.0,
            "window_seconds": None,
        },
    ],
}


@pytest.mark.asyncio
async def test_composite_rule_fires_from_a_non_primary_series_event() -> None:
    producer = FakeProducer()
    engine = make_engine(
        [rule_dict(expression=COMPOSITE, symbol="BTCUSDT")], producer=producer
    )
    # The BTC leg is already in history at the same open time.
    engine._history.append("tenant-1", "BTCUSDT", "1m", 1_710_000_000_000, 51_000.0)

    await engine._process(
        candle_payload(symbol="ETHUSDT", close=2_900.0, open_time_ms=1_710_000_000_000)
    )

    assert len(producer.published) == 1
    _, key, data = producer.published[0]
    assert key == "BTCUSDT"
    assert data["expression"] == COMPOSITE
    assert data["matched_symbol"] == "ETHUSDT"
    assert data["current_value"] == pytest.approx(2_900.0)


@pytest.mark.asyncio
async def test_composite_rule_ignores_series_it_does_not_reference() -> None:
    producer = FakeProducer()
    engine = make_engine([rule_dict(expression=COMPOSITE)], producer=producer)
    engine._history.append("tenant-1", "BTCUSDT", "1m", 1_710_000_000_000, 51_000.0)
    engine._history.append("tenant-1", "ETHUSDT", "1m", 1_710_000_000_000, 2_900.0)

    await engine._process(
        candle_payload(symbol="SOLUSDT", close=1.0, open_time_ms=1_710_000_000_000)
    )

    assert producer.published == []


@pytest.mark.asyncio
async def test_composite_rule_waits_for_the_missing_series() -> None:
    producer = FakeProducer()
    engine = make_engine([rule_dict(expression=COMPOSITE)], producer=producer)

    await engine._process(candle_payload(symbol="BTCUSDT", close=51_000.0))

    assert producer.published == []


@pytest.mark.asyncio
async def test_composite_not_does_not_fire_on_warm_up() -> None:
    producer = FakeProducer()
    expression = {
        "type": "not",
        "children": [
            {
                "type": "condition",
                "symbol": "BTCUSDT",
                "comparator": "crosses_above",
                "threshold": 50_000.0,
                "window_seconds": None,
            }
        ],
    }
    engine = make_engine([rule_dict(expression=expression)], producer=producer)

    # One close cannot decide a crossing, so NOT must stay untriggered.
    await engine._process(candle_payload(close=51_000.0))

    assert producer.published == []


@pytest.mark.asyncio
async def test_composite_rule_respects_interval() -> None:
    producer = FakeProducer()
    engine = make_engine(
        [rule_dict(expression=COMPOSITE, interval="5m")], producer=producer
    )

    await engine._process(candle_payload(interval="1m", close=51_000.0))

    assert producer.published == []


@pytest.mark.asyncio
async def test_flat_rule_is_not_evaluated_for_another_symbols_candle() -> None:
    """Removing the SQL symbol filter must not make a flat rule read any symbol."""
    producer = FakeProducer()
    engine = make_engine([rule_dict(threshold=1.0)], producer=producer)

    await engine._process(candle_payload(symbol="ETHUSDT", close=51_000.0))

    assert producer.published == []


# ---------------------------------------------------------------------------
# Consumer loop and defensive paths
# ---------------------------------------------------------------------------


async def test_run_skips_a_failed_message_and_keeps_consuming() -> None:
    logger = FakeLogger()
    engine = AlertEngine(
        consumer=FakeConsumer(
            [
                ("k", {"event_type": "candle_updated", "data": {"symbol": "BTCUSDT"}}),
                ("k", {"event_type": "watchlist_created", "tenant_id": "tenant-1"}),
            ]
        ),
        producer=FakeProducer(),
        alerts_topic="alerts.triggers",
        session_factory=None,  # type: ignore[arg-type]  # the first message fails on it
        logger=logger,
    )

    await engine.run()

    levels = [message["level"] for message in logger.messages]
    assert "exception" in levels
    assert any(
        message["args"][0] == "failed to process message, skipping"
        for message in logger.messages
        if message["level"] == "exception"
    )
    assert any(message["args"][0] == "domain event received" for message in logger.messages)


async def test_mark_rule_deleted_without_an_id_warns() -> None:
    logger = FakeLogger()
    engine = make_engine(logger=logger)

    await engine._mark_rule_deleted(
        DomainEvent(
            event_type="alert_rule_deleted", aggregate_id="", tenant_id="t", data={}
        )
    )

    assert logger.messages[0]["level"] == "warning"
    assert logger.messages[0]["args"][0] == "alert_rule_deleted without rule id"


async def test_evaluate_candle_event_ignores_events_without_a_symbol() -> None:
    engine = make_engine()

    await engine._evaluate_candle_event(
        DomainEvent(
            event_type="candle_updated", aggregate_id="", tenant_id="t", data={}
        )
    )


class TestFundingRules:
    async def test_funding_above_fires_through_the_trigger_path(self) -> None:
        from app.domain.derivatives import DerivativeSample

        producer = FakeProducer()
        engine = make_engine(
            rules=[rule_dict(comparator="funding_above", threshold=0.00005)],
            producer=producer,
        )

        await engine.evaluate_funding(
            DerivativeSample(symbol="BTCUSDT", ts_ms=1, funding_rate=0.0001)
        )

        assert len(producer.published) == 1
        _, key, trigger = producer.published[0]
        assert key == "BTCUSDT"
        assert trigger["comparator"] == "funding_above"
        assert trigger["current_value"] == pytest.approx(0.0001)

    async def test_funding_below_stays_quiet_until_the_rate_drops(self) -> None:
        from app.domain.derivatives import DerivativeSample

        producer = FakeProducer()
        engine = make_engine(
            rules=[rule_dict(comparator="funding_below", threshold=-0.0001)],
            producer=producer,
        )

        await engine.evaluate_funding(
            DerivativeSample(symbol="BTCUSDT", ts_ms=1, funding_rate=0.0001)
        )
        assert producer.published == []

        await engine.evaluate_funding(
            DerivativeSample(symbol="BTCUSDT", ts_ms=2, funding_rate=-0.0002)
        )
        assert len(producer.published) == 1


class TestLiquidationRules:
    async def test_long_flush_fires_below_rule(self) -> None:
        producer = FakeProducer()
        engine = make_engine(
            rules=[
                rule_dict(
                    comparator="liquidation_below",
                    threshold=-80_000.0,
                    window_seconds=300,
                )
            ],
            producer=producer,
        )

        await engine._process(
            liquidation_payload(side="long", price=50_000.0, size=2.0)
        )

        assert len(producer.published) == 1
        _, key, trigger = producer.published[0]
        assert key == "BTCUSDT"
        assert trigger["comparator"] == "liquidation_below"
        assert trigger["current_value"] == pytest.approx(-100_000.0)

    async def test_short_squeeze_fires_above_rule(self) -> None:
        producer = FakeProducer()
        engine = make_engine(
            rules=[
                rule_dict(
                    comparator="liquidation_above",
                    threshold=80_000.0,
                    window_seconds=300,
                )
            ],
            producer=producer,
        )

        await engine._process(
            liquidation_payload(side="short", price=50_000.0, size=2.0)
        )

        assert len(producer.published) == 1
        assert producer.published[0][2]["current_value"] == pytest.approx(100_000.0)

    async def test_small_order_stays_quiet(self) -> None:
        producer = FakeProducer()
        engine = make_engine(
            rules=[
                rule_dict(
                    comparator="liquidation_below",
                    threshold=-80_000.0,
                    window_seconds=300,
                )
            ],
            producer=producer,
        )

        await engine._process(
            liquidation_payload(side="long", price=50_000.0, size=0.5)
        )

        assert producer.published == []

    async def test_candle_rule_is_not_evaluated_on_the_liquidation_path(self) -> None:
        producer = FakeProducer()
        engine = make_engine(
            rules=[rule_dict(comparator="above", threshold=0.0)], producer=producer
        )

        await engine._process(liquidation_payload())

        assert producer.published == []

    async def test_liquidation_event_persists_order(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        recorded: list[dict[str, Any]] = []

        async def fake_record(*args: Any, **kwargs: Any) -> None:
            recorded.append(kwargs)

        monkeypatch.setattr("app.infra.consumer.record_liquidation", fake_record)
        engine = make_engine()

        await engine._process(liquidation_payload())

        assert recorded == [
            {
                "tenant_id": "tenant-1",
                "symbol": "BTCUSDT",
                "ts_ms": 1_710_000_000_000,
                "side": "long",
                "price": 50_000.0,
                "size": 2.0,
                "maxlen": engine._liquidations.maxlen,
            }
        ]

    async def test_persistence_failure_does_not_stop_evaluation(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def boom(*args: Any, **kwargs: Any) -> None:
            raise RuntimeError("database down")

        monkeypatch.setattr("app.infra.consumer.record_liquidation", boom)
        producer = FakeProducer()
        engine = make_engine(
            rules=[
                rule_dict(
                    comparator="liquidation_below",
                    threshold=-80_000.0,
                    window_seconds=300,
                )
            ],
            producer=producer,
        )

        await engine._process(liquidation_payload())

        assert len(producer.published) == 1

    async def test_liquidation_trigger_does_not_trade(self) -> None:
        producer = FakeProducer()
        engine = make_engine(
            rules=[
                rule_dict(
                    comparator="liquidation_below",
                    threshold=-80_000.0,
                    window_seconds=300,
                    paper_action="sell",
                    paper_portfolio_id="paper-1",
                )
            ],
            producer=producer,
        )
        trader = FakePaperTrader()
        engine._paper_trader = trader  # type: ignore[assignment]

        await engine._process(liquidation_payload())

        assert len(producer.published) == 1
        assert trader.calls == [], "a liquidation trigger has no candle price to fill at"


class TestLargePrintRules:
    async def test_aggressive_buying_fires_above_rule(self) -> None:
        producer = FakeProducer()
        engine = make_engine(
            rules=[
                rule_dict(
                    comparator="large_print_above",
                    threshold=80_000.0,
                    window_seconds=300,
                )
            ],
            producer=producer,
        )

        await engine._process(large_print_payload(buy=True, price=50_000.0, size=2.0))

        assert len(producer.published) == 1
        _, key, trigger = producer.published[0]
        assert key == "BTCUSDT"
        assert trigger["comparator"] == "large_print_above"
        assert trigger["current_value"] == pytest.approx(100_000.0)

    async def test_aggressive_selling_fires_below_rule(self) -> None:
        producer = FakeProducer()
        engine = make_engine(
            rules=[
                rule_dict(
                    comparator="large_print_below",
                    threshold=-80_000.0,
                    window_seconds=300,
                )
            ],
            producer=producer,
        )

        await engine._process(large_print_payload(buy=False, price=50_000.0, size=2.0))

        assert len(producer.published) == 1
        assert producer.published[0][2]["current_value"] == pytest.approx(-100_000.0)

    async def test_small_print_stays_quiet(self) -> None:
        producer = FakeProducer()
        engine = make_engine(
            rules=[
                rule_dict(
                    comparator="large_print_above",
                    threshold=80_000.0,
                    window_seconds=300,
                )
            ],
            producer=producer,
        )

        await engine._process(large_print_payload(buy=True, price=50_000.0, size=0.5))

        assert producer.published == []

    async def test_candle_rule_is_not_evaluated_on_the_large_print_path(self) -> None:
        producer = FakeProducer()
        engine = make_engine(
            rules=[rule_dict(comparator="above", threshold=0.0)], producer=producer
        )

        await engine._process(large_print_payload())

        assert producer.published == []

    async def test_large_print_event_persists_print(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        recorded: list[dict[str, Any]] = []

        async def fake_record(*args: Any, **kwargs: Any) -> None:
            recorded.append(kwargs)

        monkeypatch.setattr("app.infra.consumer.record_large_print", fake_record)
        engine = make_engine()

        await engine._process(large_print_payload())

        assert recorded == [
            {
                "tenant_id": "tenant-1",
                "symbol": "BTCUSDT",
                "ts_ms": 1_710_000_000_000,
                "buy": True,
                "price": 50_000.0,
                "size": 2.0,
                "maxlen": engine._large_prints.maxlen,
            }
        ]

    async def test_persistence_failure_does_not_stop_evaluation(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def boom(*args: Any, **kwargs: Any) -> None:
            raise RuntimeError("database down")

        monkeypatch.setattr("app.infra.consumer.record_large_print", boom)
        producer = FakeProducer()
        engine = make_engine(
            rules=[
                rule_dict(
                    comparator="large_print_below",
                    threshold=-80_000.0,
                    window_seconds=300,
                )
            ],
            producer=producer,
        )

        await engine._process(large_print_payload(buy=False))

        assert len(producer.published) == 1

    async def test_redelivered_print_does_not_double_count(self) -> None:
        producer = FakeProducer()
        engine = make_engine(
            rules=[
                rule_dict(
                    comparator="large_print_above",
                    threshold=150_000.0,
                    window_seconds=300,
                )
            ],
            producer=producer,
        )

        await engine._process(large_print_payload(buy=True, price=50_000.0, size=2.0))
        # Same Kafka record delivered again: the history dedupes by identity, so
        # the window stays at 100k and the 150k rule still does not fire. A
        # double count would reach 200k and publish.
        await engine._process(large_print_payload(buy=True, price=50_000.0, size=2.0))

        assert producer.published == []


class TestRulePaperActions:
    async def test_action_trades_at_the_triggering_candle(self) -> None:
        producer = FakeProducer()
        engine = make_engine(
            [
                rule_dict(
                    threshold=50_000.0,
                    paper_action="buy",
                    paper_portfolio_id="paper-1",
                )
            ],
            producer=producer,
        )
        trader = FakePaperTrader()
        engine._paper_trader = trader  # type: ignore[assignment]

        await engine._process(candle_payload(close=51_000.0))

        trigger_id = producer.published[0][2]["id"]
        assert trader.calls == [
            {
                "tenant_id": "tenant-1",
                "portfolio_id": "paper-1",
                "side": "buy",
                "open_time_ms": 1_710_000_000_000,
                "close": 51_000.0,
                "trigger_id": trigger_id,
            }
        ]

    async def test_rule_without_an_action_does_not_trade(self) -> None:
        engine = make_engine([rule_dict(threshold=50_000.0)])
        trader = FakePaperTrader()
        engine._paper_trader = trader  # type: ignore[assignment]

        await engine._process(candle_payload(close=51_000.0))

        assert trader.calls == []

    async def test_funding_trigger_does_not_trade(self) -> None:
        from app.domain.derivatives import DerivativeSample

        producer = FakeProducer()
        engine = make_engine(
            [
                rule_dict(
                    comparator="funding_above",
                    threshold=0.00005,
                    paper_action="buy",
                    paper_portfolio_id="paper-1",
                )
            ],
            producer=producer,
        )
        trader = FakePaperTrader()
        engine._paper_trader = trader  # type: ignore[assignment]

        await engine.evaluate_funding(
            DerivativeSample(symbol="BTCUSDT", ts_ms=1, funding_rate=0.0001)
        )

        assert len(producer.published) == 1
        assert trader.calls == [], "a funding trigger has no candle price to fill at"

    async def test_a_paper_failure_does_not_suppress_the_alert(self) -> None:
        producer = FakeProducer()
        logger = FakeLogger()
        engine = make_engine(
            [
                rule_dict(
                    threshold=50_000.0,
                    paper_action="sell",
                    paper_portfolio_id="paper-1",
                )
            ],
            producer=producer,
            logger=logger,
        )
        engine._paper_trader = FailingPaperTrader()  # type: ignore[assignment]

        await engine._process(candle_payload(close=51_000.0))

        assert len(producer.published) == 1
        assert any(message["level"] == "exception" for message in logger.messages)


class TestImbalanceRules:
    async def test_above_rule_fires_when_bids_dominate(self) -> None:
        producer = FakeProducer()
        engine = make_engine(
            rules=[
                rule_dict(
                    comparator="book_imbalance_above",
                    threshold=0.5,
                    window_seconds=None,
                )
            ],
            producer=producer,
        )

        await engine._process(depth_payload(imbalance=0.6))

        assert len(producer.published) == 1
        _, key, trigger = producer.published[0]
        assert key == "BTCUSDT"
        assert trigger["comparator"] == "book_imbalance_above"
        assert trigger["current_value"] == pytest.approx(0.6)

    async def test_below_rule_fires_when_asks_dominate(self) -> None:
        producer = FakeProducer()
        engine = make_engine(
            rules=[
                rule_dict(
                    comparator="book_imbalance_below",
                    threshold=-0.5,
                    window_seconds=None,
                )
            ],
            producer=producer,
        )

        await engine._process(depth_payload(imbalance=-0.7))

        assert len(producer.published) == 1
        assert producer.published[0][2]["current_value"] == pytest.approx(-0.7)

    async def test_out_of_range_imbalance_is_ignored(self) -> None:
        producer = FakeProducer()
        engine = make_engine(
            rules=[
                rule_dict(
                    comparator="book_imbalance_above",
                    threshold=0.5,
                    window_seconds=None,
                )
            ],
            producer=producer,
        )

        await engine._process(depth_payload(imbalance=1.5))

        assert producer.published == []

    async def test_only_the_event_tenants_rules_are_considered(self) -> None:
        # The fake session applies the same tenant predicate the SQL carries:
        # depth history is tenant-scoped, so another tenant's rule can never
        # read this book.
        producer = FakeProducer()
        engine = make_engine(
            rules=[
                rule_dict(
                    id="rule-a",
                    tenant_id="tenant-1",
                    comparator="book_imbalance_above",
                    threshold=0.5,
                    window_seconds=None,
                ),
                rule_dict(
                    id="rule-b",
                    tenant_id="tenant-2",
                    comparator="book_imbalance_above",
                    threshold=0.5,
                    window_seconds=None,
                ),
            ],
            producer=producer,
            filter_fn=lambda rules: [
                rule for rule in rules if rule["tenant_id"] == "tenant-1"
            ],
        )

        await engine._process(depth_payload(tenant_id="tenant-1", imbalance=0.6))

        assert len(producer.published) == 1
        assert producer.published[0][2]["tenant_id"] == "tenant-1"
        assert producer.published[0][2]["rule_id"] == "rule-a"

    async def test_depth_event_persists_observation(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        recorded: list[dict[str, Any]] = []

        async def fake_record(*args: Any, **kwargs: Any) -> None:
            recorded.append(kwargs)

        monkeypatch.setattr("app.infra.consumer.record_imbalance", fake_record)
        engine = make_engine()

        await engine._process(depth_payload(imbalance=0.25))

        assert recorded == [
            {
                "tenant_id": "tenant-1",
                "symbol": "BTCUSDT",
                "ts_ms": 1_710_000_000_000,
                "imbalance": 0.25,
                "maxlen": engine._imbalances.maxlen,
            }
        ]

    async def test_imbalance_trigger_does_not_trade(self) -> None:
        producer = FakeProducer()
        engine = make_engine(
            rules=[
                rule_dict(
                    comparator="book_imbalance_above",
                    threshold=0.5,
                    window_seconds=None,
                    paper_action="buy",
                    paper_portfolio_id="paper-1",
                )
            ],
            producer=producer,
        )
        trader = FakePaperTrader()
        engine._paper_trader = trader  # type: ignore[assignment]

        await engine._process(depth_payload(imbalance=0.6))

        assert len(producer.published) == 1
        assert trader.calls == [], "a depth trigger has no candle price to fill at"


def test_is_snoozed_respects_future_and_past() -> None:
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    base = AlertRule(
        id="r1",
        tenant_id="t1",
        symbol="BTCUSDT",
        comparator=Comparator.ABOVE,
        threshold=1.0,
        status=AlertRuleStatus.ACTIVE,
        created_at=now,
        updated_at=now,
    )
    assert AlertEngine._is_snoozed(base, now) is False

    future = AlertRule(**{**base.__dict__, "snoozed_until": now + timedelta(hours=1)})
    assert AlertEngine._is_snoozed(future, now) is True

    past = AlertRule(**{**base.__dict__, "snoozed_until": now - timedelta(seconds=1)})
    assert AlertEngine._is_snoozed(past, now) is False
