"""Tests for the alternative chart transforms."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import chart_types
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _candle(
    open_time_ms: int, open_: float, high: float, low: float, close: float
) -> Candle:
    return Candle(
        open_time_ms=open_time_ms,
        open=open_,
        high=high,
        low=low,
        close=close,
        volume=1.0,
    )


def _closes(prices: list[float]) -> list[Candle]:
    return [
        _candle(index * 1000, price, price, price, price)
        for index, price in enumerate(prices)
    ]


def test_heikin_ashi_first_bar_is_defined() -> None:
    candles = [_candle(0, 10, 14, 8, 12)]

    bar = chart_types.build(candles, "heikin-ashi").bars[0]

    assert bar.close == pytest.approx(11.0)
    assert bar.open == pytest.approx(11.0)
    assert bar.high == 14
    assert bar.low == 8
    assert bar.direction is None


def test_heikin_ashi_recurses_through_the_previous_bar() -> None:
    candles = [
        _candle(0, 10, 14, 8, 12),
        _candle(1000, 12, 16, 10, 14),
        _candle(2000, 14, 15, 9, 10),
    ]

    bars = chart_types.build(candles, "heikin-ashi").bars

    # Second bar: close 13, open (11 + 11) / 2 = 11.
    assert bars[1].close == pytest.approx(13.0)
    assert bars[1].open == pytest.approx(11.0)
    # Third bar opens at the average of the second bar's open and close.
    assert bars[2].open == pytest.approx((bars[1].open + bars[1].close) / 2)
    assert bars[2].high == max(15, bars[2].open, bars[2].close)


def test_renko_emits_one_brick_per_move() -> None:
    transform = chart_types.build(_closes([float(100 + i) for i in range(11)]), "renko", brick_pct=1.0)

    assert transform.brick_size == pytest.approx(1.0)
    assert transform.output_bars == 10
    assert all(bar.direction == "up" for bar in transform.bars)
    assert transform.bars[0].open == pytest.approx(100)
    assert transform.bars[-1].close == pytest.approx(110)


def test_renko_flat_series_has_no_bricks() -> None:
    transform = chart_types.build(_closes([100.0] * 50), "renko")

    assert transform.output_bars == 0
    assert transform.bars == ()
    assert not transform.truncated


def test_renko_reverses_direction() -> None:
    prices = [float(100 + i) for i in range(11)] + [float(109 - i) for i in range(10)]

    transform = chart_types.build(_closes(prices), "renko", brick_pct=1.0)

    assert transform.output_bars == 20
    assert [bar.direction for bar in transform.bars[:10]] == ["up"] * 10
    assert [bar.direction for bar in transform.bars[10:]] == ["down"] * 10


def test_renko_truncation_keeps_the_newest_bricks() -> None:
    prices = [float(100 + i) for i in range(chart_types.MAX_BARS + 1001)]

    transform = chart_types.build(_closes(prices), "renko", brick_pct=1.0)

    assert transform.truncated
    assert transform.output_bars == chart_types.MAX_BARS
    assert transform.bars[-1].close == prices[-1]


def test_kagi_flips_only_past_the_reversal() -> None:
    prices = [100.0, 101.0, 102.0, 103.0, 100.5, 99.0, 101.5]

    transform = chart_types.build(_closes(prices), "kagi", reversal_pct=2.0)

    assert transform.reversal_size == pytest.approx(2.0)
    assert [bar.direction for bar in transform.bars] == ["up", "down", "up"]
    assert transform.bars[0].open == pytest.approx(100)
    assert transform.bars[0].close == pytest.approx(103)
    assert transform.bars[1].close == pytest.approx(99)
    assert transform.bars[2].close == pytest.approx(101.5)


def test_kagi_ignores_wiggles_under_the_reversal() -> None:
    transform = chart_types.build(_closes([100.0, 101.0, 100.5]), "kagi", reversal_pct=2.0)

    assert len(transform.bars) == 1
    assert transform.bars[0].direction == "up"
    assert transform.bars[0].close == pytest.approx(101.0)


def test_empty_window_transforms_to_nothing() -> None:
    for kind in chart_types.KINDS:
        transform = chart_types.build([], kind)
        assert transform.output_bars == 0
        assert transform.bars == ()


def test_unknown_kind_is_rejected() -> None:
    with pytest.raises(ValidationError, match="kind must be one of"):
        chart_types.checked_kind("line")
    assert chart_types.checked_kind(" Renko ") == "renko"


def test_percentage_is_validated() -> None:
    with pytest.raises(ValidationError, match="brick_pct"):
        chart_types.checked_pct(0.0, "brick_pct")
    with pytest.raises(ValidationError, match="reversal_pct"):
        chart_types.checked_pct(50.0, "reversal_pct")


async def test_service_reads_the_normalized_symbol() -> None:
    repo = FakeReadRepository(candles=_closes([float(100 + i) for i in range(11)]))

    transform = await QueryService(repo).chart_transform(
        TENANT_ID, " btcusdt ", "1h", 0, 10**12, "HEIKIN-ASHI", 1.0, 1.0
    )

    assert repo.calls[0][1] == "BTCUSDT"
    assert transform.kind == "heikin-ashi"
    assert transform.output_bars == 11


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms must not be after to_ms"),
        ({"kind": "line"}, "kind must be one of"),
        ({"brick_pct": 0}, "brick_pct"),
        ({"reversal_pct": 99}, "reversal_pct"),
    ],
)
async def test_service_rejects_invalid_requests(
    kwargs: dict[str, Any], message: str
) -> None:
    params: dict[str, Any] = {
        "interval": "1m",
        "from_ms": 0,
        "to_ms": 1_000,
        "kind": "renko",
        "brick_pct": 1.0,
        "reversal_pct": 1.0,
    }
    params.update(kwargs)

    with pytest.raises(ValidationError, match=message):
        await QueryService(FakeReadRepository()).chart_transform(
            TENANT_ID,
            "BTCUSDT",
            params["interval"],
            params["from_ms"],
            params["to_ms"],
            params["kind"],
            params["brick_pct"],
            params["reversal_pct"],
        )


async def test_route_returns_the_transform() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=_closes([float(100 + i) for i in range(11)]))
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/chart-types",
            params={"symbol": "btcusdt", "interval": "1h", "kind": "renko"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["kind"] == "renko"
    assert body["brick_size"] == pytest.approx(1.0)
    assert len(body["bars"]) == body["output_bars"] == 10


@pytest.mark.parametrize(
    "params",
    [
        {"kind": "line"},
        {"brick_pct": 0},
        {"reversal_pct": 99},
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
            "/v1/chart-types",
            params={"symbol": "BTCUSDT", **params},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
