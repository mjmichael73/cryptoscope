"""Market digest: mover ranking, due-time logic, rendering, and the worker."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Self

import httpx

from app.domain.market_digest import (
    Mover,
    PortfolioPnl,
    is_due,
    movers_from_screener,
    portfolio_pnl,
    render_summary,
)


class TestMovers:
    def test_ranks_by_absolute_change_and_caps(self) -> None:
        rows = [
            {"symbol": "AAA", "close": 10.0, "return_24h_pct": 1.0},
            {"symbol": "BBB", "close": 20.0, "return_24h_pct": -8.0},
            {"symbol": "CCC", "close": 30.0, "return_24h_pct": 4.0},
        ]

        ranked = movers_from_screener(rows, top_n=2)

        assert [row.symbol for row in ranked] == ["BBB", "CCC"]
        assert ranked[0] == Mover(symbol="BBB", close=20.0, change_pct=-8.0)

    def test_skips_rows_without_a_return(self) -> None:
        rows = [
            {"symbol": "AAA", "close": 10.0, "return_24h_pct": None},
            {"symbol": "BBB", "close": 20.0, "return_24h_pct": 2.0},
        ]

        assert [row.symbol for row in movers_from_screener(rows)] == ["BBB"]

    def test_ties_fall_back_to_symbol(self) -> None:
        rows = [
            {"symbol": "ZZZ", "close": 1.0, "return_24h_pct": 2.0},
            {"symbol": "AAA", "close": 1.0, "return_24h_pct": 2.0},
        ]

        assert [row.symbol for row in movers_from_screener(rows)] == ["AAA", "ZZZ"]


class TestPortfolioPnl:
    def test_marks_positions_to_known_prices(self) -> None:
        positions = [
            SimpleNamespace(symbol="BTCUSDT", side="long", quantity=2.0, average_cost=100.0),
            SimpleNamespace(symbol="ETHUSDT", side="short", quantity=1.0, average_cost=50.0),
        ]

        pnl = portfolio_pnl(positions, {"BTCUSDT": 120.0, "ETHUSDT": 40.0})

        assert pnl == PortfolioPnl(market_value=280.0, cost_basis=250.0, unrealized_pnl=50.0)

    def test_skips_positions_without_a_price(self) -> None:
        positions = [SimpleNamespace(symbol="NOPE", side="long", quantity=1.0, average_cost=10.0)]

        assert portfolio_pnl(positions, {}) == PortfolioPnl(0.0, 0.0, 0.0)


class TestIsDue:
    def _now(self) -> datetime:
        # 08:00 UTC
        return datetime(2026, 12, 19, 8, 0, tzinfo=UTC)

    def test_due_on_the_first_poll_of_the_hour(self) -> None:
        assert is_due(enabled=True, hour=8, timezone="UTC", now=self._now(), last_date=None)

    def test_a_tenant_that_opted_out_is_never_due(self) -> None:
        assert not is_due(enabled=False, hour=8, timezone="UTC", now=self._now(), last_date=None)

    def test_not_due_outside_the_configured_hour(self) -> None:
        assert not is_due(enabled=True, hour=9, timezone="UTC", now=self._now(), last_date=None)

    def test_not_due_twice_on_the_same_local_date(self) -> None:
        assert not is_due(
            enabled=True, hour=8, timezone="UTC", now=self._now(), last_date="2026-12-19"
        )

    def test_the_hour_is_read_in_the_configured_timezone(self) -> None:
        # 08:00 UTC is 09:00 in Europe/Berlin (CET), so an hour-9 digest is due.
        assert is_due(
            enabled=True, hour=9, timezone="Europe/Berlin", now=self._now(), last_date=None
        )


class TestRender:
    def test_summary_sections(self) -> None:
        text = render_summary(
            digest_date="2026-12-19",
            movers_=[Mover(symbol="BTCUSDT", close=42000.0, change_pct=2.5)],
            portfolio=PortfolioPnl(market_value=240.0, cost_basis=200.0, unrealized_pnl=40.0),
            trigger_count=3,
            watchlist_size=4,
        )

        assert "Market digest for 2026-12-19" in text
        assert "BTCUSDT: 42000 (+2.50%)" in text
        assert "Portfolio: value 240.00, cost 200.00, unrealized +40.00" in text
        assert "alerts triggered (24h): 3" in text

    def test_empty_movers_are_reported(self) -> None:
        text = render_summary(
            digest_date="2026-12-19",
            movers_=[],
            portfolio=None,
            trigger_count=0,
            watchlist_size=0,
        )

        assert "No priced symbols" in text
        assert "Portfolio" not in text


class FakeResult:
    def __init__(self, rows: list[object], scalar: object = None) -> None:
        self._rows = rows
        self._scalar = scalar

    def scalars(self) -> FakeResult:
        return self

    def all(self) -> list[object]:
        return self._rows

    def scalar_one_or_none(self) -> object:
        return self._scalar

    def scalar(self) -> object:
        return self._scalar


class FakeDigestSession:
    """Answers the worker's queries by table name."""

    def __init__(
        self,
        *,
        settings: list[object],
        last_date: str | None,
        watchlists: list[object],
        positions: list[object],
        triggers: int,
    ) -> None:
        self._settings = settings
        self._last_date = last_date
        self._watchlists = watchlists
        self._positions = positions
        self._triggers = triggers

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        pass

    async def execute(self, query: object) -> FakeResult:
        text = str(query)
        if "market_digest_settings" in text:
            return FakeResult(self._settings)
        if "market_digest_reports" in text:
            return FakeResult([], scalar=self._last_date)
        if "watchlists" in text:
            return FakeResult(self._watchlists)
        if "portfolio_positions" in text:
            return FakeResult(self._positions)
        if "alert_triggers" in text:
            return FakeResult([], scalar=self._triggers)
        return FakeResult([])

    def add(self, obj: object) -> None:
        pass

    async def commit(self) -> None:
        pass


class FakeDigestFactory:
    def __init__(self, session: FakeDigestSession) -> None:
        self.session = session

    def __call__(self) -> FakeDigestSession:
        return self.session


def _screener_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/v1/screener":
            return httpx.Response(404)
        return httpx.Response(
            200,
            json={
                "rows": [
                    {"symbol": "BTCUSDT", "close": 120.0, "return_24h_pct": 4.0},
                    {"symbol": "ETHUSDT", "close": 40.0, "return_24h_pct": -6.0},
                ]
            },
        )

    return httpx.MockTransport(handler)


class FakeDeliver:
    def __init__(self, ok: bool = True) -> None:
        self.ok = ok
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, tenant_id: str, text: str) -> bool:
        self.calls.append((tenant_id, text))
        return self.ok


def _worker_pieces(**overrides):
    from app.infra.market_digest_store import MarketDigestWorker

    defaults = {
        "settings": [
            SimpleNamespace(tenant_id="t-1", enabled=True, hour=8),
            SimpleNamespace(tenant_id="t-2", enabled=False, hour=8),
        ],
        "last_date": None,
        "watchlists": [SimpleNamespace(symbols=["BTCUSDT", "ETHUSDT"])],
        "positions": [
            SimpleNamespace(symbol="BTCUSDT", side="long", quantity=2.0, average_cost=100.0)
        ],
        "triggers": 3,
    }
    defaults.update(overrides)
    factory = FakeDigestFactory(FakeDigestSession(**defaults))
    deliver = FakeDeliver()
    stored: list[object] = []

    async def record(report: object) -> None:
        stored.append(report)

    async def deliver_fn(tenant_id: str, text: str) -> bool:
        return await deliver(tenant_id, text)

    client_owner = httpx.AsyncClient(transport=_screener_transport(), base_url="http://query")
    worker = MarketDigestWorker(
        session_factory=factory,  # type: ignore[arg-type]
        query_client=client_owner,
        deliver=deliver_fn,
        store_report=record,
        timezone="UTC",
        logger=_logger(),
    )
    return worker, deliver, stored, client_owner


def _logger():
    import logging

    return logging.getLogger("test-market-digest")


class TestMarketDigestWorker:
    async def test_generates_and_delivers_one_digest_per_due_tenant(self) -> None:
        worker, deliver, stored, client = _worker_pieces()
        async with client:
            generated = await worker.poll_once(
                now=datetime(2026, 12, 19, 8, 5, tzinfo=UTC)
            )

        assert generated == 1
        assert len(stored) == 1
        assert [tenant for tenant, _ in deliver.calls] == ["t-1"]
        assert "Market digest for 2026-12-19" in deliver.calls[0][1]
        assert "ETHUSDT" in deliver.calls[0][1]

    async def test_opted_out_and_already_reported_tenants_are_skipped(self) -> None:
        worker, deliver, stored, client = _worker_pieces(last_date="2026-12-19")
        async with client:
            generated = await worker.poll_once(
                now=datetime(2026, 12, 19, 8, 5, tzinfo=UTC)
            )

        assert generated == 0
        assert stored == []
        assert deliver.calls == []

    async def test_a_failed_delivery_keeps_the_report(self) -> None:
        worker, deliver, stored, client = _worker_pieces()
        deliver.ok = False
        async with client:
            generated = await worker.poll_once(
                now=datetime(2026, 12, 19, 8, 5, tzinfo=UTC)
            )

        # The report exists even though the channel rejected it; the caller
        # can still download it from the API.
        assert generated == 1
        assert len(stored) == 1


class TestChannelRendering:
    def test_the_shared_digest_lines_carry_the_market_summary(self) -> None:
        from app.infra.notify import DigestPayload, _digest_lines

        lines = _digest_lines(
            DigestPayload(
                tenant_id="t-1",
                digest_date="2026-12-19",
                triggers=[],
                market_summary="Market digest for 2026-12-19",
            )
        )

        assert "Market digest for 2026-12-19" in "\n".join(lines)
