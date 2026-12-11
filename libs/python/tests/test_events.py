from cryptoscope_shared.events import (
    ALERT_RULE_DELETED,
    WATCHLIST_CREATED,
    WATCHLIST_DELETED,
    WATCHLIST_UPDATED,
    DomainEvent,
)


def test_new_event_type_constants():
    assert WATCHLIST_UPDATED == "watchlist_updated"
    assert WATCHLIST_DELETED == "watchlist_deleted"
    assert ALERT_RULE_DELETED == "alert_rule_deleted"
    assert WATCHLIST_CREATED == "watchlist_created"  # existing, unchanged


def test_domain_event_sets_timestamp_by_default():
    event = DomainEvent(event_type="candle_updated", tenant_id="t1", data={"symbol": "BTCUSDT"})
    assert event.timestamp > 0


def test_domain_event_keeps_explicit_timestamp():
    event = DomainEvent(event_type="x", tenant_id="t1", data={}, timestamp=123)
    assert event.timestamp == 123


def test_domain_event_message_shape():
    event = DomainEvent(
        event_type="x", tenant_id="t1", data={"a": 1}, aggregate_id="agg", timestamp=5
    )
    assert event.to_message() == {
        "event_type": "x",
        "aggregate_id": "agg",
        "tenant_id": "t1",
        "data": {"a": 1},
        "timestamp": 5,
    }
