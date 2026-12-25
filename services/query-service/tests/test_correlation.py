"""Tests for cross-symbol correlation and relative strength."""

from __future__ import annotations

import time
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import correlation
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from app.settings import Settings
from tests.conftest import TENANT_ID, FakeReadRepository

HOUR_MS = 3_600_000


def _series(closes: list[float], start_ms: int = 0, step_ms: int = HOUR_MS) -> list[Candle]:
    return [
        Candle(
            open_time_ms=start_ms + i * step_ms,
            open=close,
            high=close,
            low=close,
            close=close,
            volume=1.0,
        )
        for i, close in enumerate(closes)
    ]


def _pair(matrix: correlation.CorrelationMatrix, a: str, b: str):
    for pair in matrix.pairs:
        if {pair.a, pair.b} == {a, b}:
            return pair
    raise AssertionError(f"pair {a}/{b} missing")


def test_identical_series_correlate_perfectly() -> None:
    prices = [100.0, 101.0, 99.0, 103.0, 102.0, 105.0]
    matrix = correlation.compute(
        {"AAA": _series(prices), "BBB": _series(prices)}, "AAA", min_bars=5
    )

    pair = _pair(matrix, "AAA", "BBB")
    assert pair.correlation == pytest.approx(1.0)
    assert pair.overlap == len(prices) - 1


def test_inverted_series_correlate_negatively() -> None:
    prices = [100.0, 101.0, 99.0, 103.0, 102.0, 105.0]
    inverted = [1.0 / price for price in prices]
    matrix = correlation.compute(
        {"AAA": _series(prices), "BBB": _series(inverted)}, "AAA", min_bars=5
    )

    assert _pair(matrix, "AAA", "BBB").correlation == pytest.approx(-1.0)


def test_flat_series_has_no_correlation() -> None:
    matrix = correlation.compute(
        {"AAA": _series([100.0] * 6), "BBB": _series([100.0 + i for i in range(6)])},
        "AAA",
        min_bars=5,
    )

    pair = _pair(matrix, "AAA", "BBB")
    assert pair.correlation is None
    # The overlap is still reported, so a client can explain the null.
    assert pair.overlap == 5


def test_thin_overlap_reports_null() -> None:
    matrix = correlation.compute(
        {
            "AAA": _series([100.0 + i for i in range(6)], start_ms=0),
            "BBB": _series([50.0 + i for i in range(6)], start_ms=3 * HOUR_MS),
        },
        "AAA",
        min_bars=5,
    )

    pair = _pair(matrix, "AAA", "BBB")
    assert pair.correlation is None
    # Shared bars 3,4,5 -> two returns.
    assert pair.overlap == 2


def test_pairwise_list_is_the_upper_triangle() -> None:
    matrix = correlation.compute(
        {
            "AAA": _series([100.0, 101.0, 102.0, 103.0, 104.0, 105.0]),
            "BBB": _series([10.0, 11.0, 10.0, 12.0, 11.0, 13.0]),
            "CCC": _series([5.0, 4.0, 6.0, 5.0, 7.0, 8.0]),
        },
        "AAA",
        min_bars=5,
    )

    assert matrix.symbols == ("AAA", "BBB", "CCC")
    assert len(matrix.pairs) == 6
    assert all(pair.a <= pair.b for pair in matrix.pairs)
    assert _pair(matrix, "AAA", "AAA").correlation == pytest.approx(1.0)


def test_relative_strength_is_the_excess_over_the_benchmark() -> None:
    matrix = correlation.compute(
        {
            "AAA": _series([100.0, 110.0]),
            "BBB": _series([100.0, 90.0]),
            "BTCUSDT": _series([100.0, 104.0]),
        },
        "BTCUSDT",
        min_bars=5,
    )

    rows = {row.symbol: row for row in matrix.relative_strength}
    assert rows["BTCUSDT"].return_pct == pytest.approx(4.0)
    assert rows["BTCUSDT"].excess_pct == pytest.approx(0.0)
    assert rows["AAA"].return_pct == pytest.approx(10.0)
    assert rows["AAA"].excess_pct == pytest.approx(6.0)
    assert rows["BBB"].return_pct == pytest.approx(-10.0)
    assert rows["BBB"].excess_pct == pytest.approx(-14.0)


def test_missing_benchmark_leaves_excess_null() -> None:
    matrix = correlation.compute(
        {"AAA": _series([100.0, 110.0]), "BBB": _series([100.0, 90.0])},
        "BTCUSDT",
        min_bars=5,
    )

    assert all(row.benchmark_return_pct is None for row in matrix.relative_strength)
    assert all(row.excess_pct is None for row in matrix.relative_strength)
    assert all(row.return_pct is not None for row in matrix.relative_strength)


def test_empty_series_has_no_symbols() -> None:
    matrix = correlation.compute({}, "BTCUSDT")

    assert matrix.symbols == ()
    assert matrix.pairs == ()
    assert matrix.relative_strength == ()
    assert matrix.clusters == ()


def test_correlated_symbols_form_one_cluster() -> None:
    prices = [100.0, 101.0, 99.0, 103.0, 102.0, 105.0]
    inverted = [1.0 / price for price in prices]
    matrix = correlation.compute(
        {"AAA": _series(prices), "BBB": _series(prices), "CCC": _series(inverted)},
        "AAA",
        min_bars=5,
    )

    # AAA and BBB move together; the inverted CCC is its own cluster.
    assert matrix.clusters == (("AAA", "BBB"), ("CCC",))


def test_a_null_pair_never_joins_a_cluster() -> None:
    matrix = correlation.compute(
        {
            "AAA": _series([100.0] * 6),
            "BBB": _series([100.0 + i for i in range(6)]),
        },
        "AAA",
        min_bars=5,
    )

    # AAA is flat, so its coefficient is null and it cannot join BBB.
    assert matrix.clusters == (("AAA",), ("BBB",))


def test_clusters_do_not_depend_on_input_order() -> None:
    series = {
        "AAA": _series([100.0, 101.0, 99.0, 103.0, 102.0, 105.0]),
        "BBB": _series([100.0, 101.0, 99.0, 103.0, 102.0, 105.0]),
        "CCC": _series([5.0, 4.0, 6.0, 5.0, 7.0, 8.0]),
    }
    first = correlation.compute(series, "AAA", min_bars=5)
    second = correlation.compute(dict(reversed(list(series.items()))), "AAA", min_bars=5)

    assert first.clusters == second.clusters


@pytest.mark.parametrize("min_bars", [4, 501])
def test_min_bars_is_bounded(min_bars: int) -> None:
    with pytest.raises(ValueError, match="min_bars must be between"):
        correlation.checked_min_bars(min_bars)


def _app(repo: FakeReadRepository) -> Any:
    app = create_app(Settings())
    app.state.query_service = QueryService(repo)
    return app


async def _get(params: dict[str, Any], repo: FakeReadRepository) -> Any:
    async with AsyncClient(
        transport=ASGITransport(app=_app(repo)), base_url="http://test"
    ) as client:
        return await client.get(
            "/v1/correlation", params=params, headers={"X-Tenant-Id": TENANT_ID}
        )


async def test_service_scopes_the_read_and_normalizes_the_benchmark() -> None:
    repo = FakeReadRepository(
        screener_series={
            "AAA": _series([100.0, 101.0, 102.0, 103.0, 104.0, 105.0]),
            "BTCUSDT": _series([100.0, 101.0, 100.0, 102.0, 101.0, 104.0]),
        }
    )

    result = await QueryService(repo).correlation(
        TENANT_ID, "1h", 7, " btcusdt ", 5, to_ms=10 * HOUR_MS
    )

    assert result.benchmark == "BTCUSDT"
    assert result.matrix.symbols == ("AAA", "BTCUSDT")
    assert repo.screener_calls[0][:2] == (TENANT_ID, "1h")
    # The window is padded by one bar for the return base.
    assert repo.screener_calls[0][3] - repo.screener_calls[0][2] == 7 * 24 * HOUR_MS + HOUR_MS


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"interval": "7m"}, "unsupported interval"),
        ({"days": 0}, "days must be between"),
        ({"days": 31}, "days must be between"),
        ({"min_bars": 4}, "min_bars must be between"),
        ({"benchmark": "  "}, "benchmark is required"),
    ],
)
async def test_service_rejects_invalid_requests(
    kwargs: dict[str, Any], message: str
) -> None:
    repo = FakeReadRepository(screener_series={})
    params: dict[str, Any] = {
        "interval": "1h",
        "days": 7,
        "benchmark": "BTCUSDT",
        "min_bars": 20,
    }
    params.update(kwargs)

    with pytest.raises(ValidationError, match=message):
        await QueryService(repo).correlation(
            TENANT_ID,
            params["interval"],
            params["days"],
            params["benchmark"],
            params["min_bars"],
            to_ms=int(time.time() * 1000),
        )


async def test_route_returns_pairs_and_relative_strength() -> None:
    now = int(time.time() * 1000)
    repo = FakeReadRepository(
        screener_series={
            "AAA": _series([100.0, 101.0, 102.0, 103.0, 104.0, 105.0], start_ms=now - 6 * HOUR_MS),
            "BBB": _series([10.0, 11.0, 10.0, 12.0, 11.0, 13.0], start_ms=now - 6 * HOUR_MS),
            "BTCUSDT": _series([100.0, 101.0, 100.0, 102.0, 101.0, 104.0], start_ms=now - 6 * HOUR_MS),
        }
    )

    response = await _get(
        {"interval": "1h", "days": 7, "min_bars": 5, "benchmark": "btcusdt"}, repo
    )

    assert response.status_code == 200
    body = response.json()
    assert body["benchmark"] == "BTCUSDT"
    assert body["symbols"] == ["AAA", "BBB", "BTCUSDT"]
    assert len(body["pairs"]) == 6
    # Every symbol appears in exactly one cluster.
    assert sorted(s for cluster in body["clusters"] for s in cluster) == body["symbols"]
    assert {row["symbol"] for row in body["relative_strength"]} == {
        "AAA",
        "BBB",
        "BTCUSDT",
    }
    aaa = next(row for row in body["relative_strength"] if row["symbol"] == "AAA")
    assert aaa["return_pct"] == pytest.approx(5.0)


@pytest.mark.parametrize(
    "params",
    [
        {"days": 0},
        {"days": 31},
        {"min_bars": 4},
        {"interval": "7m"},
        {"benchmark": ""},
    ],
)
async def test_route_maps_bad_parameters_to_422(params: dict[str, Any]) -> None:
    response = await _get(params, FakeReadRepository(screener_series={}))

    assert response.status_code == 422


async def test_route_exports_correlation_csv() -> None:
    now = int(time.time() * 1000)
    repo = FakeReadRepository(
        screener_series={
            "AAA": _series([100.0, 101.0, 102.0, 103.0, 104.0, 105.0], start_ms=now - 6 * HOUR_MS),
            "BTCUSDT": _series([100.0, 101.0, 100.0, 102.0, 101.0, 104.0], start_ms=now - 6 * HOUR_MS),
        }
    )
    async with AsyncClient(transport=ASGITransport(app=_app(repo)), base_url="http://test") as client:
        resp = await client.get(
            "/v1/correlation/export",
            params={"interval": "1h", "days": 7, "min_bars": 5, "benchmark": "BTCUSDT", "format": "csv"},
            headers={"X-Tenant-Id": TENANT_ID},
        )
    assert resp.status_code == 200
    assert "text/csv" in resp.headers["content-type"]
    assert "a,b,correlation,overlap" in resp.text
