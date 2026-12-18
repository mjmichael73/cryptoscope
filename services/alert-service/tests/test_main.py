"""Lifespan wiring and the notification dispatcher factory."""

from __future__ import annotations

import asyncio

from app import main as main_module
from app.infra.notify import (
    EmailChannel,
    NotificationDispatcher,
    SlackWebhookChannel,
    TelegramChannel,
    WebhookChannel,
)
from app.main import _build_dispatcher, create_app
from app.settings import Settings


class FakeLogger:
    def info(self, *args, **kwargs) -> None:
        pass

    def warning(self, *args, **kwargs) -> None:
        pass

    def error(self, *args, **kwargs) -> None:
        pass

    def exception(self, *args, **kwargs) -> None:
        pass


class FakeEngine:
    def __init__(self) -> None:
        self.disposed = False

    async def dispose(self) -> None:
        self.disposed = True


class FakeKafka:
    def __init__(self) -> None:
        self.started = False
        self.stopped = False

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True


def _patch_lifespan(monkeypatch, *, load_error: Exception | None = None):
    engine = FakeEngine()
    consumer, producer = FakeKafka(), FakeKafka()
    workers = []

    class FakeWorker:
        def __init__(self, *args, **kwargs):
            self.cancelled = False
            workers.append(self)

        async def run(self):
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                self.cancelled = True
                raise

        async def send_market_digest(self, tenant_id, text):
            return True

    async def load_recent(*args):
        if load_error is not None:
            raise load_error
        return []

    monkeypatch.setattr(main_module, "build_engine", lambda dsn: engine)
    monkeypatch.setattr(main_module, "build_session_factory", lambda eng: "factory")
    monkeypatch.setattr(main_module, "JsonConsumer", lambda *a, **k: consumer)
    monkeypatch.setattr(main_module, "JsonProducer", lambda *a, **k: producer)
    monkeypatch.setattr(
        main_module, "_build_dispatcher", lambda settings: NotificationDispatcher()
    )
    monkeypatch.setattr(main_module, "AlertEngine", FakeWorker)
    monkeypatch.setattr(main_module, "BackfillWorker", FakeWorker)
    monkeypatch.setattr(main_module, "BacktestWorker", FakeWorker)
    monkeypatch.setattr(main_module, "NotificationWorker", FakeWorker)
    monkeypatch.setattr(main_module, "MarketDigestWorker", FakeWorker)
    monkeypatch.setattr(main_module, "load_recent", load_recent)
    monkeypatch.setattr(main_module, "setup_tracing", lambda *a, **k: None)
    monkeypatch.setattr(main_module, "configure_logging", lambda *a: FakeLogger())
    return engine, consumer, producer, workers


def test_build_dispatcher_adds_each_configured_channel() -> None:
    settings = Settings(
        smtp_host="smtp",
        smtp_from="alerts@example.com",
        smtp_to="a@example.com, b@example.com",
        slack_webhook_url="https://slack.example/hook",
        telegram_bot_token="token",
        telegram_chat_id="42",
        webhook_url="https://hook.example",
        webhook_auth_header="Bearer t",
    )

    channels = _build_dispatcher(settings)._channels

    assert [type(channel) for channel in channels] == [
        EmailChannel,
        SlackWebhookChannel,
        TelegramChannel,
        WebhookChannel,
    ]
    assert channels[0].to_addrs == ["a@example.com", "b@example.com"]
    assert channels[3].headers == {"Authorization": "Bearer t"}


def test_build_dispatcher_is_empty_without_configuration() -> None:
    assert _build_dispatcher(Settings())._channels == []


async def test_lifespan_wires_state_and_starts_workers(monkeypatch) -> None:
    engine, consumer, producer, workers = _patch_lifespan(monkeypatch)
    app = create_app(Settings())

    async with app.router.lifespan_context(app):
        await asyncio.sleep(0)  # let the worker tasks start before shutdown cancels them
        assert app.state.session_factory == "factory"
        assert app.state.price_history is not None
        assert app.state.backfill_worker is workers[1]
        assert app.state.backtest_worker is workers[2]
        assert app.state.notification_worker is workers[3]
        assert consumer.started and producer.started

    assert consumer.stopped and producer.stopped
    assert engine.disposed
    assert all(worker.cancelled for worker in workers[1:])


async def test_lifespan_survives_a_history_restore_failure(monkeypatch) -> None:
    _patch_lifespan(monkeypatch, load_error=RuntimeError("db down"))
    app = create_app(Settings())

    async with app.router.lifespan_context(app):
        assert app.state.price_history is not None
