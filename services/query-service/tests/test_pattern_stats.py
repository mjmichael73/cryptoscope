"""Tests for pattern edge statistics."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import pattern_stats
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _c(index: int, open_: float, high: float, low: float, close: float) -> Candle:
    return Candle(
        open_time_ms=index * 1000,
        open=open_,
        high=high,
        low=low,
        close=close,
        volume=1.0,
    )


def _hammer_series() -> list[Candle]:
    """A hammer at index 1 followed by a rising trend."""
    return [
        _c(0, 9, 10.5, 8.5, 10),
        _c(1, 10, 10.6, 8, 10.5),  # hammer
        _c(2, 10.5, 11.2, 10.2, 11),
        _c(3, 11, 11.7, 10.8, 11.5),
        _c(4, 11.4, 11.6, 10.9, 11.2),
        _c(5, 11, 12.2, 10.8, 12),
        _c(6, 12, 12.7, 11.8, 12.5),
        _c(7, 12.5, 12.6, 11.9, 12),
    ]


def _row(report: pattern_stats.PatternStatsReport, name: str) -> pattern_stats.PatternEdge:
    return next(row for row in report.rows if row.pattern == name)


def _horizon(row: pattern_stats.PatternEdge, horizon: int) -> pattern_stats.HorizonStats:
    return next(item for item in row.horizons if item.horizon == horizon)


def test_bullish_forward_returns_are_direction_adjusted() -> None:
    report = pattern_stats.build(_hammer_series())

    hammer = _row(report, "hammer")
    assert hammer.direction == "bullish"
    assert hammer.hits == 1
    one = _horizon(hammer, 1)
    three = _horizon(hammer, 3)
    five = _horizon(hammer, 5)
    assert one.mean_return_pct == pytest.approx((11 - 10.5) / 10.5 * 100)
    assert three.mean_return_pct == pytest.approx((11.2 - 10.5) / 10.5 * 100)
    assert five.mean_return_pct == pytest.approx((12.5 - 10.5) / 10.5 * 100)
    assert one.edge_pct == pytest.approx(one.mean_return_pct)
    assert one.win_rate_pct == pytest.approx(100.0)


def test_bearish_returns_are_negated_for_the_edge() -> None:
    candles = [
        _c(0, 9, 10.5, 8.5, 10),
        _c(1, 10, 12, 9.4, 9.5),  # shooting star
        _c(2, 9.5, 9.7, 8.9, 9),
        _c(3, 9, 9.6, 8.8, 9.5),
        _c(4, 9.5, 10.1, 9.3, 10),
        _c(5, 10, 10.6, 9.8, 10.5),
        _c(6, 10.5, 11.1, 10.3, 11),
    ]

    report = pattern_stats.build(candles)

    star = _row(report, "shooting_star")
    assert star.direction == "bearish"
    one = _horizon(star, 1)
    assert one.mean_return_pct == pytest.approx((9 - 9.5) / 9.5 * 100)
    assert one.edge_pct == pytest.approx(-one.mean_return_pct)
    assert one.win_rate_pct == pytest.approx(100.0)
    three = _horizon(star, 3)
    assert three.mean_return_pct == pytest.approx((10 - 9.5) / 9.5 * 100)
    assert three.edge_pct == pytest.approx(-three.mean_return_pct)
    assert three.win_rate_pct == pytest.approx(0.0)


def test_neutral_pattern_keeps_the_raw_return_and_up_rate() -> None:
    candles = [
        _c(0, 9, 10.5, 8.5, 10),
        _c(1, 10, 11, 9, 10),  # doji
        _c(2, 10, 11.2, 9.8, 11),
        _c(3, 11, 11.4, 10.6, 10),
        _c(4, 10, 10.9, 9.9, 10.5),
        _c(5, 10.5, 10.9, 9.9, 10.2),
        _c(6, 10.2, 11, 10, 10.8),
    ]

    report = pattern_stats.build(candles)

    doji = _row(report, "doji")
    assert doji.direction == "neutral"
    one = _horizon(doji, 1)
    assert one.edge_pct == pytest.approx(one.mean_return_pct)
    assert one.mean_return_pct == pytest.approx((11 - 10) / 10 * 100)
    assert one.win_rate_pct == pytest.approx(100.0)


def test_tail_hits_have_no_forward_samples() -> None:
    # The hammer is the second-to-last bar: one bar ahead, nothing beyond.
    candles = [
        _c(0, 9, 10.5, 8.5, 10),
        _c(1, 10, 11.4, 9.8, 11),
        _c(2, 10, 10.6, 8, 10.5),  # hammer
        _c(3, 11, 11.2, 10.8, 11.2),
    ]

    hammer = _row(pattern_stats.build(candles), "hammer")

    assert hammer.hits == 1
    assert _horizon(hammer, 1).samples == 1
    assert _horizon(hammer, 3).samples == 0
    assert _horizon(hammer, 5).samples == 0
    assert _horizon(hammer, 3).edge_pct is None


def test_rows_rank_by_the_three_bar_edge() -> None:
    report = pattern_stats.build(_hammer_series())

    edges = [row.edge_at(pattern_stats.RANK_HORIZON) for row in report.rows]
    known = [edge for edge in edges if edge is not None]
    assert known == sorted(known, reverse=True)
    # The row with the highest 3-bar edge leads.
    assert report.rows[0].edge_at(pattern_stats.RANK_HORIZON) == max(known)
    # A row without 3-bar samples sorts after every measured row.
    first_none = next(
        (index for index, edge in enumerate(edges) if edge is None), len(edges)
    )
    assert all(edge is not None for edge in edges[:first_none])
    assert _row(report, "bearish_engulfing").edge_at(pattern_stats.RANK_HORIZON) is None


def test_no_hits_is_an_empty_table() -> None:
    candles = [
        _c(0, 9, 10, 9, 9.5),
        _c(1, 9.6, 10.6, 9.5, 10),
        _c(2, 10.1, 11.1, 10, 10.5),
        _c(3, 10.6, 11.6, 10.5, 11),
    ]

    report = pattern_stats.build(candles)

    assert report.hits == 0
    assert report.rows == ()
    assert report.horizons == pattern_stats.HORIZONS


async def test_service_reads_the_normalized_symbol() -> None:
    repo = FakeReadRepository(candles=_hammer_series())

    report = await QueryService(repo).pattern_stats(
        TENANT_ID, " btcusdt ", "1h", 0, 10**12
    )

    assert repo.calls[0][1] == "BTCUSDT"
    assert report.hits > 0


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms must not be after to_ms"),
        ({"from_ms": -1}, "must not be negative"),
    ],
)
async def test_service_rejects_invalid_requests(
    kwargs: dict[str, Any], message: str
) -> None:
    params: dict[str, Any] = {"interval": "1m", "from_ms": 0, "to_ms": 1_000}
    params.update(kwargs)

    with pytest.raises(Exception, match=message):
        await QueryService(FakeReadRepository()).pattern_stats(
            TENANT_ID,
            "BTCUSDT",
            params["interval"],
            params["from_ms"],
            params["to_ms"],
        )


async def test_route_returns_the_ranked_table() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository(candles=_hammer_series()))
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/pattern-stats",
            params={"symbol": "btcusdt", "interval": "1h"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["horizons"] == [1, 3, 5]
    hammer = next(row for row in body["rows"] if row["pattern"] == "hammer")
    assert hammer["direction"] == "bullish"
    assert [item["horizon"] for item in hammer["horizons"]] == [1, 3, 5]


@pytest.mark.parametrize("params", [{"from_ms": 5, "to_ms": 1}, {"interval": "7m"}])
async def test_route_rejects_invalid_parameters(params: dict[str, Any]) -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/pattern-stats",
            params={"symbol": "BTCUSDT", **params},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
