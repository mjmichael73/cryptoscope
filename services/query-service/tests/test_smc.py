"""Tests for the smart-money structure map."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import smc
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _candle(
    open_time_ms: int,
    open_: float,
    high: float,
    low: float,
    close: float,
) -> Candle:
    return Candle(
        open_time_ms=open_time_ms,
        open=open_,
        high=high,
        low=low,
        close=close,
        volume=1.0,
    )


def _flat(open_time_ms: int, price: float, span: float = 1.0) -> Candle:
    return _candle(open_time_ms, price, price + span, price - span, price)


def test_bullish_gap_records_its_range() -> None:
    candles = [
        _candle(0, 9, 10, 8, 9),
        _flat(1000, 11),
        _candle(2000, 12, 13, 12, 13),
    ]

    report = smc.build(candles)

    assert len(report.fvgs) == 1
    gap = report.fvgs[0]
    assert gap.kind == "bullish"
    assert gap.bottom == 10
    assert gap.top == 12
    assert gap.open_time_ms == 2000
    assert gap.filled_pct == 0
    assert not gap.mitigated
    assert not gap.filled
    assert gap.mitigated_at_ms is None


def test_bearish_gap_is_the_mirror() -> None:
    candles = [
        _candle(0, 11, 13, 10, 11),
        _flat(1000, 9),
        _candle(2000, 8, 9, 7, 8),
    ]

    report = smc.build(candles)

    assert len(report.fvgs) == 1
    gap = report.fvgs[0]
    assert gap.kind == "bearish"
    assert gap.top == 10
    assert gap.bottom == 9


def test_partial_mitigation_records_fill_and_first_touch() -> None:
    candles = [
        _candle(0, 9, 10, 8, 9),
        _flat(1000, 11),
        _candle(2000, 12, 13, 12, 13),
        # Trades halfway into the 10-12 gap.
        _candle(3000, 12, 12, 11, 11),
    ]

    gap = smc.build(candles).fvgs[0]

    assert gap.mitigated
    assert not gap.filled
    assert gap.filled_pct == pytest.approx(50.0)
    assert gap.mitigated_at_ms == 3000


def test_full_fill_is_complete() -> None:
    candles = [
        _candle(0, 9, 10, 8, 9),
        _flat(1000, 11),
        _candle(2000, 12, 13, 12, 13),
        _candle(3000, 12, 12, 9, 9),
    ]

    gap = smc.build(candles).fvgs[0]

    assert gap.mitigated
    assert gap.filled
    assert gap.filled_pct == pytest.approx(100.0)


def test_price_that_stays_above_the_gap_leaves_it_live() -> None:
    candles = [
        _candle(0, 9, 10, 8, 9),
        _flat(1000, 11),
        _candle(2000, 12, 13, 12, 13),
        _candle(3000, 13, 14, 12.5, 13.5),
    ]

    gap = smc.build(candles).fvgs[0]

    assert not gap.mitigated
    assert gap.filled_pct == 0


def test_nearest_live_gaps_bracket_the_close() -> None:
    candles = [
        # Bullish gap 10-12, later filled.
        _candle(0, 9, 10, 8, 9),
        _flat(1000, 11),
        _candle(2000, 12, 13, 12, 13),
        # Second bullish gap 12-14 and a bearish gap 13.5-14 above it.
        _candle(3000, 13, 15, 14, 14.5),
        _flat(4000, 14),
        _candle(5000, 14, 13.5, 12.5, 13),
        # Fill both bullish gaps; the bearish gap stays untouched.
        _candle(6000, 13, 13, 9, 9.5),
    ]

    report = smc.build(candles)

    assert report.close == 9.5
    assert report.nearest_gap_above is not None
    assert report.nearest_gap_above.top == 14
    assert report.nearest_gap_above.bottom == 13.5
    assert report.nearest_gap_below is None


def test_order_block_is_the_last_opposite_candle_before_displacement() -> None:
    candles = [
        _flat(0, 10),
        _flat(1000, 10),
        _candle(2000, 10, 10.5, 9, 9.5),  # bearish origin
        _candle(3000, 9.5, 15, 9.4, 15),  # bullish displacement
        _flat(4000, 15),
    ]

    report = smc.build(candles)

    assert len(report.order_blocks) == 1
    block = report.order_blocks[0]
    assert block.kind == "bullish"
    assert block.top == 10.5
    assert block.bottom == 9
    assert block.open_time_ms == 2000
    assert not block.invalidated


def test_order_block_mitigation_and_invalidation() -> None:
    candles = [
        _flat(0, 10),
        _flat(1000, 10),
        _candle(2000, 10, 10.5, 9, 9.5),
        _candle(3000, 9.5, 15, 9.4, 15),
        # Trades back into the block, then closes below it.
        _candle(4000, 15, 15, 10, 10.2),
        _candle(5000, 10.2, 10.3, 8, 8.5),
    ]

    block = smc.build(candles).order_blocks[0]

    assert block.mitigated
    assert block.invalidated
    assert block.mitigated_at_ms == 4000


def test_a_quiet_candle_is_not_a_displacement() -> None:
    candles = [
        _flat(0, 10),
        _candle(1000, 10, 10.5, 9, 9.5),
        _candle(2000, 9.5, 10, 9.4, 9.6),
    ]

    assert smc.build(candles).order_blocks == ()


def test_empty_and_short_windows() -> None:
    empty = smc.build([])
    assert empty.bars == 0
    assert empty.fvgs == ()
    assert empty.nearest_gap_above is None

    short = smc.build([_flat(0, 10), _flat(1000, 10)])
    assert short.fvgs == ()
    assert short.order_blocks == ()


def test_displacement_is_validated() -> None:
    with pytest.raises(ValidationError, match="displacement_atr"):
        smc.checked_displacement(0)
    with pytest.raises(ValidationError, match="displacement_atr"):
        smc.checked_displacement(11)


async def test_service_reads_the_normalized_symbol() -> None:
    candles = [
        _candle(0, 9, 10, 8, 9),
        _flat(1000, 11),
        _candle(2000, 12, 13, 12, 13),
    ]
    repo = FakeReadRepository(candles=candles)

    report = await QueryService(repo).smc_structure(
        TENANT_ID, " btcusdt ", "1h", 0, 10**12, 1.0
    )

    assert repo.calls[0][1] == "BTCUSDT"
    assert len(report.fvgs) == 1


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms must not be after to_ms"),
        ({"displacement_atr": 0.0}, "displacement_atr"),
    ],
)
async def test_service_rejects_invalid_requests(
    kwargs: dict[str, Any], message: str
) -> None:
    params: dict[str, Any] = {
        "interval": "1m",
        "from_ms": 0,
        "to_ms": 1_000,
        "displacement_atr": 1.0,
    }
    params.update(kwargs)

    with pytest.raises(ValidationError, match=message):
        await QueryService(FakeReadRepository()).smc_structure(
            TENANT_ID,
            "BTCUSDT",
            params["interval"],
            params["from_ms"],
            params["to_ms"],
            params["displacement_atr"],
        )


async def test_route_returns_the_structure() -> None:
    candles = [
        _candle(0, 9, 10, 8, 9),
        _flat(1000, 11),
        _candle(2000, 12, 13, 12, 13),
    ]
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository(candles=candles))
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/smc",
            params={"symbol": "btcusdt", "interval": "1h", "displacement_atr": 1.5},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["bars"] == 3
    assert len(body["fvgs"]) == 1
    assert body["fvgs"][0]["kind"] == "bullish"


@pytest.mark.parametrize(
    "params",
    [
        {"displacement_atr": 0.01},
        {"displacement_atr": 20},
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
            "/v1/smc",
            params={"symbol": "BTCUSDT", **params},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
