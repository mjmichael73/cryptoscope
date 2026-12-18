"""Anomaly radar: detector math, ranking, and the streaming dedupe."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain.anomaly import AnomalyHit, scan, stream_hits
from app.domain.errors import ValidationError
from app.domain.models import Candle, LargePrint
from app.domain.service import QueryService
from app.main import create_app
from tests.conftest import TENANT_ID, FakeReadRepository


def series(
    closes: list[float],
    volumes: list[float] | None = None,
    ranges: list[float] | None = None,
    start: int = 0,
    step: int = 60_000,
) -> list[Candle]:
    volumes = volumes or [1.0] * len(closes)
    return [
        Candle(
            open_time_ms=start + i * step,
            open=close,
            high=close + (ranges[i] if ranges else 1.0),
            low=close - (ranges[i] if ranges else 1.0),
            close=close,
            volume=volumes[i],
        )
        for i, close in enumerate(closes)
    ]


def wobble(base: float, n: int) -> list[float]:
    """A noisy but stationary history so a z-score has a nonzero spread."""
    return [base + (1.0 if i % 2 else -1.0) for i in range(n)]


class TestDetectors:
    def test_volume_spike(self) -> None:
        volumes = wobble(10.0, 22) + [200.0]
        hits = scan({"BTCUSDT": series([100.0] * 23, volumes=volumes)}, sigma=2.5)

        assert [hit.kind for hit in hits] == ["volume_spike"]
        assert hits[0].symbol == "BTCUSDT"
        assert hits[0].score > 2.5
        assert hits[0].severity == "extreme"

    def test_no_volume_hit_without_a_spike(self) -> None:
        volumes = wobble(10.0, 23)
        hits = scan({"BTCUSDT": series([100.0] * 23, volumes=volumes)}, sigma=2.5)

        assert [hit.kind for hit in hits if hit.kind == "volume_spike"] == []

    def test_volatility_burst(self) -> None:
        ranges = [1.0 + (0.1 if i % 2 else 0.0) for i in range(22)] + [20.0]
        hits = scan(
            {"ETHUSDT": series([100.0] * 23, ranges=ranges)}, sigma=2.5
        )

        assert "volatility_burst" in [hit.kind for hit in hits]

    def test_price_jump(self) -> None:
        closes = [100.0 + (0.5 if i % 2 else -0.5) for i in range(22)] + [130.0]
        hits = scan({"BTCUSDT": series(closes)}, sigma=2.5)

        assert "price_jump" in [hit.kind for hit in hits]

    def test_spread_blowout_against_the_benchmark(self) -> None:
        benchmark = series(wobble(100.0, 23))
        quote = series([100.0 + (0.5 if i % 2 else 0.0) for i in range(22)] + [150.0])
        hits = scan({"BTCUSDT": benchmark, "ETHUSDT": quote}, sigma=2.5, benchmark="BTCUSDT")

        spread = [hit for hit in hits if hit.kind == "spread_blowout"]
        assert [hit.symbol for hit in spread] == ["ETHUSDT"]
        assert spread[0].value > 0

    def test_spread_ignores_unaligned_candles(self) -> None:
        benchmark = series([100.0] * 23)
        # One bar later: no timestamp matches, so no spread can be computed.
        quote = series([100.0] * 22 + [150.0], start=60_000)
        hits = scan({"BTCUSDT": benchmark, "ETHUSDT": quote}, sigma=2.5, benchmark="BTCUSDT")

        assert [hit for hit in hits if hit.kind == "spread_blowout"] == []

    def test_large_print(self) -> None:
        prints = [
            LargePrint(ts_ms=i * 1000, price=100.0, size=1.0, buy=True, notional=10.0 + i)
            for i in range(10)
        ] + [LargePrint(ts_ms=20_000, price=100.0, size=500.0, buy=False, notional=50_000.0)]
        hits = scan(
            {"BTCUSDT": series([100.0] * 23)},
            sigma=2.5,
            prints={"BTCUSDT": prints},
        )

        assert [hit.kind for hit in hits] == ["large_print"]
        assert hits[0].severity == "extreme"

    def test_short_history_reports_nothing(self) -> None:
        hits = scan({"BTCUSDT": series([100.0] * 5)}, sigma=2.5)

        assert hits == []

    def test_a_flat_series_has_no_anomalies(self) -> None:
        hits = scan({"BTCUSDT": series([100.0] * 30)}, sigma=2.5)

        assert hits == []

    def test_hits_are_ranked_by_absolute_score_and_capped(self) -> None:
        weak = series(wobble(100.0, 22) + [101.5])
        strong = series(wobble(100.0, 22) + [1000.0])
        hits = scan({"AAA": weak, "BBB": strong}, sigma=0.5, max_hits=1)

        assert len(hits) == 1
        assert hits[0].symbol == "BBB"


class TestStream:
    async def test_emits_only_unseen_hits_once(self) -> None:
        hit = AnomalyHit(
            symbol="BTCUSDT",
            kind="volume_spike",
            open_time_ms=1,
            price=100.0,
            value=50.0,
            mean=10.0,
            stddev=2.0,
            score=3.0,
            severity="high",
        )

        async def fake_sleep(_: float) -> None:
            return None

        batches: list[list[AnomalyHit]] = []

        async def driver() -> None:
            async for batch in stream_hits(
                scan=lambda: asyncio.sleep(0, result=[hit]),
                every_seconds=0,
                max_cycles=3,
                sleep=fake_sleep,
            ):
                batches.append(batch)

        await driver()

        assert [len(batch) for batch in batches] == [1, 0, 0]

    async def test_once_stops_after_one_scan(self) -> None:
        async def scan_once() -> list[AnomalyHit]:
            return []

        batches = [batch async for batch in stream_hits(scan_once, once=True)]

        assert batches == [[]]


class TestAnomalyService:
    async def test_scans_one_read_and_normalizes_filters(self) -> None:
        benchmark = series(wobble(100.0, 23))
        quote = series([100.0 + (0.5 if i % 2 else 0.0) for i in range(22)] + [150.0])
        repo = FakeReadRepository(
            screener_series={"BTCUSDT": benchmark, "ETHUSDT": quote},
            prints=[
                LargePrint(ts_ms=i * 1000, price=100.0, size=1.0, buy=True, notional=10.0 + i)
                for i in range(10)
            ]
            + [LargePrint(ts_ms=20_000, price=100.0, size=500.0, buy=False, notional=50_000.0)],
        )

        hits = await QueryService(repo).scan_anomalies(
            TENANT_ID,
            interval="1h",
            days=7,
            sigma=2.5,
            benchmark=" btcusdt ",
            symbol=" ethusdt ",
            to_ms=23 * 60_000,
        )

        assert len(repo.screener_calls) == 1
        assert repo.print_calls[0][1] == "ETHUSDT"
        kinds = {hit.kind for hit in hits}
        assert "spread_blowout" in kinds
        assert "large_print" in kinds

    async def test_rejects_an_out_of_range_sigma(self) -> None:
        with pytest.raises(ValidationError, match="sigma"):
            await QueryService(FakeReadRepository()).scan_anomalies(
                TENANT_ID, sigma=9.0
            )


class TestAnomalyRoutes:
    def _app(self) -> Any:
        benchmark = series(wobble(100.0, 23))
        quote = series([100.0 + (0.5 if i % 2 else 0.0) for i in range(22)] + [150.0])
        app = create_app()
        app.state.query_service = QueryService(
            FakeReadRepository(
                screener_series={"BTCUSDT": benchmark, "ETHUSDT": quote}
            )
        )
        return app

    async def test_get_returns_ranked_hits(self) -> None:
        async with AsyncClient(
            transport=ASGITransport(app=self._app()), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/v1/anomalies",
                params={"interval": "1h", "days": 7, "to_ms": 23 * 60_000},
                headers={"X-Tenant-Id": TENANT_ID, "X-Tenant-Slug": "test"},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body
        assert {"symbol", "kind", "score", "severity", "price"} <= set(body[0])
        assert "spread_blowout" in [hit["kind"] for hit in body]
        scores = [abs(hit["score"]) for hit in body]
        assert scores == sorted(scores, reverse=True)

    async def test_stream_once_emits_sse_frames(self) -> None:
        async with AsyncClient(
            transport=ASGITransport(app=self._app()), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/v1/anomalies/stream",
                params={
                    "interval": "1h",
                    "days": 7,
                    "to_ms": 23 * 60_000,
                    "benchmark": "BTCUSDT",
                    "once": "true",
                },
                headers={"X-Tenant-Id": TENANT_ID, "X-Tenant-Slug": "test"},
            )

        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        assert "event: anomaly" in resp.text
        assert '"kind": "spread_blowout"' in resp.text
