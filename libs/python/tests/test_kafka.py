from __future__ import annotations

import json

import pytest

from cryptoscope_shared import kafka
from cryptoscope_shared.kafka import JsonConsumer, JsonProducer


class _FakeProducer:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.sent = []
        self.stopped = False

    async def start(self):
        pass

    async def send_and_wait(self, topic, key, value):
        self.sent.append((topic, key, value))

    async def stop(self):
        self.stopped = True


class _FakeMessage:
    key = b"BTCUSDT"
    value = b'{"price": 1.5}'


class _FakeConsumer:
    def __init__(self, messages):
        self._messages = list(messages)
        self.commits = 0

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._messages:
            raise StopAsyncIteration
        return self._messages.pop(0)

    async def commit(self):
        self.commits += 1


def test_json_producer_init() -> None:
    producer = JsonProducer(["localhost:9092"])
    assert producer._brokers == ["localhost:9092"]
    assert producer._producer is None


def test_json_producer_multiple_brokers() -> None:
    producer = JsonProducer(["broker1:9092", "broker2:9092"])
    assert len(producer._brokers) == 2


@pytest.mark.asyncio
async def test_json_producer_start_stop() -> None:
    producer = JsonProducer(["localhost:9092"])
    assert producer._producer is None


@pytest.mark.asyncio
async def test_json_producer_publish_fails_if_not_started() -> None:
    producer = JsonProducer(["localhost:9092"])
    with pytest.raises(AssertionError, match="producer not started"):
        await producer.publish("topic", "key", {"data": 1})


@pytest.mark.asyncio
async def test_producer_start_publish_stop(monkeypatch) -> None:
    holder = {}

    def factory(**kwargs):
        holder["producer"] = _FakeProducer(**kwargs)
        return holder["producer"]

    monkeypatch.setattr(kafka, "AIOKafkaProducer", factory)
    producer = JsonProducer(["broker:9092"])
    await producer.start()

    fake = holder["producer"]
    assert fake.kwargs["enable_idempotence"] is True
    assert fake.kwargs["acks"] == "all"

    await producer.publish("market.ticks.raw", "BTCUSDT", {"price": 1.5})
    topic, key, value = fake.sent[0]
    assert topic == "market.ticks.raw"
    assert key == b"BTCUSDT"
    assert json.loads(value) == {"price": 1.5}

    await producer.stop()
    assert fake.stopped


def test_consumer_disables_auto_commit(monkeypatch) -> None:
    captured = {}

    def factory(topic, **kwargs):
        captured["topic"] = topic
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(kafka, "AIOKafkaConsumer", factory)
    JsonConsumer(["broker:9092"], "domain.events", "alert-service")

    assert captured["topic"] == "domain.events"
    assert captured["group_id"] == "alert-service"
    assert captured["enable_auto_commit"] is False
    assert captured["auto_offset_reset"] == "earliest"


@pytest.mark.asyncio
async def test_consumer_messages_yield_then_commit() -> None:
    consumer = JsonConsumer(["broker:9092"], "domain.events", "group")
    fake = _FakeConsumer([_FakeMessage(), _FakeMessage()])
    consumer._consumer = fake

    received = [message async for message in consumer.messages()]

    assert received == [("BTCUSDT", {"price": 1.5}), ("BTCUSDT", {"price": 1.5})]
    assert fake.commits == 2
