"""Infrastructure seams: lifespan wiring, publisher, db factory, settings, deps."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import main as main_module
from app.api.deps import require_idempotency_key
from app.domain import events
from app.infra.db import build_engine, build_session_factory
from app.infra.publisher import KafkaEventPublisher
from app.main import create_app
from app.settings import Settings


class FakeProducer:
    def __init__(self) -> None:
        self.started = False
        self.stopped = False
        self.published: list[tuple] = []

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    async def publish(self, topic, key, message) -> None:
        self.published.append((topic, key, message))


class FakeEngine:
    def __init__(self) -> None:
        self.disposed = False

    async def dispose(self) -> None:
        self.disposed = True


async def test_lifespan_wires_and_cleans_up(monkeypatch):
    producer = FakeProducer()
    engine = FakeEngine()
    factory = object()
    monkeypatch.setattr(main_module, "build_engine", lambda dsn: engine)
    monkeypatch.setattr(main_module, "build_session_factory", lambda eng: factory)
    monkeypatch.setattr(main_module, "JsonProducer", lambda *args, **kwargs: producer)
    monkeypatch.setattr(main_module, "setup_tracing", lambda *args, **kwargs: None)
    app = create_app(Settings())

    async with app.router.lifespan_context(app):
        assert app.state.session_factory is factory
        assert isinstance(app.state.publisher, KafkaEventPublisher)
        assert producer.started

    assert producer.stopped
    assert engine.disposed


async def test_publisher_uses_the_event_type_as_key():
    producer = FakeProducer()
    publisher = KafkaEventPublisher(producer, "domain.events")
    event = events.watchlist_created("tenant-1", "wl-1", "Majors", ["BTCUSDT"])

    await publisher.publish(event)

    assert producer.published == [
        ("domain.events", f"tenant-1:{event.event_type}", event.to_message())
    ]


async def test_build_engine_and_session_factory():
    engine = build_engine("sqlite+aiosqlite://")
    factory = build_session_factory(engine)

    assert isinstance(factory, async_sessionmaker)
    async with factory() as session:
        assert isinstance(session, AsyncSession)
    await engine.dispose()


@pytest.mark.parametrize(
    ("dsn", "expected"),
    [
        ("postgres://u:p@h:5432/db", "postgresql+asyncpg://u:p@h:5432/db"),
        ("postgresql://u:p@h:5432/db", "postgresql+asyncpg://u:p@h:5432/db"),
        (
            "postgresql://u:p@h:5432/db?sslmode=require",
            "postgresql+asyncpg://u:p@h:5432/db",
        ),
        ("postgresql+asyncpg://u:p@h:5432/db", "postgresql+asyncpg://u:p@h:5432/db"),
    ],
)
def test_sqlalchemy_dsn_normalizes_libpq_urls(dsn, expected):
    assert Settings(postgres_dsn=dsn).sqlalchemy_dsn == expected


async def test_require_idempotency_key():
    assert await require_idempotency_key("key-1") == "key-1"

    with pytest.raises(HTTPException) as raised:
        await require_idempotency_key("")

    assert raised.value.status_code == 400
    assert raised.value.detail == "missing Idempotency-Key header"
