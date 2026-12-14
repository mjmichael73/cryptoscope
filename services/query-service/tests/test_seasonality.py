"""Tests for the seasonality heatmap."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import seasonality
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository

# January 5, 2026 is a Monday.
MONDAY = datetime(2026, 1, 5, tzinfo=UTC)


def _ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def _series(closes: list[float], step: timedelta = timedelta(hours=1)) -> list[Candle]:
    return [
        Candle(
            open_time_ms=_ms(MONDAY + index * step),
            open=close,
            high=close,
            low=close,
            close=close,
            volume=1.0,
        )
        for index, close in enumerate(closes)
    ]


def _cell(report: seasonality.SeasonalityReport, weekday: int, hour: int):
    return next(
        cell
        for cell in report.cells
        if cell.weekday == weekday and cell.hour == hour
    )


def test_returns_belong_to_the_bar_that_closed_them() -> None:
    report = seasonality.build(_series([100, 101]))

    assert report.returns == 1
    assert _cell(report, 0, 0).samples == 0
    assert _cell(report, 0, 1).samples == 1


def test_means_hit_rate_and_pooled_summaries() -> None:
    report = seasonality.build(_series([100, 110, 99]))

    hour_one = next(bucket for bucket in report.hours if bucket.key == 1)
    hour_two = next(bucket for bucket in report.hours if bucket.key == 2)
    monday = next(bucket for bucket in report.weekdays if bucket.key == 0)

    assert hour_one.mean_return_pct == pytest.approx(10.0)
    assert hour_one.hit_rate_pct == pytest.approx(100.0)
    assert hour_two.mean_return_pct == pytest.approx(-10.0)
    assert hour_two.hit_rate_pct == pytest.approx(0.0)
    assert monday.mean_return_pct == pytest.approx(0.0)
    assert monday.hit_rate_pct == pytest.approx(50.0)


def test_median_interpolates_for_an_even_sample() -> None:
    # Returns +1%, +2%, +3%, +4%, all inside Monday hour 0.
    report = seasonality.build(
        _series([100, 101, 103.02, 106.1106, 110.355024], step=timedelta(minutes=1))
    )

    cell = _cell(report, 0, 0)
    assert cell.samples == 4
    assert cell.median_return_pct == pytest.approx(2.5)
    assert cell.mean_return_pct == pytest.approx(2.5)


def test_every_view_totals_the_same_samples() -> None:
    report = seasonality.build(_series([100, 101, 102, 101, 103]))

    assert report.returns == 4
    assert sum(cell.samples for cell in report.cells) == 4
    assert sum(bucket.samples for bucket in report.hours) == 4
    assert sum(bucket.samples for bucket in report.weekdays) == 4


def test_empty_buckets_report_none_not_zero() -> None:
    report = seasonality.build(_series([100, 101]))

    untouched = _cell(report, 3, 12)
    assert untouched.samples == 0
    assert untouched.mean_return_pct is None
    assert untouched.median_return_pct is None
    assert untouched.hit_rate_pct is None


def test_best_and_worst_cells_point_at_the_extremes() -> None:
    timestamps = [MONDAY, MONDAY + timedelta(hours=1), MONDAY + timedelta(days=1, hours=2)]
    closes = [100, 110, 99]
    candles = [
        Candle(
            open_time_ms=_ms(moment),
            open=close,
            high=close,
            low=close,
            close=close,
            volume=1.0,
        )
        for moment, close in zip(timestamps, closes)
    ]

    report = seasonality.build(candles)

    assert (report.best_cell.weekday, report.best_cell.hour) == (0, 1)
    assert report.best_cell.mean_return_pct == pytest.approx(10.0)
    assert (report.worst_cell.weekday, report.worst_cell.hour) == (1, 2)
    assert report.worst_cell.mean_return_pct == pytest.approx(-10.0)


def test_empty_window_has_a_full_empty_grid() -> None:
    report = seasonality.build([])

    assert report.bars == 0
    assert report.returns == 0
    assert len(report.cells) == 168
    assert all(cell.samples == 0 for cell in report.cells)
    assert report.best_cell is None
    assert report.worst_cell is None


def test_a_zero_previous_close_is_skipped() -> None:
    report = seasonality.build(_series([0, 100]))

    assert report.returns == 0


async def test_service_reads_the_normalized_symbol() -> None:
    repo = FakeReadRepository(candles=_series([100, 101]))

    await QueryService(repo).get_seasonality(TENANT_ID, " btcusdt ", "1h", 0, 10**12)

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
        await QueryService(FakeReadRepository()).get_seasonality(
            TENANT_ID,
            "BTCUSDT",
            params["interval"],
            params["from_ms"],
            params["to_ms"],
        )


async def test_route_returns_the_grid() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=_series([100, 110, 99]))
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/seasonality",
            params={"symbol": "btcusdt", "interval": "1h"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["returns"] == 2
    assert len(body["cells"]) == 168
    assert len(body["hours"]) == 24
    assert len(body["weekdays"]) == 7
    assert body["best_cell"]["hour"] == 1


@pytest.mark.parametrize(
    "params",
    [
        {"symbol": "BTCUSDT", "from_ms": 10, "to_ms": 5},
        {"symbol": "BTCUSDT", "from_ms": -1},
        {"symbol": "BTCUSDT", "interval": "7m"},
    ],
)
async def test_route_maps_bad_parameters_to_422(params: dict[str, Any]) -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository(candles=[]))
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/seasonality", params=params, headers={"X-Tenant-Id": TENANT_ID}
        )

    assert response.status_code == 422
