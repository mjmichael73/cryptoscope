"""Tests for the liquidation cascade detector."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import cascades
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _bar(
    open_time_ms: int,
    open_: float,
    high: float,
    low: float,
    close: float,
    volume: float = 1.0,
) -> Candle:
    return Candle(
        open_time_ms=open_time_ms,
        open=open_,
        high=high,
        low=low,
        close=close,
        volume=volume,
    )


def _flat(open_time_ms: int, price: float = 100.0, volume: float = 1.0) -> Candle:
    return _bar(open_time_ms, price, price + 0.5, price - 0.5, price, volume)


def _base(length: int = 30) -> list[Candle]:
    return [_flat(index * 1000) for index in range(length)]


def _long_spike(open_time_ms: int, volume: float = 10.0) -> Candle:
    return _bar(open_time_ms, 100, 100.2, 90, 99, volume)


def _short_spike(open_time_ms: int, volume: float = 10.0) -> Candle:
    return _bar(open_time_ms, 100, 110, 99.8, 101, volume)


def test_long_liquidation_wick_is_detected() -> None:
    candles = _base() + [_long_spike(30_000)]

    report = cascades.build(candles)

    assert len(report.events) == 1
    event = report.events[0]
    assert event.direction == "long-liquidation"
    assert event.low == 90
    assert event.max_wick_pct > 0
    assert report.long_events == 1
    assert report.short_events == 0


def test_short_liquidation_wick_is_detected() -> None:
    candles = _base() + [_short_spike(30_000)]

    report = cascades.build(candles)

    assert len(report.events) == 1
    assert report.events[0].direction == "short-liquidation"
    assert report.events[0].high == 110


def test_quiet_wick_is_ignored() -> None:
    candles = _base() + [_long_spike(30_000, volume=1.0)]

    assert cascades.build(candles).events == ()


def test_adjacent_signals_cluster_into_one_event() -> None:
    candles = _base() + [
        _long_spike(30_000),
        _flat(31_000),
        _long_spike(32_000),
    ]

    report = cascades.build(candles)

    assert len(report.events) == 1
    event = report.events[0]
    assert event.bars == 2
    assert event.volume == pytest.approx(20.0)
    assert event.start_ms == 30_000
    assert event.end_ms == 32_000


def test_distant_signals_stay_separate() -> None:
    candles = _base() + [_long_spike(30_000)] + [
        _flat((31 + index) * 1000) for index in range(10)
    ] + [_long_spike(41_000)]

    assert len(cascades.build(candles).events) == 2


def test_directions_do_not_merge() -> None:
    candles = _base() + [_long_spike(30_000), _short_spike(31_000)]

    events = cascades.build(candles).events

    assert [event.direction for event in events] == [
        "long-liquidation",
        "short-liquidation",
    ]


def test_follow_through_measures_later_closes() -> None:
    candles = (
        _base()
        + [_long_spike(30_000)]
        + [_flat((31 + index) * 1000, price=99.0 + index + 1) for index in range(10)]
    )

    event = cascades.build(candles, follow_bars=5).events[0]

    # Close at the event is 99, five bars later it is 104.
    assert event.follow_through_pct == pytest.approx((104 / 99 - 1) * 100)


def test_follow_through_is_none_at_the_edge() -> None:
    candles = _base() + [_long_spike(30_000)]

    assert cascades.build(candles, follow_bars=5).events[0].follow_through_pct is None


def test_empty_and_short_windows() -> None:
    assert cascades.build([]).events == ()
    assert cascades.build(_base(3)).events == ()


def test_thresholds_are_validated() -> None:
    with pytest.raises(ValidationError, match="wick_body_ratio"):
        cascades.checked_params(0.1, 1.5, 2.0, 5)
    with pytest.raises(ValidationError, match="wick_atr"):
        cascades.checked_params(2.0, 0.1, 2.0, 5)
    with pytest.raises(ValidationError, match="volume_mult"):
        cascades.checked_params(2.0, 1.5, 0.5, 5)
    with pytest.raises(ValidationError, match="follow_bars"):
        cascades.checked_params(2.0, 1.5, 2.0, 0)


async def test_service_reads_the_normalized_symbol() -> None:
    repo = FakeReadRepository(candles=_base() + [_long_spike(30_000)])

    report = await QueryService(repo).cascade_events(
        TENANT_ID, " btcusdt ", "1h", 0, 10**12, 2.0, 1.5, 2.0, 5
    )

    assert repo.calls[0][1] == "BTCUSDT"
    assert len(report.events) == 1


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms must not be after to_ms"),
        ({"wick_body_ratio": 0.1}, "wick_body_ratio"),
        ({"follow_bars": 0}, "follow_bars"),
    ],
)
async def test_service_rejects_invalid_requests(
    kwargs: dict[str, Any], message: str
) -> None:
    params: dict[str, Any] = {
        "interval": "1m",
        "from_ms": 0,
        "to_ms": 1_000,
        "wick_body_ratio": 2.0,
        "wick_atr": 1.5,
        "volume_mult": 2.0,
        "follow_bars": 5,
    }
    params.update(kwargs)

    with pytest.raises(ValidationError, match=message):
        await QueryService(FakeReadRepository()).cascade_events(
            TENANT_ID,
            "BTCUSDT",
            params["interval"],
            params["from_ms"],
            params["to_ms"],
            params["wick_body_ratio"],
            params["wick_atr"],
            params["volume_mult"],
            params["follow_bars"],
        )


async def test_route_returns_the_events() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=_base() + [_long_spike(30_000)])
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/cascades",
            params={"symbol": "btcusdt", "interval": "1h"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["long_events"] == 1
    assert body["events"][0]["direction"] == "long-liquidation"


@pytest.mark.parametrize(
    "params",
    [
        {"wick_body_ratio": 0.1},
        {"volume_mult": 0.5},
        {"follow_bars": 0},
        {"from_ms": 10, "to_ms": 5},
    ],
)
async def test_route_rejects_invalid_parameters(params: dict[str, Any]) -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/cascades",
            params={"symbol": "BTCUSDT", **params},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
