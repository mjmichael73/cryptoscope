"""Tests for swing-pivot support and resistance levels."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import levels
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _from_highs(highs: list[float], close: float | None = None) -> list[Candle]:
    """Candles with the given highs, flat lows, and an optional final close."""
    last = close if close is not None else highs[-1]
    return [
        Candle(
            open_time_ms=index * 60_000,
            open=high,
            high=high,
            low=0.0,
            close=last if index == len(highs) - 1 else high,
            volume=1.0,
        )
        for index, high in enumerate(highs)
    ]


def _app(repo: FakeReadRepository) -> Any:
    app = create_app(Settings())
    app.state.query_service = QueryService(repo)
    return app


async def _get(params: dict[str, Any], repo: FakeReadRepository) -> Any:
    async with AsyncClient(
        transport=ASGITransport(app=_app(repo)), base_url="http://test"
    ) as client:
        return await client.get(
            "/v1/levels", params=params, headers={"X-Tenant-Id": TENANT_ID}
        )


def test_swing_highs_and_lows_need_a_full_window() -> None:
    found = levels.pivots(_from_highs([100, 105, 102, 106, 101, 104, 100]), 1)

    assert [pivot.price for pivot in found] == [105, 106, 104]


def test_edge_bars_are_never_pivots() -> None:
    # The peak sits one bar from the start, so a lookback of 2 cannot see it.
    found = levels.pivots(_from_highs([5, 10, 5, 5, 5, 5]), 2)

    assert found == []


def test_flat_tops_are_not_pivots() -> None:
    # Neither plateau bar strictly beats the other, so a flat top yields none.
    found = levels.pivots(_from_highs([1, 3, 3, 1]), 1)

    assert found == []


def test_nearby_pivots_cluster_into_one_level() -> None:
    result = levels.build(
        _from_highs([100, 105, 102, 106, 101, 104, 100], close=103),
        lookback=1,
        tolerance_pct=1.0,
        max_levels=8,
        min_touches=2,
    )

    assert result.pivot_count == 3
    assert len(result.levels) == 1
    level = result.levels[0]
    assert level.price == pytest.approx(104.5)
    assert level.touches == 2
    assert level.last_touch_ms == 5 * 60_000
    # 104.5 sits above the 103 close.
    assert level.kind == "resistance"


def test_a_level_below_the_close_is_support() -> None:
    result = levels.build(
        _from_highs([100, 105, 102, 106, 101, 104, 100], close=110),
        lookback=1,
        tolerance_pct=1.0,
        min_touches=2,
    )

    assert [level.kind for level in result.levels] == ["support"]


def test_wider_tolerance_merges_more_touches() -> None:
    candles = _from_highs([100, 105, 102, 106, 101, 104, 100], close=103)

    narrow = levels.build(candles, lookback=1, tolerance_pct=1.0, min_touches=2)
    wide = levels.build(candles, lookback=1, tolerance_pct=2.0, min_touches=2)

    assert narrow.levels[0].touches == 2
    assert wide.levels[0].touches == 3


def test_min_touches_filters_single_pivots() -> None:
    result = levels.build(
        _from_highs([100, 105, 102, 106, 101, 104, 100]),
        lookback=1,
        tolerance_pct=1.0,
        min_touches=1,
    )

    assert {level.touches for level in result.levels} == {1, 2}


def test_levels_rank_by_touches_and_respect_the_cap() -> None:
    result = levels.build(
        _from_highs([100, 105, 102, 106, 101, 104, 100]),
        lookback=1,
        tolerance_pct=1.0,
        max_levels=1,
        min_touches=1,
    )

    assert len(result.levels) == 1
    assert result.levels[0].touches == 2


def test_empty_window_has_no_levels() -> None:
    result = levels.build([])

    assert result.close == 0.0
    assert result.pivot_count == 0
    assert result.levels == ()


@pytest.mark.parametrize(
    ("check", "value"),
    [
        (levels.checked_lookback, 0),
        (levels.checked_lookback, 51),
        (levels.checked_tolerance, 0.01),
        (levels.checked_tolerance, 6.0),
        (levels.checked_max_levels, 0),
        (levels.checked_max_levels, 51),
        (levels.checked_min_touches, 0),
        (levels.checked_min_touches, 11),
    ],
)
def test_parameter_bounds_are_validated(check: Any, value: float) -> None:
    with pytest.raises(ValidationError):
        check(value)


async def test_service_reads_the_normalized_symbol() -> None:
    repo = FakeReadRepository(candles=_from_highs([100, 105, 102, 106, 101, 104, 100]))

    await QueryService(repo).get_levels(
        TENANT_ID, " btcusdt ", "1h", 0, 1_000, 1, 1.0, 8, 2
    )

    assert repo.calls[0][1] == "BTCUSDT"


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms must not be after to_ms"),
        ({"from_ms": -1}, "must not be negative"),
        ({"lookback": 0}, "lookback must be between"),
        ({"tolerance_pct": 9.0}, "tolerance_pct must be between"),
        ({"max_levels": 0}, "max_levels must be between"),
        ({"min_touches": 0}, "min_touches must be between"),
    ],
)
async def test_service_rejects_invalid_requests(
    kwargs: dict[str, Any], message: str
) -> None:
    repo = FakeReadRepository(candles=[])
    params: dict[str, Any] = {
        "interval": "1m",
        "from_ms": 0,
        "to_ms": 1_000,
        "lookback": 5,
        "tolerance_pct": 0.5,
        "max_levels": 8,
        "min_touches": 2,
    }
    params.update(kwargs)

    with pytest.raises(ValidationError, match=message):
        await QueryService(repo).get_levels(
            TENANT_ID,
            "BTCUSDT",
            params["interval"],
            params["from_ms"],
            params["to_ms"],
            params["lookback"],
            params["tolerance_pct"],
            params["max_levels"],
            params["min_touches"],
        )


async def test_route_returns_levels() -> None:
    repo = FakeReadRepository(
        candles=_from_highs([100, 105, 102, 106, 101, 104, 100], close=103)
    )

    response = await _get(
        {"symbol": "btcusdt", "interval": "1h", "lookback": 1, "tolerance_pct": 1.0},
        repo,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["pivot_count"] == 3
    assert body["levels"] == [
        {
            "price": pytest.approx(104.5),
            "kind": "resistance",
            "touches": 2,
            "last_touch_ms": 300_000,
        }
    ]


@pytest.mark.parametrize(
    "params",
    [
        {"symbol": "BTCUSDT", "lookback": 0},
        {"symbol": "BTCUSDT", "tolerance_pct": 9},
        {"symbol": "BTCUSDT", "max_levels": 0},
        {"symbol": "BTCUSDT", "min_touches": 0},
        {"symbol": "BTCUSDT", "from_ms": 10, "to_ms": 5},
        {"symbol": "BTCUSDT", "interval": "7m"},
    ],
)
async def test_route_maps_bad_parameters_to_422(params: dict[str, Any]) -> None:
    response = await _get(params, FakeReadRepository(candles=[]))

    assert response.status_code == 422
