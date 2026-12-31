"""Derivatives metrics: Binance parsing, funding math, and the poller."""

from __future__ import annotations

from typing import Self

import httpx
import pytest

from app.domain.derivatives import (
    DerivativeSample,
    annualized_funding_pct,
    evaluate_funding,
    gauge_pct,
    parse_long_short_ratio,
    parse_open_interest,
    parse_premium_index,
    rank_funding,
)
from app.infra.derivatives_store import fetch_derivatives

PREMIUM = {
    "symbol": "BTCUSDT",
    "markPrice": "42000.5",
    "lastFundingRate": "0.00010000",
}
INTEREST = {"symbol": "BTCUSDT", "openInterest": "12345.6"}
RATIO = [
    {
        "symbol": "BTCUSDT",
        "longShortRatio": "1.75",
        "longAccount": "0.63",
        "shortAccount": "0.37",
    }
]


class TestFundingMath:
    def test_annualizes_an_eight_hour_rate(self) -> None:
        # 1 bp per 8h is 3 periods a day for 365 days: 10.95% a year.
        assert annualized_funding_pct(0.0001) == pytest.approx(10.95)

    def test_gauge_is_clamped(self) -> None:
        assert gauge_pct(0.0001) == pytest.approx(10.95)
        assert gauge_pct(1.0) == 100.0
        assert gauge_pct(-1.0) == -100.0

    def test_rank_keeps_newest_per_symbol_and_orders_by_absolute_funding(self) -> None:
        samples = [
            DerivativeSample("BTCUSDT", 100, 0.0001),
            DerivativeSample("BTCUSDT", 200, -0.0002),
            DerivativeSample("ETHUSDT", 200, 0.0003),
            DerivativeSample("SOLUSDT", 200, -0.0001),
        ]
        ranked = rank_funding(samples)
        assert [sample.symbol for sample in ranked] == [
            "ETHUSDT",
            "BTCUSDT",
            "SOLUSDT",
        ]
        # The newest BTC row wins, not the first one seen.
        assert ranked[1].funding_rate == pytest.approx(-0.0002)

    def test_rank_of_nothing_is_empty(self) -> None:
        assert rank_funding([]) == []

    def test_parses_premium_index(self) -> None:
        rate, mark = parse_premium_index(PREMIUM)
        assert rate == pytest.approx(0.0001)
        assert mark == pytest.approx(42000.5)

    def test_a_missing_mark_price_is_none(self) -> None:
        rate, mark = parse_premium_index({"lastFundingRate": "0.0002"})
        assert rate == pytest.approx(0.0002)
        assert mark is None

    def test_parses_open_interest(self) -> None:
        assert parse_open_interest(INTEREST) == pytest.approx(12345.6)

    def test_parses_the_newest_long_short_ratio(self) -> None:
        assert parse_long_short_ratio(RATIO) == pytest.approx(1.75)
        assert parse_long_short_ratio([]) is None

    @pytest.mark.parametrize(
        ("comparator", "threshold", "rate", "triggered"),
        [
            ("funding_above", 0.00005, 0.0001, True),
            ("funding_above", 0.0002, 0.0001, False),
            ("funding_below", 0.0002, 0.0001, True),
            ("funding_below", -0.0001, -0.0002, True),
            # Non-funding comparators never fire on the funding path.
            ("above", 0.0, 0.0001, False),
        ],
    )
    def test_evaluates_funding_rules(
        self, comparator: str, threshold: float, rate: float, triggered: bool
    ) -> None:
        fired, value = evaluate_funding(comparator, threshold, rate)
        assert fired is triggered
        assert value == pytest.approx(rate)


def _transport(handler) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


class TestFetchDerivatives:
    async def test_reads_the_three_public_endpoints(self) -> None:
        seen: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request.url.path)
            if request.url.path == "/fapi/v1/premiumIndex":
                return httpx.Response(200, json=PREMIUM)
            if request.url.path == "/fapi/v1/openInterest":
                return httpx.Response(200, json=INTEREST)
            return httpx.Response(200, json=RATIO)

        async with httpx.AsyncClient(
            transport=_transport(handler), base_url="https://fapi.test"
        ) as client:
            sample = await fetch_derivatives(client, " btcusdt ", ts_ms=99)

        assert sample == DerivativeSample(
            symbol="BTCUSDT",
            ts_ms=99,
            funding_rate=pytest.approx(0.0001),
            mark_price=pytest.approx(42000.5),
            open_interest=pytest.approx(12345.6),
            long_short_ratio=pytest.approx(1.75),
        )
        assert sorted(seen) == [
            "/fapi/v1/openInterest",
            "/fapi/v1/premiumIndex",
            "/futures/data/globalLongShortAccountRatio",
        ]

    async def test_optional_endpoints_failing_keep_the_funding_sample(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/fapi/v1/premiumIndex":
                return httpx.Response(200, json=PREMIUM)
            return httpx.Response(500)

        async with httpx.AsyncClient(
            transport=_transport(handler), base_url="https://fapi.test"
        ) as client:
            sample = await fetch_derivatives(client, "BTCUSDT", ts_ms=1)

        assert sample.funding_rate == pytest.approx(0.0001)
        assert sample.open_interest is None
        assert sample.long_short_ratio is None

    async def test_funding_failure_raises(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500)

        async with httpx.AsyncClient(
            transport=_transport(handler), base_url="https://fapi.test"
        ) as client:
            with pytest.raises(httpx.HTTPStatusError):
                await fetch_derivatives(client, "BTCUSDT", ts_ms=1)


class FakeRows:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def scalars(self) -> FakeRows:
        return self

    def all(self) -> list[object]:
        return self._rows


class FakePollerSession:
    """One execute answer per open; enough for the poller's two queries."""

    def __init__(self, symbols: list[str]) -> None:
        self._symbols = symbols
        self.added: list[object] = []
        self.commits = 0

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        pass

    async def execute(self, query: object) -> FakeRows:
        return FakeRows(self._symbols)

    def add(self, obj: object) -> None:
        self.added.append(obj)

    async def commit(self) -> None:
        self.commits += 1


class FakePollerFactory:
    def __init__(self, symbols: list[str]) -> None:
        self.session = FakePollerSession(symbols)
        self.calls = 0

    def __call__(self) -> FakePollerSession:
        self.calls += 1
        return self.session


class FakeEngine:
    def __init__(self) -> None:
        self.samples: list[DerivativeSample] = []

    async def evaluate_funding(self, sample: DerivativeSample) -> None:
        self.samples.append(sample)


class TestDerivativePoller:
    async def test_polls_rule_symbols_and_configured_symbols(self) -> None:
        from app.infra.derivatives_store import DerivativePoller

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/fapi/v1/premiumIndex":
                return httpx.Response(200, json=PREMIUM)
            if request.url.path == "/fapi/v1/openInterest":
                return httpx.Response(200, json=INTEREST)
            return httpx.Response(200, json=RATIO)

        factory = FakePollerFactory(["ETHUSDT"])
        engine = FakeEngine()
        async with httpx.AsyncClient(
            transport=_transport(handler), base_url="https://fapi.test"
        ) as client:
            poller = DerivativePoller(
                session_factory=factory,  # type: ignore[arg-type]
                engine=engine,  # type: ignore[arg-type]
                symbols=["BTCUSDT"],
                logger=_logger(),
                client=client,
                now_ms=lambda: 42,
            )
            stored = await poller.poll_once()

        # One sample per symbol (rule symbol plus configured symbol), and each
        # sample reaches the engine exactly once.
        assert stored == 2
        assert sorted(sample.symbol for sample in engine.samples) == ["BTCUSDT", "ETHUSDT"]
        assert factory.session.commits == 2

    async def test_a_failed_symbol_does_not_stop_the_cycle(self) -> None:
        from app.infra.derivatives_store import DerivativePoller

        def handler(request: httpx.Request) -> httpx.Response:
            if "BTCUSDT" in str(request.url):
                return httpx.Response(500)
            if request.url.path == "/fapi/v1/premiumIndex":
                return httpx.Response(200, json=PREMIUM)
            if request.url.path == "/fapi/v1/openInterest":
                return httpx.Response(200, json=INTEREST)
            return httpx.Response(200, json=RATIO)

        factory = FakePollerFactory([])
        engine = FakeEngine()
        async with httpx.AsyncClient(
            transport=_transport(handler), base_url="https://fapi.test"
        ) as client:
            poller = DerivativePoller(
                session_factory=factory,  # type: ignore[arg-type]
                engine=engine,  # type: ignore[arg-type]
                symbols=["BTCUSDT", "ETHUSDT"],
                logger=_logger(),
                client=client,
                now_ms=lambda: 42,
            )
            stored = await poller.poll_once()

        assert stored == 1
        assert [sample.symbol for sample in engine.samples] == ["ETHUSDT"]


def _logger():
    import logging

    return logging.getLogger("test-derivatives")
