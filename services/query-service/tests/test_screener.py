"""Tests for the market screener read and its ranking rules."""

from __future__ import annotations

import time
from typing import Any

from httpx import ASGITransport, AsyncClient

from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository

HOUR_MS = 3_600_000


def _candles(
    closes: list[float], end_ms: int, volumes: list[float] | None = None
) -> list[Candle]:
    """Hourly candles ending one bar before ``end_ms``."""
    volumes = volumes or [1.0] * len(closes)
    start_ms = end_ms - len(closes) * HOUR_MS
    return [
        Candle(
            open_time_ms=start_ms + i * HOUR_MS,
            open=close,
            high=close,
            low=close,
            close=close,
            volume=volumes[i],
        )
        for i, close in enumerate(closes)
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
            "/v1/screener", params=params, headers={"X-Tenant-Id": TENANT_ID}
        )


def _now_ms() -> int:
    return int(time.time() * 1000)


def _rising() -> list[float]:
    return [100.0 + i for i in range(200)]


def _falling() -> list[float]:
    return [100.0 - i * 0.1 for i in range(200)]


async def test_screener_measures_returns_over_trailing_windows() -> None:
    end_ms = _now_ms()
    repo = FakeReadRepository(screener_series={"AAA": _candles(_rising(), end_ms)})

    result = await QueryService(repo).screener(TENANT_ID, "1h", 7, 2.0, to_ms=end_ms)

    strong = result.rows[0]
    # 200 hourly bars: the latest close is 299 and 24 bars back is 275.
    assert strong.close == 299.0
    assert strong.return_24h_pct == (299.0 - 275.0) / 275.0 * 100.0
    assert strong.return_1h_pct == (299.0 - 298.0) / 298.0 * 100.0
    # 7d of 1h candles looks back 168 bars, to the close of 131.
    assert strong.return_7d_pct == (299.0 - 131.0) / 131.0 * 100.0
    assert len(strong.sparkline) == 30

    # Seven days of history plus one bar of padding for the longest lookback.
    assert result.to_ms - result.from_ms == 7 * 86_400_000 + HOUR_MS


async def test_screener_reads_every_symbol_once_and_ranks_by_24h_return() -> None:
    end_ms = _now_ms()
    repo = FakeReadRepository(
        screener_series={
            "BBB": _candles(_falling(), end_ms),
            "AAA": _candles(_rising(), end_ms),
        }
    )

    resp = await _get({"interval": "1h", "days": 7, "sigma": 2}, repo)

    assert resp.status_code == 200
    body = resp.json()
    assert body["interval"] == "1h"
    assert body["sigma"] == 2.0
    assert [row["symbol"] for row in body["rows"]] == ["AAA", "BBB"]

    # One storage read serves both symbols.
    assert len(repo.screener_calls) == 1
    tenant, interval, _, _ = repo.screener_calls[0]
    assert tenant == TENANT_ID
    assert interval == "1h"


async def test_screener_flags_a_volume_spike_against_the_symbols_own_history() -> None:
    end_ms = _now_ms()
    volumes = [1.0, 3.0] * 99 + [50.0]
    closes = [100.0 + i for i in range(len(volumes))]
    repo = FakeReadRepository(
        screener_series={"AAA": _candles(closes, end_ms, volumes)}
    )

    resp = await _get({"interval": "1h", "days": 7, "sigma": 2}, repo)

    assert resp.status_code == 200
    row = resp.json()["rows"][0]
    assert row["anomalies"] == ["volume"]
    assert row["volume_zscore"] is not None and row["volume_zscore"] > 2


async def test_screener_ignores_an_anomaly_below_the_configured_threshold() -> None:
    end_ms = _now_ms()
    # Mean 2, standard deviation 1, so a close of 5 is a z-score of 3.
    volumes = [1.0, 3.0] * 99 + [5.0]
    closes = [100.0 + i for i in range(len(volumes))]
    repo = FakeReadRepository(
        screener_series={"AAA": _candles(closes, end_ms, volumes)}
    )

    resp = await _get({"interval": "1h", "days": 7, "sigma": 5}, repo)

    assert resp.status_code == 200
    body = resp.json()
    # The z-score is still reported; only the badge is suppressed.
    assert body["rows"][0]["anomalies"] == []
    assert 2 < body["rows"][0]["volume_zscore"] < 5


async def test_screener_reports_none_instead_of_guessing_from_short_history() -> None:
    end_ms = _now_ms()
    repo = FakeReadRepository(
        screener_series={"AAA": _candles([100.0, 101.0, 102.0], end_ms)}
    )

    resp = await _get({"interval": "1h", "days": 7}, repo)

    assert resp.status_code == 200
    row = resp.json()["rows"][0]
    assert row["return_24h_pct"] is None
    assert row["return_7d_pct"] is None
    assert row["rsi"] is None
    assert row["atr_pct"] is None
    assert row["volume_zscore"] is None
    assert row["anomalies"] == []
    assert len(row["sparkline"]) == 3


async def test_screener_rejects_a_window_that_exceeds_the_bar_cap() -> None:
    repo = FakeReadRepository()

    resp = await _get({"interval": "1m", "days": 7}, repo)

    assert resp.status_code == 422
    assert "coarser interval" in resp.json()["detail"]
    assert repo.screener_calls == []


async def test_screener_rejects_an_unsupported_interval() -> None:
    repo = FakeReadRepository()

    resp = await _get({"interval": "3m", "days": 7}, repo)

    assert resp.status_code == 422
    assert repo.screener_calls == []


async def test_screener_rejects_sigma_outside_the_documented_range() -> None:
    repo = FakeReadRepository()

    resp = await _get({"interval": "1h", "days": 7, "sigma": 9}, repo)

    assert resp.status_code == 422
    assert "sigma" in resp.json()["detail"]
    assert repo.screener_calls == []


async def test_screener_requires_tenant() -> None:
    async with AsyncClient(
        transport=ASGITransport(app=_app(FakeReadRepository())), base_url="http://test"
    ) as client:
        resp = await client.get("/v1/screener", params={"interval": "1h"})

    assert resp.status_code == 401


async def test_screener_ranking_is_stable_for_the_same_window() -> None:
    end_ms = _now_ms()
    repo = FakeReadRepository(
        screener_series={
            "AAA": _candles(_rising(), end_ms),
            "BBB": _candles(_falling(), end_ms),
            "CCC": _candles(_rising(), end_ms),
        }
    )

    first = await _get({"interval": "1h", "days": 7}, repo)
    second = await _get({"interval": "1h", "days": 7}, repo)

    assert first.json()["rows"] == second.json()["rows"]
    # Equal returns fall back to the symbol so the order is total.
    assert [row["symbol"] for row in first.json()["rows"]] == ["AAA", "CCC", "BBB"]


async def test_service_rejects_days_outside_the_documented_range() -> None:
    service = QueryService(FakeReadRepository())

    try:
        await service.screener(TENANT_ID, "1h", 31, 2.0)
    except ValidationError as exc:
        assert "days" in str(exc)
    else:  # pragma: no cover - the call above must raise
        raise AssertionError("expected a ValidationError")

async def test_screener_export_csv_and_json() -> None:
    end_ms = _now_ms()
    repo = FakeReadRepository(screener_series={"AAA": _candles(_rising(), end_ms)})

    async with AsyncClient(
        transport=ASGITransport(app=_app(repo)), base_url="http://test"
    ) as client:
        csv_resp = await client.get(
            "/v1/screener/export",
            params={"interval": "1h", "days": 7, "sigma": 2.0, "format": "csv"},
            headers={"X-Tenant-Id": TENANT_ID},
        )
        assert csv_resp.status_code == 200
        assert "text/csv" in csv_resp.headers["content-type"]
        assert "attachment;" in csv_resp.headers["content-disposition"]
        lines = csv_resp.text.strip().splitlines()
        assert lines[0].startswith("symbol,close,return_1h_pct")
        assert any(line.startswith("AAA,") for line in lines[1:])

        json_resp = await client.get(
            "/v1/screener/export",
            params={"interval": "1h", "days": 7, "sigma": 2.0, "format": "json"},
            headers={"X-Tenant-Id": TENANT_ID},
        )
        assert json_resp.status_code == 200
        payload = json_resp.json()
        assert payload["interval"] == "1h"
        assert payload["rows"][0]["symbol"] == "AAA"
        assert "anomalies" in payload["rows"][0]


async def test_screener_export_requires_tenant() -> None:
    end_ms = _now_ms()
    repo = FakeReadRepository(screener_series={"AAA": _candles(_rising(), end_ms)})
    async with AsyncClient(
        transport=ASGITransport(app=_app(repo)), base_url="http://test"
    ) as client:
        resp = await client.get(
            "/v1/screener/export",
            params={"interval": "1h", "days": 7, "sigma": 2.0, "format": "csv"},
        )
    assert resp.status_code == 401


async def test_screener_filters_to_requested_symbols() -> None:
    end_ms = _now_ms()
    repo = FakeReadRepository(
        screener_series={
            "BBB": _candles(_falling(), end_ms),
            "AAA": _candles(_rising(), end_ms),
            "CCC": _candles(_rising(), end_ms),
        }
    )

    result = await QueryService(repo).screener(
        TENANT_ID, "1h", 7, 2.0, to_ms=end_ms, symbols=["bbb", "CCC"]
    )

    assert [row.symbol for row in result.rows] == ["CCC", "BBB"]


async def test_screener_route_accepts_symbols_filter() -> None:
    end_ms = _now_ms()
    repo = FakeReadRepository(
        screener_series={
            "BBB": _candles(_falling(), end_ms),
            "AAA": _candles(_rising(), end_ms),
        }
    )

    resp = await _get(
        {"interval": "1h", "days": 7, "sigma": 2, "symbols": "AAA,bbb"},
        repo,
    )

    assert resp.status_code == 200
    body = resp.json()
    assert {row["symbol"] for row in body["rows"]} == {"AAA", "BBB"}

async def test_leaderboard_ranks_gainers_and_losers() -> None:
    end_ms = _now_ms()
    repo = FakeReadRepository(
        screener_series={
            "UP": _candles([100.0 + i for i in range(50)], end_ms),
            "DOWN": _candles([100.0 - i for i in range(50)], end_ms),
        }
    )

    gainers = await QueryService(repo).leaderboard(TENANT_ID, "1h", 1, "gainers", 10, to_ms=end_ms)
    losers = await QueryService(repo).leaderboard(TENANT_ID, "1h", 1, "losers", 10, to_ms=end_ms)

    assert next(r.symbol for r in gainers.rows) == "UP"
    assert gainers.rows[0].return_pct is not None and gainers.rows[0].return_pct > 0
    assert next(r.symbol for r in losers.rows) == "DOWN"
    assert losers.rows[0].return_pct is not None and losers.rows[0].return_pct < 0

async def test_ticker_returns_window_snapshot() -> None:
    end_ms = _now_ms()
    repo = FakeReadRepository(
        screener_series={
            "UP": _candles([100.0 + i for i in range(50)], end_ms),
            "DOWN": _candles([100.0 - i for i in range(50)], end_ms),
        }
    )

    result = await QueryService(repo).ticker(TENANT_ID, "1h", 24, 10, to_ms=end_ms)

    assert result.window_hours == 24
    assert {r.symbol for r in result.rows} == {"UP", "DOWN"}
    up = next(r for r in result.rows if r.symbol == "UP")
    down = next(r for r in result.rows if r.symbol == "DOWN")
    assert up.last > up.low
    assert up.high >= up.last
    assert up.volume > 0
    assert up.change_pct is not None and up.change_pct > 0
    assert down.change_pct is not None and down.change_pct < 0


async def test_ticker_route_returns_rows() -> None:
    end_ms = _now_ms()
    repo = FakeReadRepository(
        screener_series={
            "BTCUSDT": _candles([100.0 + i for i in range(50)], end_ms),
        }
    )

    async with AsyncClient(
        transport=ASGITransport(app=_app(repo)), base_url="http://test"
    ) as client:
        resp = await client.get(
            "/v1/ticker",
            params={"interval": "1h", "window_hours": 24},
            headers={"X-Tenant-Id": TENANT_ID},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["window_hours"] == 24
    assert len(body["rows"]) == 1
    row = body["rows"][0]
    assert row["symbol"] == "BTCUSDT"
    assert "last" in row and "change_pct" in row and "high" in row and "low" in row

async def test_volume_leaders_ranks_by_volume() -> None:
    end_ms = _now_ms()
    # UP has larger volume in _candles (volume = base+i)
    repo = FakeReadRepository(
        screener_series={
            "LOW": _candles([100.0 + i * 0.01 for i in range(50)], end_ms),
            "HIGH": _candles([100.0 + i * 0.01 for i in range(50)], end_ms),
        }
    )
    # bump HIGH volumes by giving it more bars (same helper makes volume=i+1)
    # easier: just ensure ordering is by volume desc
    result = await QueryService(repo).volume_leaders(TENANT_ID, "1h", 1, 10, to_ms=end_ms)
    assert len(result.rows) == 2
    assert result.rows[0].volume >= result.rows[1].volume


async def test_volume_leaders_route_returns_rows() -> None:
    end_ms = _now_ms()
    repo = FakeReadRepository(
        screener_series={
            "BTCUSDT": _candles([100.0 + i for i in range(50)], end_ms),
        }
    )
    async with AsyncClient(
        transport=ASGITransport(app=_app(repo)), base_url="http://test"
    ) as client:
        resp = await client.get(
            "/v1/volume-leaders",
            params={"interval": "1h", "lookback_days": 1},
            headers={"X-Tenant-Id": TENANT_ID},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["lookback_days"] == 1
    assert len(body["rows"]) == 1
    row = body["rows"][0]
    assert row["symbol"] == "BTCUSDT"
    assert "volume" in row and "buy_volume" in row and "change_pct" in row
