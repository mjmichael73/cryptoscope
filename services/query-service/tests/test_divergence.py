"""Tests for the RSI divergence radar."""

from __future__ import annotations

import pytest
from cryptoscope_shared.indicators import rsi_series
from httpx import ASGITransport, AsyncClient

from app.domain import divergence
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository


def _series(closes: list[float], step_ms: int = 3_600_000) -> list[Candle]:
    return [
        Candle(
            open_time_ms=index * step_ms,
            open=close,
            high=close,
            low=close,
            close=close,
            volume=1.0,
        )
        for index, close in enumerate(closes)
    ]


# Each series is shaped so the named disagreement exists at a confirmed
# pivot: the price move and the momentum move point opposite ways.
BEARISH_REGULAR = [
    100.0, 104.0, 107.0, 104.0, 106.0, 107.0, 106.0, 107.0, 108.0,
    107.0, 108.0, 106.0, 104.0, 103.0,
]
BULLISH_REGULAR = [
    100.0, 96.0, 93.0, 96.0, 94.0, 93.0, 94.0, 93.0, 92.0,
    93.0, 92.0, 94.0, 96.0, 97.0,
]
# A higher trough while momentum makes a lower low: an uptrend resuming.
BULLISH_HIDDEN = [
    100, 101, 100, 99, 100, 101, 102, 104, 107, 110,
    113, 116, 119, 122, 125, 118, 112, 106, 105, 108,
]
# A lower high while momentum makes a higher high: a downtrend resuming.
BEARISH_HIDDEN = [
    100, 102, 101, 103, 102, 104, 103, 105, 98, 92,
    86, 80, 87, 94, 101, 104, 102,
]
# Every fixture is checked with period 3 and one-bar pivots so the swing is
# unambiguous in a short series.
SWING = {"period": 3, "left": 1, "right": 1}


def test_price_and_rsi_both_rising_have_no_divergence() -> None:
    hits = divergence.detect(_series([100.0 + index for index in range(60)]))

    assert hits == ()


def test_a_downtrend_with_falling_rsi_has_no_divergence() -> None:
    hits = divergence.detect(_series([200.0 - index for index in range(60)]))

    assert hits == ()


def test_bearish_regular_divergence_at_a_higher_price_high() -> None:
    hits = divergence.detect(_series(BEARISH_REGULAR), **SWING)

    hit = next(hit for hit in hits if hit.kind == "bearish_regular")
    assert hit.price_delta > 0
    assert hit.rsi_delta < 0


def test_bullish_regular_divergence_at_a_lower_price_low() -> None:
    hits = divergence.detect(_series(BULLISH_REGULAR), **SWING)

    hit = next(hit for hit in hits if hit.kind == "bullish_regular")
    assert hit.price_delta < 0
    assert hit.rsi_delta > 0


def test_hidden_bullish_needs_a_higher_low_with_a_lower_rsi_low() -> None:
    hits = divergence.detect(_series(BULLISH_HIDDEN), **SWING)

    hit = next(hit for hit in hits if hit.kind == "bullish_hidden")
    assert hit.price_delta > 0
    assert hit.rsi_delta < 0


def test_hidden_bearish_needs_a_lower_high_with_a_higher_rsi_high() -> None:
    hits = divergence.detect(_series(BEARISH_HIDDEN), **SWING)

    hit = next(hit for hit in hits if hit.kind == "bearish_hidden")
    assert hit.price_delta < 0
    assert hit.rsi_delta > 0


def test_an_outside_bar_is_both_a_high_and_a_low_pivot() -> None:
    # The middle bar beats both neighbours on the high AND the low, which is
    # what an engulfing bar looks like. Recording only the high would silently
    # drop every low-side divergence at that bar.
    def bar(index: int, high: float, low: float) -> Candle:
        return Candle(
            open_time_ms=index * 3_600_000,
            open=(high + low) / 2,
            high=high,
            low=low,
            close=(high + low) / 2,
            volume=1.0,
        )

    candles = [
        bar(0, 105, 95),
        bar(1, 104, 96),
        bar(2, 110, 90),
        bar(3, 104, 96),
        bar(4, 105, 95),
    ]
    rsi = rsi_series([candle.close for candle in candles], 2)

    pivots = divergence._pivots(candles, rsi, 1, 1)

    assert [(pivot.kind, pivot.index) for pivot in pivots] == [
        ("high", 2),
        ("low", 2),
    ]


def test_hits_are_ordered_by_time() -> None:
    hits = divergence.detect(_series(BEARISH_REGULAR + BULLISH_REGULAR), **SWING)

    times = [hit.time_ms for hit in hits]
    assert times == sorted(times)


def test_a_short_series_has_no_hits() -> None:
    assert divergence.detect(_series([100.0, 101.0, 102.0])) == ()


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"period": 1}, "period"),
        ({"left": 0}, "left"),
        ({"right": 0}, "right"),
    ],
)
def test_parameters_are_validated(kwargs: dict[str, object], match: str) -> None:
    params: dict[str, object] = {"period": 14, "left": 3, "right": 2}
    params.update(kwargs)

    with pytest.raises(ValueError, match=match):
        divergence.detect(_series(BEARISH_REGULAR), **params)  # type: ignore[arg-type]


def test_strength_grows_with_the_rsi_gap_and_shortens_with_age() -> None:
    fresh = divergence.strength(rsi_delta=12.0, age_bars=1)
    stale = divergence.strength(rsi_delta=12.0, age_bars=20)
    weak = divergence.strength(rsi_delta=2.0, age_bars=1)

    assert 0.0 <= stale < fresh
    assert 0.0 <= weak < fresh
    assert fresh <= 100.0


# --- radar -------------------------------------------------------------------


def test_radar_keeps_the_newest_hit_per_symbol_and_ranks_by_strength() -> None:
    series = {
        # Two hits: only the newest survives.
        "BTCUSDT": _series(BEARISH_REGULAR + BULLISH_REGULAR),
        "ETHUSDT": _series(BULLISH_HIDDEN),
        "SOLUSDT": _series([100.0 + index for index in range(40)]),
    }

    rows = divergence.radar(series, **SWING)

    assert sorted(row.symbol for row in rows) == ["BTCUSDT", "ETHUSDT"]
    btc = next(row for row in rows if row.symbol == "BTCUSDT")
    # The newest hit wins: the bullish_regular pivot comes after the bearish one.
    assert btc.kind == "bullish_regular"
    assert btc.bars_ago == len(BEARISH_REGULAR + BULLISH_REGULAR) - 1 - btc.index
    strengths = [row.strength for row in rows]
    assert strengths == sorted(strengths, reverse=True)


def test_radar_drops_a_hit_older_than_the_max_age() -> None:
    series = {"BTCUSDT": _series(BEARISH_REGULAR + [103.0] * 40)}

    fresh = divergence.radar(series, max_age_bars=100, **SWING)
    stale = divergence.radar(series, max_age_bars=1, **SWING)

    assert len(fresh) == 1
    assert stale == ()


def test_radar_breaks_strength_ties_by_symbol() -> None:
    series = {
        "ETHUSDT": _series(BULLISH_HIDDEN),
        "BTCUSDT": _series(BULLISH_HIDDEN),
    }

    rows = divergence.radar(series, **SWING)

    assert [row.symbol for row in rows] == ["BTCUSDT", "ETHUSDT"]


def test_radar_respects_the_limit_and_ignores_empty_series() -> None:
    series = {
        "BTCUSDT": _series(BEARISH_REGULAR + BULLISH_REGULAR),
        "ETHUSDT": _series(BULLISH_HIDDEN),
        "EMPTY": [],
    }

    rows = divergence.radar(series, limit=1, **SWING)

    assert len(rows) == 1


# --- service -----------------------------------------------------------------


async def test_service_scans_all_symbols_from_one_read_and_scopes_tenant() -> None:
    repo = FakeReadRepository(
        screener_series={"BTCUSDT": _series(BEARISH_REGULAR + BULLISH_REGULAR)}
    )
    service = QueryService(repo)

    report = await service.divergence_radar(
        TENANT_ID, "1h", days=7, to_ms=200_000_000, period=3, left=1, right=1
    )

    assert len(repo.screener_calls) == 1
    assert repo.screener_calls[0][0] == TENANT_ID
    assert repo.screener_calls[0][1] == "1h"
    assert report.scanned == 1
    assert report.bullish == 1
    assert report.bearish == 0
    assert report.rows[0].symbol == "BTCUSDT"


async def test_service_counts_both_directions() -> None:
    repo = FakeReadRepository(
        screener_series={
            "BTCUSDT": _series(BEARISH_REGULAR + BULLISH_REGULAR),
            "ETHUSDT": _series(BULLISH_HIDDEN),
        }
    )
    service = QueryService(repo)

    report = await service.divergence_radar(
        TENANT_ID, "1h", days=7, to_ms=200_000_000, period=3, left=1, right=1
    )

    assert report.scanned == 2
    assert report.bullish + report.bearish == 2


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"interval": "7m"}, "interval"),
        ({"days": 0}, "days"),
        ({"period": 1}, "period"),
        ({"left": 0}, "left"),
        ({"right": 0}, "right"),
        ({"max_age_bars": 0}, "max_age_bars"),
        ({"limit": 0}, "limit"),
        ({"to_ms": -1}, "to_ms"),
    ],
)
async def test_service_rejects_bad_parameters(
    kwargs: dict[str, object], match: str
) -> None:
    service = QueryService(FakeReadRepository())
    params: dict[str, object] = {"tenant_id": TENANT_ID, "interval": "1h", "days": 7}
    params.update(kwargs)

    with pytest.raises(ValidationError, match=match):
        await service.divergence_radar(**params)  # type: ignore[arg-type]


# --- route -------------------------------------------------------------------


async def test_route_returns_the_radar() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(
            screener_series={"BTCUSDT": _series(BEARISH_REGULAR + BULLISH_REGULAR)}
        )
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/divergences",
            params={
                "interval": "1h",
                "days": 7,
                "to_ms": 200_000_000,
                "period": 3,
                "left": 1,
                "right": 1,
            },
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["scanned"] == 1
    assert body["bullish"] == 1
    assert body["rows"][0]["symbol"] == "BTCUSDT"
    assert body["rows"][0]["kind"] == "bullish_regular"


async def test_route_maps_bad_parameters_to_422() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(FakeReadRepository())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/divergences",
            params={"interval": "7m"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 422
