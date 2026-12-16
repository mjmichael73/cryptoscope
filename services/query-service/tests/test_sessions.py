"""Tests for the session breakdown."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import sessions
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository

MONDAY = datetime(2026, 1, 5, tzinfo=UTC)


def _ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def _candle(
    moment: datetime,
    close: float,
    volume: float = 1.0,
    high: float | None = None,
    low: float | None = None,
) -> Candle:
    return Candle(
        open_time_ms=_ms(moment),
        open=close,
        high=high if high is not None else close,
        low=low if low is not None else close,
        close=close,
        volume=volume,
    )


def _at(hour: int, close: float = 100.0, **kwargs: Any) -> Candle:
    return _candle(MONDAY.replace(hour=hour), close, **kwargs)


def _session(report: sessions.SessionReport, key: str) -> sessions.SessionStats:
    return next(row for row in report.sessions if row.key == key)


@pytest.mark.parametrize(
    ("hour", "key"),
    [
        (0, "asia"),
        (7, "asia"),
        (8, "london"),
        (12, "london"),
        (13, "new_york"),
        (20, "new_york"),
        (21, "sydney"),
        (23, "sydney"),
    ],
)
def test_boundary_hours_assign_to_the_opening_session(hour: int, key: str) -> None:
    assert sessions.session_for_hour(hour)[0] == key


def test_volume_share_splits_the_total() -> None:
    report = sessions.build(
        [
            _at(1, volume=1),
            _at(9, volume=2),
            _at(15, volume=3),
        ]
    )

    assert report.total_volume == 6
    assert _session(report, "asia").volume_share_pct == pytest.approx(100 / 6)
    assert _session(report, "london").volume_share_pct == pytest.approx(200 / 6)
    assert _session(report, "new_york").volume_share_pct == pytest.approx(50.0)
    assert _session(report, "sydney").volume_share_pct == 0


def test_returns_belong_to_the_bar_that_closed_them() -> None:
    report = sessions.build([_at(7, 100), _at(8, 110)])

    assert report.returns == 1
    assert _session(report, "asia").mean_return_pct is None
    assert _session(report, "london").mean_return_pct == pytest.approx(10.0)


def test_empty_sessions_report_none_means() -> None:
    report = sessions.build([_at(1, 100)])

    london = _session(report, "london")
    assert london.bars == 0
    assert london.volume == 0
    assert london.mean_return_pct is None
    assert london.volatility_pct is None
    assert london.hit_rate_pct is None
    assert london.high is None
    assert london.vwap is None


def test_single_bar_has_no_return_statistics() -> None:
    report = sessions.build([_at(1, 100, volume=2, high=101, low=99)])

    asia = _session(report, "asia")
    assert report.returns == 0
    assert asia.bars == 1
    assert asia.mean_return_pct is None
    assert asia.volatility_pct is None
    assert asia.vwap == pytest.approx(100.0)


def test_range_volatility_and_vwap() -> None:
    report = sessions.build(
        [
            _at(9, 9, volume=1, high=10, low=8),
            _at(10, 11, volume=3, high=12, low=10),
        ]
    )

    london = _session(report, "london")
    assert london.high == 12
    assert london.low == 8
    assert london.range_pct == pytest.approx(50.0)
    assert london.vwap == pytest.approx((9 * 1 + 11 * 3) / 4)
    assert london.mean_return_pct == pytest.approx((11 - 9) / 9 * 100)
    # One return is not a volatility estimate.
    assert london.volatility_pct is None
    assert london.hit_rate_pct == pytest.approx(100.0)


def test_volatility_needs_two_returns() -> None:
    report = sessions.build([_at(1, 100), _at(2, 110), _at(3, 99)])

    asia = _session(report, "asia")
    assert asia.volatility_pct is not None
    assert asia.volatility_pct > 0


def test_best_and_worst_point_at_the_extremes() -> None:
    report = sessions.build([_at(1, 100), _at(9, 110), _at(10, 100), _at(15, 90)])

    assert report.best is not None
    assert report.best.key == "london"
    assert report.worst is not None
    assert report.worst.key == "new_york"


def test_empty_series() -> None:
    report = sessions.build([])

    assert report.bars == 0
    assert report.total_volume == 0
    assert len(report.sessions) == 4
    assert all(row.bars == 0 for row in report.sessions)
    assert report.best is None


async def test_service_reads_the_normalized_symbol() -> None:
    repo = FakeReadRepository(candles=[_at(1), _at(9)])

    report = await QueryService(repo).session_breakdown(
        TENANT_ID, " btcusdt ", "1h", 0, 10**13
    )

    assert repo.calls[0][1] == "BTCUSDT"
    assert report.returns == 1


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"from_ms": 10, "to_ms": 5}, "from_ms must not be after to_ms"),
    ],
)
async def test_service_rejects_invalid_requests(
    kwargs: dict[str, Any], message: str
) -> None:
    params: dict[str, Any] = {"interval": "1m", "from_ms": 0, "to_ms": 1_000}
    params.update(kwargs)

    with pytest.raises(Exception, match=message):
        await QueryService(FakeReadRepository()).session_breakdown(
            TENANT_ID,
            "BTCUSDT",
            params["interval"],
            params["from_ms"],
            params["to_ms"],
        )


async def test_route_returns_the_sessions() -> None:
    app = create_app(Settings())
    app.state.query_service = QueryService(
        FakeReadRepository(candles=[_at(1), _at(9), _at(10)])
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/v1/sessions",
            params={"symbol": "btcusdt", "interval": "1h"},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTCUSDT"
    assert [row["key"] for row in body["sessions"]] == [
        "asia",
        "london",
        "new_york",
        "sydney",
    ]
    assert body["best"]["key"] == "london"
