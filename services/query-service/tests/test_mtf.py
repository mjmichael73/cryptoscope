"""Tests for multi-timeframe trend and momentum alignment."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import mtf
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _series(
    closes: list[float], step_ms: int = 60_000, spread: float = 0.0
) -> list[Candle]:
    return [
        Candle(
            open_time_ms=index * step_ms,
            open=close,
            high=close + spread,
            low=close - spread,
            close=close,
            volume=1.0,
        )
        for index, close in enumerate(closes)
    ]


def _rows(alignment: mtf.Alignment) -> dict[str, mtf.IntervalScore]:
    return {row.interval: row for row in alignment.intervals}


def test_rising_series_reads_as_a_bullish_alignment() -> None:
    alignment = mtf.build({"1h": _series([100.0 + index for index in range(60)])})

    row = _rows(alignment)["1h"]
    assert row.trend == "up"
    assert row.momentum == "bullish"
    assert row.score > 0.5
    assert alignment.label == "bullish"
    assert (alignment.aligned, alignment.total) == (1, 1)


def test_falling_series_reads_as_a_bearish_alignment() -> None:
    alignment = mtf.build({"1h": _series([200.0 - index for index in range(60)])})

    row = _rows(alignment)["1h"]
    assert row.trend == "down"
    assert row.momentum == "bearish"
    assert row.score < -0.5
    assert alignment.label == "bearish"
    assert (alignment.aligned, alignment.total) == (1, 1)


def test_flat_series_is_neutral_not_bullish() -> None:
    alignment = mtf.build({"1h": _series([100.0] * 60)})

    row = _rows(alignment)["1h"]
    assert row.trend == "flat"
    assert row.momentum == "neutral"
    assert row.score == pytest.approx(0.0)
    assert alignment.label == "mixed"


def test_short_series_is_omitted_rather_than_scored_neutral() -> None:
    alignment = mtf.build({"1m": _series([100.0, 101.0, 102.0])})

    assert alignment.intervals == ()
    assert (alignment.aligned, alignment.total) == (0, 0)
    assert alignment.label == "mixed"


def test_a_daily_agreement_outweighs_one_minute_noise() -> None:
    rising = _series([100.0 + index for index in range(60)])
    falling = _series([200.0 - index for index in range(60)])

    alignment = mtf.build({"1m": falling, "1d": rising})

    assert alignment.label == "bullish"
    assert alignment.score > 0
    # The weights the API docs promise: duration order, one per interval.
    assert mtf.INTERVAL_WEIGHTS == {"1m": 1, "5m": 2, "1h": 3, "1d": 4}


def test_zero_atr_does_not_divide_by_zero() -> None:
    alignment = mtf.build({"1h": _series([100.0] * 60)})

    row = _rows(alignment)["1h"]
    assert row.atr_pct == 0.0
    assert row.score == pytest.approx(0.0)


def test_intervals_keep_the_canonical_order() -> None:
    candles = _series([100.0 + index for index in range(60)])

    alignment = mtf.build({"1d": candles, "1m": candles, "1h": candles})

    assert [row.interval for row in alignment.intervals] == ["1m", "1h", "1d"]


def test_scores_stay_bounded_for_an_explosive_series() -> None:
    alignment = mtf.build(
        {"1h": _series([100.0 * (1.5**index) for index in range(40)])}
    )

    row = _rows(alignment)["1h"]
    assert -1.0 <= row.score <= 1.0
    assert -1.0 <= alignment.score <= 1.0


# --- service -----------------------------------------------------------------


async def test_service_reads_each_requested_interval_once_and_scopes_tenant() -> None:
    repo = FakeReadRepository(candles=_series([100.0 + index for index in range(60)]))
    service = QueryService(repo)

    alignment = await service.mtf_alignment(
        TENANT_ID, "btcusdt", ["1h", "1d"], bars=60, to_ms=3_540_000
    )

    assert [(call[1], call[2]) for call in repo.calls] == [
        ("BTCUSDT", "1h"),
        ("BTCUSDT", "1d"),
    ]
    assert all(call[0] == TENANT_ID for call in repo.calls)
    assert alignment.total == 2


async def test_service_dedupes_repeated_intervals() -> None:
    repo = FakeReadRepository(candles=_series([100.0 + index for index in range(60)]))
    service = QueryService(repo)

    alignment = await service.mtf_alignment(
        TENANT_ID, "BTCUSDT", ["1h", "1h"], bars=60, to_ms=3_540_000
    )

    assert [call[2] for call in repo.calls] == ["1h"]
    assert alignment.total == 1


@pytest.mark.parametrize(
    "intervals",
    [[], ["3m"]],
)
async def test_service_rejects_an_invalid_interval_set(intervals: list[str]) -> None:
    service = QueryService(FakeReadRepository())

    with pytest.raises(ValidationError):
        await service.mtf_alignment(TENANT_ID, "BTCUSDT", intervals)


@pytest.mark.parametrize("bars", [0, mtf.MIN_BARS - 1, 501])
async def test_service_rejects_bars_out_of_bounds(bars: int) -> None:
    service = QueryService(FakeReadRepository())

    with pytest.raises(ValidationError):
        await service.mtf_alignment(TENANT_ID, "BTCUSDT", ["1h"], bars=bars)


async def test_service_rejects_an_empty_symbol() -> None:
    service = QueryService(FakeReadRepository())

    with pytest.raises(ValidationError):
        await service.mtf_alignment(TENANT_ID, "  ", ["1h"])


# --- route -------------------------------------------------------------------


async def test_route_returns_the_alignment() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=_series([100.0 + index for index in range(60)]))
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/mtf-alignment",
            params={"symbol": "btcusdt", "intervals": "1h", "bars": 60, "to_ms": 3_540_000},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["intervals"][0]["interval"] == "1h"
    assert body["consensus"]["label"] == "bullish"
    assert body["consensus"]["total"] == 1


async def test_route_maps_bad_parameters_to_422() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository(candles=[]))
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/mtf-alignment",
            params={"symbol": "BTCUSDT", "intervals": "7m"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
