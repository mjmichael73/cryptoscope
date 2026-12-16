"""Tests for the candle data-quality audit."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import data_quality, screening
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository

STEP_MS = 60_000


def _grid(count: int, start_ms: int = 0, close: float = 100.0, volume: float = 1.0) -> list[Candle]:
    return [
        Candle(
            open_time_ms=start_ms + index * STEP_MS,
            open=close,
            high=close + 1,
            low=close - 1,
            close=close,
            volume=volume,
        )
        for index in range(count)
    ]


def _audit(candles: list[Candle], **kwargs: object) -> data_quality.SeriesAudit:
    return data_quality.audit_series("BTCUSDT", candles, STEP_MS, **kwargs)  # type: ignore[arg-type]


def test_a_complete_grid_is_healthy() -> None:
    audit = _audit(_grid(10))

    assert audit.status == "ok"
    assert audit.coverage_pct == pytest.approx(100.0)
    assert audit.gap_count == 0
    assert audit.expected_bars == 10
    assert audit.max_gap_ms == 0
    assert audit.duplicates == 0
    assert audit.zero_volume == 0


def test_a_missing_middle_is_counted_as_one_gap() -> None:
    candles = _grid(5) + _grid(5, start_ms=8 * STEP_MS)

    audit = _audit(candles)

    # The span from bar 0 to bar 12 is 13 bars, 10 of them stored.
    assert audit.expected_bars == 13
    assert audit.gap_count == 1
    # Three bars are missing between index 4 and index 8.
    assert audit.missing_bars == 3
    assert audit.max_gap_ms == 4 * STEP_MS
    assert audit.coverage_pct == pytest.approx(76.92)
    assert audit.status == "degraded"


def test_two_separate_gaps_count_separately() -> None:
    candles = _grid(3) + _grid(2, start_ms=4 * STEP_MS) + _grid(2, start_ms=7 * STEP_MS)

    audit = _audit(candles)

    assert audit.gap_count == 2
    assert audit.missing_bars == 2


def test_leading_gap_is_measured_from_the_first_bar() -> None:
    # The first candle is what sets the grid; a late start is not a gap.
    candles = _grid(5, start_ms=10 * STEP_MS)

    audit = _audit(candles)

    assert audit.gap_count == 0
    assert audit.coverage_pct == pytest.approx(100.0)


def test_duplicate_timestamps_are_reported() -> None:
    candles = _grid(5) + [_grid(1, start_ms=2 * STEP_MS)[0]]

    audit = _audit(candles)

    assert audit.duplicates == 1
    assert audit.status == "degraded"


def test_zero_volume_bars_are_counted() -> None:
    candles = _grid(5)
    candles[1] = Candle(
        open_time_ms=candles[1].open_time_ms,
        open=100,
        high=101,
        low=99,
        close=100,
        volume=0.0,
    )

    audit = _audit(candles)

    assert audit.zero_volume == 1


def test_staleness_is_measured_against_the_reference_time() -> None:
    candles = _grid(5)  # newest opens at 4 * STEP_MS

    fresh = _audit(candles, now_ms=5 * STEP_MS)
    stale = _audit(candles, now_ms=100 * STEP_MS)

    assert fresh.stale is False
    assert stale.stale is True
    # The tolerance is two intervals; the newest bar is far past it.
    assert stale.stale_after_ms == 2 * STEP_MS
    assert stale.status == "stale"


def test_off_grid_timestamps_are_counted_and_degraded() -> None:
    # 90s and 150s are not multiples of the 60s step from the first bar.
    candles = _grid(2) + [
        Candle(
            open_time_ms=90_000,
            open=100,
            high=101,
            low=99,
            close=100,
            volume=1.0,
        ),
        Candle(
            open_time_ms=150_000,
            open=100,
            high=101,
            low=99,
            close=100,
            volume=1.0,
        ),
    ]

    audit = _audit(candles)

    assert audit.off_grid == 2
    assert audit.coverage_pct <= 100.0
    assert audit.missing_bars >= 0
    assert audit.status == "degraded"


def test_an_empty_series_is_reported_not_crashed() -> None:
    audit = _audit([])

    assert audit.status == "empty"
    assert audit.bars == 0
    assert audit.expected_bars == 0
    assert audit.coverage_pct == pytest.approx(0.0)


def test_low_coverage_is_degraded_even_with_one_gap() -> None:
    candles = _grid(2) + _grid(2, start_ms=10 * STEP_MS)

    audit = _audit(candles)

    # The span from 0 to 11 is 12 bars; 4 are stored.
    assert audit.coverage_pct == pytest.approx(33.33)
    assert audit.status == "degraded"


def test_the_report_summarizes_and_ranks_the_worst_series() -> None:
    series = {
        "OKUSDT": _grid(10),
        "GAPPYUSDT": _grid(5) + _grid(5, start_ms=8 * STEP_MS),
        "EMPTYUSDT": [],
    }

    report = data_quality.build(series, STEP_MS)

    assert report.symbols == 3
    assert report.healthy == 1
    assert report.degraded == 1
    assert report.empty == 1
    assert report.total_bars == 20
    assert report.total_missing == 3
    # Ranked worst first, and the healthy series is still listed after it.
    assert [row.symbol for row in report.worst][:2] == ["GAPPYUSDT", "OKUSDT"]


def test_the_report_filters_by_minimum_coverage() -> None:
    series = {"OKUSDT": _grid(10), "GAPPYUSDT": _grid(5) + _grid(5, start_ms=8 * STEP_MS)}

    report = data_quality.build(series, STEP_MS, min_coverage_pct=90.0)

    assert [row.symbol for row in report.rows] == ["OKUSDT"]
    # The summary still describes both scanned series.
    assert report.symbols == 2


def test_min_coverage_keeps_empty_series() -> None:
    # Characterizes the documented exception: an empty series is the worst
    # state, so a coverage filter must not hide it.
    series = {"OKUSDT": _grid(10), "EMPTYUSDT": []}

    report = data_quality.build(series, STEP_MS, min_coverage_pct=90.0)

    assert [row.symbol for row in report.rows] == ["OKUSDT", "EMPTYUSDT"]


def test_the_report_respects_the_row_limit() -> None:
    series = {f"S{index}USDT": _grid(5) for index in range(5)}

    report = data_quality.build(series, STEP_MS, limit=2)

    assert len(report.rows) == 2
    # The summary still describes everything that was scanned.
    assert report.symbols == 5


# --- service -----------------------------------------------------------------


async def test_service_reads_each_symbol_and_scopes_tenant() -> None:
    repo = FakeReadRepository(
        symbols=["BTCUSDT", "ETHUSDT"],
        screener_series={"BTCUSDT": _grid(10), "ETHUSDT": _grid(10)},
    )
    service = QueryService(repo)

    result = await service.data_quality(TENANT_ID, "1m", 0, 9 * STEP_MS)

    assert repo.screener_calls == [(TENANT_ID, "1m", 0, 9 * STEP_MS)]
    assert result.report.symbols == 2
    assert result.report.healthy == 2


async def test_service_narrows_to_one_symbol() -> None:
    repo = FakeReadRepository(
        symbols=["BTCUSDT", "ETHUSDT"],
        candles=_grid(10),
        screener_series={"BTCUSDT": _grid(10), "ETHUSDT": _grid(10)},
    )
    service = QueryService(repo)

    result = await service.data_quality(
        TENANT_ID, "1m", 0, 9 * STEP_MS, symbol="btcusdt"
    )

    assert result.report.symbols == 1
    assert result.report.rows[0].symbol == "BTCUSDT"
    # A single-symbol audit reads that series only, not every tracked symbol.
    assert repo.calls == [(TENANT_ID, "BTCUSDT", "1m", 0, 9 * STEP_MS)]
    assert repo.screener_calls == []


async def test_service_defaults_to_a_bounded_recent_window() -> None:
    repo = FakeReadRepository(symbols=["BTCUSDT"], screener_series={"BTCUSDT": _grid(10)})
    service = QueryService(repo)
    end = 10 * 86_400_000
    step = screening.INTERVAL_MS

    await service.data_quality(TENANT_ID, "1m", to_ms=end)
    await service.data_quality(TENANT_ID, "1h", to_ms=end)

    _, _, from_1m, to_1m = repo.screener_calls[0]
    _, _, from_1h, to_1h = repo.screener_calls[1]
    # Never all history: a week, capped at the bar limit for fine intervals.
    assert to_1m == to_1h == end
    assert to_1m - from_1m == screening.MAX_BARS * step["1m"]
    assert to_1h - from_1h == 7 * 86_400_000


async def test_service_rejects_a_window_over_the_bar_cap() -> None:
    service = QueryService(FakeReadRepository())

    with pytest.raises(ValidationError, match="at most 5000"):
        await service.data_quality(
            TENANT_ID, "1m", 0, (screening.MAX_BARS + 1) * STEP_MS
        )


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"interval": "7m"}, "interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms"),
        ({"min_coverage_pct": 150.0}, "min_coverage"),
        ({"limit": 0}, "limit"),
    ],
)
async def test_service_rejects_bad_parameters(
    kwargs: dict[str, object], match: str
) -> None:
    service = QueryService(FakeReadRepository())
    params: dict[str, object] = {
        "tenant_id": TENANT_ID,
        "interval": "1m",
        "from_ms": 0,
        "to_ms": 10_000,
    }
    params.update(kwargs)

    with pytest.raises(ValidationError, match=match):
        await service.data_quality(**params)  # type: ignore[arg-type]


# --- route -------------------------------------------------------------------


async def test_route_returns_the_audit() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(
            symbols=["BTCUSDT"],
            screener_series={"BTCUSDT": _grid(5) + _grid(5, start_ms=8 * STEP_MS)},
        )
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/data-quality",
            params={"interval": "1m", "from_ms": 0, "to_ms": 12 * STEP_MS},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["interval"] == "1m"
    assert body["symbols"] == 1
    assert body["degraded"] == 1
    assert body["rows"][0]["symbol"] == "BTCUSDT"
    assert body["rows"][0]["missing_bars"] == 3


async def test_route_maps_bad_parameters_to_422() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/data-quality",
            params={"min_coverage_pct": 150},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
