"""Derivatives history: the stored-sample read and its route."""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import Any, Self

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.routes import router
from app.domain.derivatives import DerivativeSample
from app.infra.db import DerivativeSampleModel
from app.infra.derivatives_store import latest_samples, list_samples

DSN = os.getenv("TEST_POSTGRES_DSN") or os.getenv("POSTGRES_DSN")

TENANT = "11111111-1111-1111-1111-111111111111"


class StubSession:
    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        pass


def _row(**overrides: Any) -> SimpleNamespace:
    defaults: dict[str, Any] = {
        "symbol": "BTCUSDT",
        "ts_millis": 1_700_000_000_000,
        "funding_rate": 0.0001,
        "mark_price": 42_000.0,
        "open_interest": 12_345.0,
        "long_short_ratio": 1.75,
        "source": "binance",
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _app(
    monkeypatch: pytest.MonkeyPatch, calls: list[Any], rows: list[Any]
) -> FastAPI:
    application = FastAPI()
    application.include_router(router)
    application.state.session_factory = lambda: StubSession()

    async def fake_list_samples(
        session: Any, symbol: str, limit: int, since_ms: int | None = None
    ) -> list[Any]:
        calls.append((symbol, limit, since_ms))
        return rows

    monkeypatch.setattr(
        "app.infra.derivatives_store.list_samples", fake_list_samples
    )
    return application


@pytest.fixture
def headers() -> dict[str, str]:
    return {"X-Tenant-Id": TENANT}


class TestDerivativesRoute:
    async def test_returns_history_for_the_normalized_symbol(
        self, monkeypatch, headers
    ) -> None:
        calls: list[Any] = []
        application = _app(monkeypatch, calls, [_row()])
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/v1/derivatives",
                params={"symbol": "btcusdt", "limit": 5, "since_ms": 123},
                headers=headers,
            )

        assert resp.status_code == 200
        assert calls == [("BTCUSDT", 5, 123)]
        body = resp.json()
        assert body[0]["symbol"] == "BTCUSDT"
        assert body[0]["ts_ms"] == 1_700_000_000_000
        assert body[0]["annualized_funding_pct"] == pytest.approx(10.95)
        assert body[0]["open_interest"] == 12_345.0
        assert body[0]["long_short_ratio"] == 1.75

    async def test_requires_a_tenant(self, monkeypatch) -> None:
        application = _app(monkeypatch, [], [_row()])
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://test"
        ) as client:
            resp = await client.get("/v1/derivatives", params={"symbol": "BTCUSDT"})

        assert resp.status_code == 401

    async def test_rejects_an_oversized_limit(self, monkeypatch, headers) -> None:
        application = _app(monkeypatch, [], [])
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/v1/derivatives",
                params={"symbol": "BTCUSDT", "limit": 501},
                headers=headers,
            )

        assert resp.status_code == 422


class TestLatestSamples:
    async def test_keeps_only_the_newest_row_per_symbol(self) -> None:
        if not DSN:
            pytest.skip("no PostgreSQL DSN (set TEST_POSTGRES_DSN or POSTGRES_DSN)")
        engine = create_async_engine(DSN, pool_pre_ping=True)
        async with engine.begin() as connection:
            await connection.run_sync(DerivativeSampleModel.__table__.create, checkfirst=True)
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            await session.execute(delete(DerivativeSampleModel))
            for symbol, ts in (
                ("BTCUSDT", 100),
                ("BTCUSDT", 300),
                ("ETHUSDT", 400),
            ):
                session.add(
                    DerivativeSampleModel(
                        symbol=symbol,
                        ts_millis=ts,
                        funding_rate=0.1,
                        source="binance",
                    )
                )
            await session.commit()

            rows = await latest_samples(session)
            assert [(row.symbol, row.ts_ms) for row in rows] == [
                ("BTCUSDT", 300),
                ("ETHUSDT", 400),
            ]
            await session.execute(delete(DerivativeSampleModel))
            await session.commit()
        await engine.dispose()


class TestFundingArbitrageRoute:
    def _app(self, monkeypatch: pytest.MonkeyPatch, rows: list[Any]) -> FastAPI:
        application = FastAPI()
        application.include_router(router)
        application.state.session_factory = lambda: StubSession()

        async def fake_latest(session: Any, limit: int = 200) -> list[Any]:
            return rows

        monkeypatch.setattr(
            "app.infra.derivatives_store.latest_samples", fake_latest
        )
        return application

    async def test_ranks_by_absolute_funding(self, monkeypatch, headers) -> None:
        rows = [
            DerivativeSample("BTCUSDT", 2, 0.0001, mark_price=42_000.0),
            DerivativeSample("ETHUSDT", 3, -0.0004, mark_price=2_200.0),
            DerivativeSample("SOLUSDT", 4, 0.0002),
        ]
        application = self._app(monkeypatch, rows)
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://test"
        ) as client:
            resp = await client.get("/v1/funding-arbitrage", headers=headers)

        assert resp.status_code == 200
        body = resp.json()
        assert [row["symbol"] for row in body] == [
            "ETHUSDT",
            "SOLUSDT",
            "BTCUSDT",
        ]
        assert body[0]["annualized_funding_pct"] == pytest.approx(-43.8)
        assert body[0]["mark_price"] == 2_200.0

    async def test_requires_a_tenant(self, monkeypatch) -> None:
        application = self._app(monkeypatch, [])
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://test"
        ) as client:
            resp = await client.get("/v1/funding-arbitrage")

        assert resp.status_code == 401

    async def test_rejects_an_oversized_limit(self, monkeypatch, headers) -> None:
        application = self._app(monkeypatch, [])
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/v1/funding-arbitrage", params={"limit": 201}, headers=headers
            )

        assert resp.status_code == 422

    async def test_export_csv_and_json(self, monkeypatch, headers) -> None:
        rows = [
            DerivativeSample("ETHUSDT", 3, -0.0004, mark_price=2_200.0),
            DerivativeSample("BTCUSDT", 2, 0.0001, mark_price=42_000.0),
        ]
        application = self._app(monkeypatch, rows)
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://test"
        ) as client:
            csv_resp = await client.get(
                "/v1/funding-arbitrage/export",
                params={"format": "csv"},
                headers=headers,
            )
            assert csv_resp.status_code == 200
            assert "text/csv" in csv_resp.headers["content-type"]
            lines = csv_resp.text.strip().splitlines()
            assert lines[0].startswith("symbol,ts_ms,funding_rate")
            assert lines[1].startswith("ETHUSDT,")

            json_resp = await client.get(
                "/v1/funding-arbitrage/export",
                params={"format": "json"},
                headers=headers,
            )
            assert json_resp.status_code == 200
            body = json_resp.json()
            assert [row["symbol"] for row in body] == ["ETHUSDT", "BTCUSDT"]


class TestListSamples:
    async def test_orders_the_newest_page_oldest_first_and_filters(self) -> None:
        if not DSN:
            pytest.skip("no PostgreSQL DSN (set TEST_POSTGRES_DSN or POSTGRES_DSN)")
        engine = create_async_engine(DSN, pool_pre_ping=True)
        async with engine.begin() as connection:
            await connection.run_sync(DerivativeSampleModel.__table__.create, checkfirst=True)
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            await session.execute(delete(DerivativeSampleModel))
            for symbol, ts in (
                ("BTCUSDT", 100),
                ("BTCUSDT", 300),
                ("BTCUSDT", 200),
                ("ETHUSDT", 400),
            ):
                session.add(
                    DerivativeSampleModel(
                        symbol=symbol,
                        ts_millis=ts,
                        funding_rate=0.1,
                        source="binance",
                    )
                )
            await session.commit()

            rows = await list_samples(session, "BTCUSDT", 2)
            assert [row.ts_millis for row in rows] == [200, 300]

            rows = await list_samples(session, "BTCUSDT", 10, since_ms=200)
            assert [row.ts_millis for row in rows] == [200, 300]
            await session.execute(delete(DerivativeSampleModel))
            await session.commit()
        await engine.dispose()
