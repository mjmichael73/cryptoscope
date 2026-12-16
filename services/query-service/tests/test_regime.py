"""Tests for the market regime timeline."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import regime, screening
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository

STEP_MS = 3_600_000


def _series(closes: list[float], spread: float = 1.0) -> list[Candle]:
    return [
        Candle(
            open_time_ms=index * STEP_MS,
            open=close,
            high=close + spread,
            low=close - spread,
            close=close,
            volume=1.0,
        )
        for index, close in enumerate(closes)
    ]


def _by_regime(report: regime.RegimeReport) -> dict[str, regime.RegimeCount]:
    return {count.regime: count for count in report.distribution}


def test_a_monotonic_rise_is_all_uptrend() -> None:
    report = regime.build(_series([100.0 + index for index in range(120)]))

    assert report.current == "trend_up"
    assert report.current_segment is not None
    assert report.current_segment.regime == "trend_up"
    assert _by_regime(report)["trend_up"].share_pct == pytest.approx(100.0)
    assert _by_regime(report)["range"].bars == 0


def test_a_monotonic_fall_is_all_downtrend() -> None:
    report = regime.build(_series([300.0 - index for index in range(120)]))

    assert report.current == "trend_down"
    assert _by_regime(report)["trend_down"].share_pct == pytest.approx(100.0)


def test_an_oscillation_is_range_bound() -> None:
    report = regime.build(_series([100.0, 101.0] * 60))

    assert report.current == "range"
    assert _by_regime(report)["range"].bars == report.bars - report.window


def test_a_volatility_spike_is_flagged() -> None:
    candles = _series([100.0] * 100, spread=0.05) + _series(
        [100.0] * 20, spread=20.0
    )
    # Keep the open times monotonic after concatenating two series.
    candles = [
        Candle(
            open_time_ms=index * STEP_MS,
            open=candle.open,
            high=candle.high,
            low=candle.low,
            close=candle.close,
            volume=candle.volume,
        )
        for index, candle in enumerate(candles)
    ]

    report = regime.build(candles, window=10)

    assert report.current == "volatile"
    assert _by_regime(report)["volatile"].bars > 0


def test_consecutive_bars_merge_into_one_segment() -> None:
    report = regime.build(_series([100.0 + index for index in range(120)]))

    assert len(report.segments) == 1
    segment = report.segments[0]
    assert segment.bars == report.bars - report.window
    assert segment.change_pct == pytest.approx(
        (219.0 - 120.0) / 120.0 * 100.0
    )
    # end_ms is exclusive: the run of N bars spans N intervals, so a range
    # display does not stop one bar early.
    assert segment.end_ms - segment.start_ms == segment.bars * STEP_MS


def test_distribution_shares_sum_to_one_hundred() -> None:
    candles = _series([100.0 + index for index in range(60)]) + _series(
        [160.0, 161.0] * 30
    )
    candles = [
        Candle(
            open_time_ms=index * STEP_MS,
            open=candle.open,
            high=candle.high,
            low=candle.low,
            close=candle.close,
            volume=candle.volume,
        )
        for index, candle in enumerate(candles)
    ]

    report = regime.build(candles, window=10)

    assert len(report.distribution) >= 2
    assert sum(count.share_pct for count in report.distribution) == pytest.approx(
        100.0
    )


def test_classification_stays_linear_on_a_long_series() -> None:
    """Complexity guard, not a benchmark.

    The efficiency path and the volatility percentile are maintained
    incrementally, so 100k bars cost a small constant per bar. The budget sits
    well above the fixed cost and well below the per-bar window rescan it
    replaced (measured 1.76s before the fix), so a regression to quadratic
    work fails here while a slow machine does not.
    """
    import time

    candles = _series([100.0 + (index % 37) for index in range(100_000)])

    start = time.perf_counter()
    regime.build(candles, window=20)
    elapsed = time.perf_counter() - start

    assert elapsed < 0.75, f"regime classification took {elapsed:.2f}s for 100k bars"


def test_short_history_is_empty_rather_than_guessed() -> None:
    report = regime.build(_series([100.0 + index for index in range(10)]))

    assert report.current is None
    assert report.current_segment is None
    assert report.segments == ()
    assert report.distribution == ()


@pytest.mark.parametrize("window", [0, regime.MIN_WINDOW - 1, regime.MAX_WINDOW + 1])
def test_window_is_bounded(window: int) -> None:
    with pytest.raises(ValueError):
        regime.build(_series([100.0 + index for index in range(120)]), window=window)


@pytest.mark.parametrize("efficiency", [0.0, 0.95, 1.5])
def test_efficiency_is_bounded(efficiency: float) -> None:
    with pytest.raises(ValueError):
        regime.build(
            _series([100.0 + index for index in range(120)]),
            efficiency=efficiency,
        )


# --- service -----------------------------------------------------------------


async def test_service_reads_the_symbol_window_and_scopes_tenant() -> None:
    repo = FakeReadRepository(candles=_series([100.0 + index for index in range(120)]))
    service = QueryService(repo)

    report = await service.regime_timeline(
        TENANT_ID, "btcusdt", "1h", 0, 119 * STEP_MS, window=10
    )

    assert repo.calls == [(TENANT_ID, "BTCUSDT", "1h", 0, 119 * STEP_MS)]
    assert report.current == "trend_up"


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"interval": "7m"}, "interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms"),
        ({"window": 4}, "window"),
        ({"efficiency": 0.95}, "efficiency"),
    ],
)
async def test_service_rejects_bad_parameters(
    kwargs: dict[str, object], match: str
) -> None:
    service = QueryService(FakeReadRepository())
    params: dict[str, object] = {
        "tenant_id": TENANT_ID,
        "symbol": "BTCUSDT",
        "interval": "1h",
        "from_ms": 0,
        "to_ms": 10_000,
    }
    params.update(kwargs)

    with pytest.raises(ValidationError, match=match):
        await service.regime_timeline(**params)  # type: ignore[arg-type]


async def test_service_rejects_an_empty_symbol() -> None:
    service = QueryService(FakeReadRepository())

    with pytest.raises(ValidationError):
        await service.regime_timeline(TENANT_ID, "  ", "1h", 0, 10_000)


async def test_service_bounds_the_read() -> None:
    repo = FakeReadRepository(candles=_series([100.0 + index for index in range(120)]))
    service = QueryService(repo)

    await service.regime_timeline(TENANT_ID, "BTCUSDT", "1m", to_ms=10 * 86_400_000)

    _, _, _, from_ms, to_ms = repo.calls[0]
    # Never all history by default: at most the bar cap.
    assert to_ms == 10 * 86_400_000
    assert to_ms - from_ms == screening.MAX_BARS * 60_000
    with pytest.raises(ValidationError, match="at most 5000"):
        await service.regime_timeline(
            TENANT_ID, "BTCUSDT", "1m", 0, (screening.MAX_BARS + 1) * 60_000
        )


# --- route -------------------------------------------------------------------


async def test_route_returns_the_regime_timeline() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=_series([100.0 + index for index in range(120)]))
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/regime",
            params={
                "symbol": "btcusdt",
                "interval": "1h",
                "from_ms": 0,
                "to_ms": 119 * STEP_MS,
                "window": 10,
            },
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert body["current"] == "trend_up"
    assert body["distribution"][0]["regime"] == "trend_up"
    assert body["segments"][0]["bars"] > 1


async def test_route_maps_bad_parameters_to_422() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository(candles=[]))
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/regime",
            params={"symbol": "BTCUSDT", "window": 4},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
