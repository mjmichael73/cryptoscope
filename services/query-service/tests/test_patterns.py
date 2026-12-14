"""Tests for candlestick pattern detection."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import patterns
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _candle(
    open_: float,
    high: float,
    low: float,
    close: float,
    index: int = 0,
) -> Candle:
    return Candle(
        open_time_ms=index * 60_000,
        open=open_,
        high=high,
        low=low,
        close=close,
        volume=1.0,
    )


def _names(candles: list[Candle]) -> list[str]:
    return [hit.pattern for hit in patterns.detect(candles)]


def _app(repo: FakeReadRepository) -> Any:
    app = create_app(Settings())
    app.state.query_service = QueryService(repo)
    return app


async def _get(params: dict[str, Any], repo: FakeReadRepository) -> Any:
    async with AsyncClient(
        transport=ASGITransport(app=_app(repo)), base_url="http://test"
    ) as client:
        return await client.get(
            "/v1/patterns", params=params, headers={"X-Tenant-Id": TENANT_ID}
        )


def test_doji_needs_a_small_body_relative_to_the_range() -> None:
    assert "doji" in _names([_candle(100, 102, 98, 100.2)])
    assert "doji" not in _names([_candle(100, 102, 98, 101)])


def test_zero_range_bar_is_not_a_doji() -> None:
    assert _names([_candle(100, 100, 100, 100)]) == []


def test_hammer_needs_a_dominant_lower_wick() -> None:
    assert "hammer" in _names([_candle(100, 103, 94, 102)])
    assert "hammer" not in _names([_candle(100, 103, 97, 102)])


def test_shooting_star_needs_a_dominant_upper_wick() -> None:
    assert "shooting_star" in _names([_candle(102, 108, 99, 100)])
    assert "shooting_star" not in _names([_candle(102, 105, 99, 100)])


def test_bullish_engulfing_covers_the_previous_body() -> None:
    previous = _candle(105, 106, 99, 100, index=0)
    assert "bullish_engulfing" in _names(
        [previous, _candle(99, 107, 98, 106, index=1)]
    )
    assert "bullish_engulfing" not in _names(
        [previous, _candle(99, 105, 98, 104, index=1)]
    )


def test_bearish_engulfing_covers_the_previous_body() -> None:
    previous = _candle(100, 106, 99, 105, index=0)
    assert "bearish_engulfing" in _names(
        [previous, _candle(106, 107, 98, 99, index=1)]
    )
    assert "bearish_engulfing" not in _names(
        [previous, _candle(106, 107, 101, 102, index=1)]
    )


def test_morning_star_needs_a_small_middle_and_a_strong_close() -> None:
    first = _candle(110, 111, 99, 100, index=0)
    middle = _candle(99, 100, 97, 98, index=1)
    assert "morning_star" in _names(
        [first, middle, _candle(99, 107, 98, 106, index=2)]
    )
    assert "morning_star" not in _names(
        [first, middle, _candle(99, 105, 98, 104, index=2)]
    )


def test_evening_star_mirrors_the_morning_star() -> None:
    first = _candle(100, 111, 99, 110, index=0)
    middle = _candle(110, 112, 109, 111, index=1)
    assert "evening_star" in _names(
        [first, middle, _candle(110, 111, 102, 104, index=2)]
    )
    assert "evening_star" not in _names(
        [first, middle, _candle(110, 111, 105, 106, index=2)]
    )


def test_three_white_soldiers_need_rising_bodies() -> None:
    soldiers = [
        _candle(100, 103, 99, 102, index=0),
        _candle(101, 105, 100, 104, index=1),
        _candle(103, 107, 102, 106, index=2),
    ]
    assert "three_white_soldiers" in _names(soldiers)

    # The third bar opens above the second body instead of inside it.
    broken = soldiers[:2] + [_candle(106, 108, 105, 107, index=2)]
    assert "three_white_soldiers" not in _names(broken)


def test_three_black_crows_need_falling_bodies() -> None:
    crows = [
        _candle(106, 107, 103, 104, index=0),
        _candle(105, 106, 101, 102, index=1),
        _candle(103, 104, 99, 100, index=2),
    ]
    assert "three_black_crows" in _names(crows)

    broken = crows[:2] + [_candle(98, 100, 97, 99, index=2)]
    assert "three_black_crows" not in _names(broken)


def test_a_bar_can_match_several_patterns_and_hits_are_ordered() -> None:
    hits = patterns.detect(
        [
            _candle(100, 100.3, 94, 100.2, index=0),
            _candle(100, 103, 99, 102, index=1),
        ]
    )

    names = [hit.pattern for hit in hits]
    assert "doji" in names and "hammer" in names
    assert [(hit.open_time_ms, hit.pattern) for hit in hits] == sorted(
        (hit.open_time_ms, hit.pattern) for hit in hits
    )
    assert all(hit.price > 0 for hit in hits)


def test_empty_window_has_no_patterns() -> None:
    assert patterns.detect([]) == ()


async def test_service_reads_the_normalized_symbol() -> None:
    repo = FakeReadRepository(candles=[_candle(100, 102, 98, 100.2)])

    await QueryService(repo).get_patterns(TENANT_ID, " btcusdt ", "1h", 0, 1_000)

    assert repo.calls[0][1] == "BTCUSDT"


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

    with pytest.raises(ValidationError, match=message):
        await QueryService(FakeReadRepository()).get_patterns(
            TENANT_ID,
            "BTCUSDT",
            params["interval"],
            params["from_ms"],
            params["to_ms"],
        )


async def test_route_returns_patterns() -> None:
    repo = FakeReadRepository(candles=[_candle(100, 102, 98, 100.2)])

    response = await _get({"symbol": "btcusdt", "interval": "1h"}, repo)

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["patterns"] == [
        {
            "open_time_ms": 0,
            "pattern": "doji",
            "direction": "neutral",
            "price": pytest.approx(100.2),
        }
    ]


@pytest.mark.parametrize(
    "params",
    [
        {"symbol": "BTCUSDT", "from_ms": 10, "to_ms": 5},
        {"symbol": "BTCUSDT", "from_ms": -1},
        {"symbol": "BTCUSDT", "interval": "7m"},
    ],
)
async def test_route_maps_bad_parameters_to_422(params: dict[str, Any]) -> None:
    response = await _get(params, FakeReadRepository(candles=[]))

    assert response.status_code == 422
