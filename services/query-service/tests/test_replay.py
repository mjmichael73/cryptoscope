"""Replay: pacing rules, validation, and the SSE route."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import replay
from app.domain.errors import ValidationError
from app.domain.models import Candle, LargePrint
from app.domain.service import QueryService
from app.main import create_app
from tests.conftest import TENANT_ID, FakeReadRepository

START_MS = 1_700_000_000_000


def candle(open_time_ms: int, close: float = 100.0) -> Candle:
    return Candle(
        open_time_ms=open_time_ms,
        open=close,
        high=close,
        low=close,
        close=close,
        volume=1.0,
        buy_volume=0.5,
    )


def print_(ts_ms: int, price: float = 100.0) -> LargePrint:
    return LargePrint(ts_ms=ts_ms, price=price, size=1.0, buy=True, notional=price)


class TestReplayPlan:
    def test_orders_events_in_time_and_candle_first_on_a_tie(self) -> None:
        events = replay.plan(
            [candle(START_MS + 60_000)],
            [print_(START_MS), print_(START_MS + 60_000)],
            speed=1,
        )
        assert [event.kind for event in events] == ["print", "candle", "print"]
        assert [event.at_ms for event in events] == [
            START_MS,
            START_MS + 60_000,
            START_MS + 60_000,
        ]

    def test_scales_gaps_by_speed(self) -> None:
        events = replay.plan(
            [candle(START_MS), candle(START_MS + 120_000)], [], speed=60
        )
        assert events[0].delay_ms == 0
        # 120 s of market time at 60x is 2 s of real time.
        assert events[1].delay_ms == 2_000

    def test_caps_an_idle_gap(self) -> None:
        events = replay.plan(
            [candle(START_MS), candle(START_MS + 24 * 3600 * 1000)], [], speed=1
        )
        assert events[1].delay_ms == replay.MAX_GAP_MS

    def test_rejects_an_unsupported_speed(self) -> None:
        with pytest.raises(ValueError, match="speed"):
            replay.plan([], [], speed=replay.MAX_SPEED + 1)

    def test_interleaves_trigger_after_its_candle(self) -> None:
        events = replay.plan(
            [candle(START_MS), candle(START_MS + 60_000)],
            [],
            speed=1,
            trigger_ms=[START_MS, START_MS + 60_000],
        )
        assert [event.kind for event in events] == [
            "candle",
            "trigger",
            "candle",
            "trigger",
        ]
        assert [event.at_ms for event in events] == [
            START_MS,
            START_MS,
            START_MS + 60_000,
            START_MS + 60_000,
        ]

    def test_dedupes_and_sorts_trigger_markers(self) -> None:
        events = replay.plan(
            [], [], speed=1, trigger_ms=[START_MS + 10, START_MS, START_MS + 10]
        )
        assert [event.at_ms for event in events] == [START_MS, START_MS + 10]

    def test_rejects_too_many_trigger_markers(self) -> None:
        too_many = list(range(replay.MAX_REPLAY_TRIGGERS + 1))
        with pytest.raises(ValueError, match="trigger"):
            replay.plan([], [], speed=1, trigger_ms=too_many)


class TestReplayService:
    async def test_reads_the_caller_tenant_window(self) -> None:
        repo = FakeReadRepository(
            candles=[candle(START_MS)],
            prints=[print_(START_MS + 1_000)],
        )
        service = QueryService(repo)
        events = await service.replay(
            TENANT_ID, "btcusdt", "1m", START_MS, START_MS + 120_000, speed=10
        )

        assert repo.calls[0][:3] == (TENANT_ID, "BTCUSDT", "1m")
        assert repo.print_calls[0][:2] == (TENANT_ID, "BTCUSDT")
        assert [event.kind for event in events] == ["candle", "print"]

    async def test_rejects_a_reversed_window(self) -> None:
        service = QueryService(FakeReadRepository())
        with pytest.raises(ValidationError, match="from_ms"):
            await service.replay(TENANT_ID, "BTCUSDT", "1m", 10, 5)

    async def test_rejects_an_oversized_range(self) -> None:
        many = [candle(START_MS + i) for i in range(replay.MAX_REPLAY_EVENTS + 1)]
        service = QueryService(FakeReadRepository(candles=many))
        with pytest.raises(ValidationError, match="too many events"):
            await service.replay(
                TENANT_ID, "BTCUSDT", "1m", START_MS, START_MS + 10**9
            )

    async def test_rejects_an_unsupported_interval(self) -> None:
        service = QueryService(FakeReadRepository())
        with pytest.raises(ValidationError, match="interval"):
            await service.replay(TENANT_ID, "BTCUSDT", "2m", 0, 1)

    async def test_passes_trigger_markers_into_the_timeline(self) -> None:
        repo = FakeReadRepository(candles=[candle(START_MS)])
        service = QueryService(repo)
        events = await service.replay(
            TENANT_ID, "BTCUSDT", "1m", START_MS, START_MS + 60_000, 10, [START_MS]
        )
        assert [event.kind for event in events] == ["candle", "trigger"]


@pytest.fixture
def headers() -> dict[str, str]:
    return {"X-Tenant-Id": TENANT_ID, "X-Tenant-Slug": "test"}


class TestReplayRoute:
    def _app(self) -> Any:
        app = create_app()
        app.state.query_service = QueryService(
            FakeReadRepository(
                candles=[candle(START_MS), candle(START_MS + 60_000)],
                prints=[print_(START_MS + 30_000)],
            )
        )
        return app

    async def test_streams_started_events_and_finished(self, headers) -> None:
        app = self._app()
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            async with client.stream(
                "GET",
                "/v1/replay",
                params={
                    "symbol": "BTCUSDT",
                    "interval": "1m",
                    "from_ms": START_MS,
                    "to_ms": START_MS + 120_000,
                    # A fast speed keeps the paced sleeps in the test tiny.
                    "speed": 1000,
                },
                headers=headers,
            ) as response:
                assert response.status_code == 200
                assert response.headers["content-type"].startswith("text/event-stream")
                body = "".join([chunk async for chunk in response.aiter_text()])

        assert "event: replay_started" in body
        assert body.count("event: candle") == 2
        assert body.count("event: print") == 1
        assert "event: replay_finished" in body
        # Candles and prints keep their time order inside the stream.
        assert body.index("event: candle") < body.index("event: print") < body.index("event: candle", body.index("event: print"))

    async def test_requires_a_tenant(self) -> None:
        app = self._app()
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/v1/replay", params={"symbol": "BTCUSDT"})
        assert resp.status_code == 401

    async def test_streams_trigger_markers(self, headers) -> None:
        app = self._app()
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            async with client.stream(
                "GET",
                "/v1/replay",
                params={
                    "symbol": "BTCUSDT",
                    "interval": "1m",
                    "from_ms": START_MS,
                    "to_ms": START_MS + 120_000,
                    "speed": 1000,
                    "triggers": f"{START_MS},{START_MS + 60_000}",
                },
                headers=headers,
            ) as response:
                assert response.status_code == 200
                body = "".join([chunk async for chunk in response.aiter_text()])

        assert body.count("event: trigger") == 2
        # A trigger follows the candle it was derived from.
        assert body.index("event: candle") < body.index("event: trigger")

    async def test_rejects_malformed_trigger_markers(self, headers) -> None:
        app = self._app()
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/v1/replay",
                params={"symbol": "BTCUSDT", "triggers": "abc,10"},
                headers=headers,
            )
        assert resp.status_code == 422
