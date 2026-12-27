"""Replay practice trading: service rules, tenant scoping, and routes."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.domain.commands import (
    CloseReplaySession,
    CreateReplaySession,
    PlaceReplayOrder,
)
from app.domain.errors import NotFoundError, ValidationError
from app.domain.service import CommandService
from tests.conftest import TENANT_ID

TENANT = TENANT_ID
OTHER_TENANT = "22222222-2222-2222-2222-222222222222"
HEADERS = {"X-Tenant-Id": TENANT, "X-Tenant-Slug": "test"}


def create_command(**overrides: object) -> CreateReplaySession:
    values: dict[str, object] = {
        "tenant_id": TENANT,
        "idempotency_key": "replay-key",
        "symbol": " btcusdt ",
        "interval": "1m",
        "initial_equity": 1000.0,
    }
    values.update(overrides)
    return CreateReplaySession(**values)  # type: ignore[arg-type]


def order(
    session_id: str, side: str, price: float, time_ms: int, **overrides: object
) -> PlaceReplayOrder:
    values: dict[str, object] = {
        "tenant_id": TENANT,
        "session_id": session_id,
        "side": side,
        "price": price,
        "time_ms": time_ms,
        "size": 2.0,
    }
    values.update(overrides)
    return PlaceReplayOrder(**values)  # type: ignore[arg-type]


class TestReplayService:
    async def test_create_normalizes_and_starts_flat(self, repo, publisher) -> None:
        session_id = await CommandService(repo, publisher).create_replay_session(
            create_command()
        )

        session = repo.replay_sessions[session_id]
        assert session.symbol == "BTCUSDT"
        assert session.interval == "1m"
        assert session.initial_equity == session.cash == 1000.0
        assert session.realized_pnl == 0.0
        assert session.status == "active"

    async def test_create_is_idempotent(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        first = await service.create_replay_session(create_command())
        second = await service.create_replay_session(create_command())

        assert first == second
        assert len(repo.replay_sessions) == 1

    async def test_buy_then_sell_round_trip(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        session_id = await service.create_replay_session(create_command())

        await service.place_replay_order(order(session_id, "buy", 100.0, 1000))
        position = repo.replay_positions[
            next(iter(repo.replay_positions))
        ]
        assert position.size == 2.0
        assert position.entry_price == 100.0
        assert repo.replay_sessions[session_id].cash == 800.0

        await service.place_replay_order(
            order(session_id, "sell", 110.0, 2000, size=None)
        )
        session = repo.replay_sessions[session_id]
        assert session.cash == 1020.0
        assert session.realized_pnl == pytest.approx(20.0)
        assert session.last_price == 110.0
        assert position.status == "closed"
        assert position.pnl == pytest.approx(20.0)
        assert [f.side for f in repo.replay_fills] == ["buy", "sell"]
        assert repo.replay_fills[-1].reason == "exit"

    async def test_buying_again_averages_the_entry(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        session_id = await service.create_replay_session(create_command())

        await service.place_replay_order(order(session_id, "buy", 100.0, 1000))
        await service.place_replay_order(
            order(session_id, "buy", 120.0, 2000, size=1.0)
        )

        position = next(iter(repo.replay_positions.values()))
        assert position.size == 3.0
        assert position.entry_price == pytest.approx((200 + 120) / 3)
        assert repo.replay_sessions[session_id].cash == pytest.approx(680.0)

    @pytest.mark.parametrize(
        ("mutate", "message"),
        [
            (lambda session_id: order(session_id, "buy", 0, 1000), "price must be positive"),
            (lambda session_id: order(session_id, "buy", 1.0, 1000, size=0), "size must be positive"),
            (lambda session_id: order(session_id, "hold", 1.0, 1000), "side must be buy or sell"),
            (lambda session_id: order(session_id, "sell", 1.0, 1000), "no open position"),
        ],
    )
    async def test_invalid_orders_are_rejected(
        self, repo, publisher, mutate, message: str
    ) -> None:
        service = CommandService(repo, publisher)
        session_id = await service.create_replay_session(create_command())

        with pytest.raises(ValidationError, match=message):
            await service.place_replay_order(mutate(session_id))

    async def test_insufficient_cash_and_oversell_are_rejected(
        self, repo, publisher
    ) -> None:
        service = CommandService(repo, publisher)
        session_id = await service.create_replay_session(create_command())

        with pytest.raises(ValidationError, match="insufficient cash"):
            await service.place_replay_order(
                order(session_id, "buy", 100.0, 1000, size=11.0)
            )

        await service.place_replay_order(order(session_id, "buy", 100.0, 1000))
        with pytest.raises(ValidationError, match="exceeds the open position"):
            await service.place_replay_order(
                order(session_id, "sell", 100.0, 2000, size=3.0)
            )

    async def test_order_cannot_travel_backwards_in_replay_time(
        self, repo, publisher
    ) -> None:
        service = CommandService(repo, publisher)
        session_id = await service.create_replay_session(create_command())
        await service.place_replay_order(order(session_id, "buy", 100.0, 5000))

        with pytest.raises(ValidationError, match="precedes the replay clock"):
            await service.place_replay_order(order(session_id, "buy", 100.0, 4999))

    async def test_closed_session_rejects_orders(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        session_id = await service.create_replay_session(create_command())
        await service.place_replay_order(order(session_id, "buy", 100.0, 1000))
        await service.close_replay_session(
            CloseReplaySession(
                tenant_id=TENANT, session_id=session_id, price=105.0, time_ms=2000
            )
        )

        session = repo.replay_sessions[session_id]
        assert session.status == "closed"
        assert session.cash == pytest.approx(1010.0)
        assert session.realized_pnl == pytest.approx(10.0)
        with pytest.raises(ValidationError, match="closed"):
            await service.place_replay_order(order(session_id, "buy", 105.0, 3000))

    async def test_sessions_are_tenant_scoped(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        session_id = await service.create_replay_session(create_command())

        with pytest.raises(NotFoundError):
            await service.get_replay_session(OTHER_TENANT, session_id)
        with pytest.raises(NotFoundError):
            await service.place_replay_order(
                PlaceReplayOrder(
                    tenant_id=OTHER_TENANT,
                    session_id=session_id,
                    side="buy",
                    price=1.0,
                    time_ms=0,
                    size=1.0,
                )
            )
        with pytest.raises(NotFoundError):
            await service.close_replay_session(
                CloseReplaySession(
                    tenant_id=OTHER_TENANT, session_id=session_id, price=1.0, time_ms=0
                )
            )
        assert await service.list_replay_sessions(OTHER_TENANT) == []

    async def test_costs_are_booked_on_each_fill(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        session_id = await service.create_replay_session(
            create_command(fee_bps=10.0, slippage_bps=10.0)
        )

        await service.place_replay_order(order(session_id, "buy", 100.0, 1000))
        session = repo.replay_sessions[session_id]
        position = next(iter(repo.replay_positions.values()))
        buy = repo.replay_fills[0]
        assert buy.raw_price == 100.0
        assert buy.price == pytest.approx(100.1)
        assert buy.fee == pytest.approx(200.2 * 0.001)
        assert position.entry_price == pytest.approx(100.1 * 1.001)
        assert session.cash == pytest.approx(1_000.0 - 200.2 - 0.2002)

        await service.place_replay_order(
            order(session_id, "sell", 110.0, 2000, size=None)
        )
        sell = repo.replay_fills[1]
        assert sell.raw_price == 110.0
        assert sell.price == pytest.approx(109.89)
        assert sell.fee == pytest.approx(2 * 109.89 * 0.001)
        # Realized PnL is net: with the book flat it equals the cash change.
        assert session.realized_pnl == pytest.approx(session.cash - 1_000.0)

    async def test_costs_count_toward_the_cash_check(self, repo, publisher) -> None:
        service = CommandService(repo, publisher)
        session_id = await service.create_replay_session(create_command(fee_bps=100.0))

        with pytest.raises(ValidationError, match="insufficient cash"):
            await service.place_replay_order(
                order(session_id, "buy", 100.0, 1000, size=10.0)
            )


class TestReplayRoutes:
    async def test_create_trade_and_close(self, client: AsyncClient) -> None:
        headers = {**HEADERS, "Idempotency-Key": "route-replay"}
        payload = {"symbol": "btcusdt", "interval": "1m", "initial_equity": 1000}
        first = await client.post("/v1/replay-sessions", headers=headers, json=payload)
        second = await client.post("/v1/replay-sessions", headers=headers, json=payload)
        assert first.status_code == second.status_code == 201
        session_id = first.json()["id"]
        assert second.json()["id"] == session_id

        listing = await client.get("/v1/replay-sessions", headers=HEADERS)
        assert listing.status_code == 200
        assert [row["id"] for row in listing.json()] == [session_id]

        bought = await client.post(
            f"/v1/replay-sessions/{session_id}/orders",
            headers=HEADERS,
            json={"side": "buy", "price": 100, "time_ms": 1000, "size": 2},
        )
        assert bought.status_code == 200
        body = bought.json()
        assert body["open_position"]["size"] == 2
        assert body["cash"] == 800
        assert body["equity"] == 1000

        sold = await client.post(
            f"/v1/replay-sessions/{session_id}/orders",
            headers=HEADERS,
            json={"side": "sell", "price": 110, "time_ms": 2000},
        )
        assert sold.status_code == 200
        assert sold.json()["open_position"] is None
        assert sold.json()["realized_pnl"] == pytest.approx(20)
        assert [fill["side"] for fill in sold.json()["fills"]] == ["buy", "sell"]

        closed = await client.post(
            f"/v1/replay-sessions/{session_id}/close",
            headers=HEADERS,
            json={"price": 110, "time_ms": 3000},
        )
        assert closed.status_code == 200
        assert closed.json()["status"] == "closed"

        one = await client.get(f"/v1/replay-sessions/{session_id}", headers=HEADERS)
        assert one.status_code == 200
        assert one.json()["status"] == "closed"

    async def test_create_records_costs(self, client: AsyncClient) -> None:
        created = await client.post(
            "/v1/replay-sessions",
            headers={**HEADERS, "Idempotency-Key": "route-costs"},
            json={"symbol": "BTCUSDT", "fee_bps": 5, "slippage_bps": 2},
        )
        session_id = created.json()["id"]

        one = await client.get(f"/v1/replay-sessions/{session_id}", headers=HEADERS)
        assert one.json()["fee_bps"] == 5
        assert one.json()["slippage_bps"] == 2

        bought = await client.post(
            f"/v1/replay-sessions/{session_id}/orders",
            headers=HEADERS,
            json={"side": "buy", "price": 100, "time_ms": 1000, "size": 1},
        )
        fill = bought.json()["fills"][0]
        assert fill["raw_price"] == 100
        assert fill["fee"] > 0

    async def test_another_tenant_gets_not_found(self, client: AsyncClient) -> None:
        created = await client.post(
            "/v1/replay-sessions",
            headers={**HEADERS, "Idempotency-Key": "tenant-replay"},
            json={"symbol": "BTCUSDT"},
        )
        session_id = created.json()["id"]
        other = {"X-Tenant-Id": OTHER_TENANT, "X-Tenant-Slug": "other"}

        assert (
            await client.get(f"/v1/replay-sessions/{session_id}", headers=other)
        ).status_code == 404
        assert (
            await client.post(
                f"/v1/replay-sessions/{session_id}/orders",
                headers=other,
                json={"side": "buy", "price": 1, "time_ms": 0, "size": 1},
            )
        ).status_code == 404
        assert (
            await client.post(
                f"/v1/replay-sessions/{session_id}/close",
                headers=other,
                json={"price": 1, "time_ms": 0},
            )
        ).status_code == 404

    async def test_create_requires_tenant_and_idempotency_key(
        self, client: AsyncClient
    ) -> None:
        payload = {"symbol": "BTCUSDT"}
        assert (
            await client.post("/v1/replay-sessions", json=payload)
        ).status_code == 401
        assert (
            await client.post("/v1/replay-sessions", headers=HEADERS, json=payload)
        ).status_code == 400

    async def test_invalid_session_and_order_are_rejected(
        self, client: AsyncClient
    ) -> None:
        bad = await client.post(
            "/v1/replay-sessions",
            headers={**HEADERS, "Idempotency-Key": "bad-replay"},
            json={"symbol": "BTCUSDT", "interval": "2m"},
        )
        assert bad.status_code == 422

        created = await client.post(
            "/v1/replay-sessions",
            headers={**HEADERS, "Idempotency-Key": "bad-order"},
            json={"symbol": "BTCUSDT"},
        )
        session_id = created.json()["id"]
        assert (
            await client.post(
                f"/v1/replay-sessions/{session_id}/orders",
                headers=HEADERS,
                json={"side": "buy", "price": 0, "time_ms": 0, "size": 1},
            )
        ).status_code == 422
        assert (
            await client.post(
                f"/v1/replay-sessions/{session_id}/orders",
                headers=HEADERS,
                json={"side": "sell", "price": 1, "time_ms": 0},
            )
        ).status_code == 422

    async def test_delete_replay_session_removes_it(self, client: AsyncClient) -> None:
        created = await client.post(
            "/v1/replay-sessions",
            headers={**HEADERS, "Idempotency-Key": "del-replay"},
            json={"symbol": "BTCUSDT"},
        )
        assert created.status_code == 201
        session_id = created.json()["id"]

        deleted = await client.delete(
            f"/v1/replay-sessions/{session_id}", headers=HEADERS
        )
        assert deleted.status_code == 204

        listed = await client.get("/v1/replay-sessions", headers=HEADERS)
        assert listed.status_code == 200
        assert all(row["id"] != session_id for row in listed.json())

        missing = await client.delete(
            f"/v1/replay-sessions/{session_id}", headers=HEADERS
        )
        assert missing.status_code == 404
