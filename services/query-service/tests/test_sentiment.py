"""Market sentiment (Fear/Greed index): pure scoring, service bounds, route."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.domain import sentiment
from app.domain.errors import ValidationError
from app.domain.models import Candle
from app.domain.service import QueryService
from app.main import create_app
from tests.conftest import TENANT_ID, FakeReadRepository

HOUR = 3_600_000
START = 1_700_000_000_000
BARS = 48


def _series(
    symbol: str,
    *,
    growth: float,
    buy_ratio: float,
    bars: int = BARS,
    start_price: float = 100.0,
) -> list[Candle]:
    """Geometric close path so every bar has the same per-bar return."""
    candles: list[Candle] = []
    price = start_price
    for i in range(bars):
        close = price * (growth**i) if i else start_price
        volume = 1_000.0
        candles.append(
            Candle(
                open_time_ms=START + i * HOUR,
                open=close,
                high=close * 1.001,
                low=close * 0.999,
                close=close,
                volume=volume,
                buy_volume=volume * buy_ratio,
            )
        )
    return candles


def _greed_series() -> dict[str, list[Candle]]:
    return {
        "BTCUSDT": _series("BTCUSDT", growth=1.01, buy_ratio=0.70),
        "ETHUSDT": _series("ETHUSDT", growth=1.012, buy_ratio=0.68),
        "SOLUSDT": _series("SOLUSDT", growth=1.015, buy_ratio=0.66),
    }


def _fear_series() -> dict[str, list[Candle]]:
    return {
        "BTCUSDT": _series("BTCUSDT", growth=0.99, buy_ratio=0.30),
        "ETHUSDT": _series("ETHUSDT", growth=0.988, buy_ratio=0.32),
    }


def _report(series: dict[str, list[Candle]], **kwargs: object) -> sentiment.SentimentReport:
    params = {
        "interval": "1h",
        "lookback_days": 7,
        "from_ms": START,
        "to_ms": START + BARS * HOUR,
        "history_bars": 24,
    }
    params.update(kwargs)
    return sentiment.build_report(series, **params)  # type: ignore[arg-type]


def test_label_bands_match_standard_thresholds() -> None:
    assert sentiment.label_for(0) == "Extreme fear"
    assert sentiment.label_for(24.9) == "Extreme fear"
    assert sentiment.label_for(25) == "Fear"
    assert sentiment.label_for(44.9) == "Fear"
    assert sentiment.label_for(45) == "Neutral"
    assert sentiment.label_for(55) == "Neutral"
    assert sentiment.label_for(56) == "Greed"
    assert sentiment.label_for(75) == "Greed"
    assert sentiment.label_for(76) == "Extreme greed"
    assert sentiment.label_for(None) == "Insufficient data"


def test_strong_uptrend_with_buying_pressure_scores_extreme_greed() -> None:
    report = _report(_greed_series())
    assert report.available is True
    assert report.symbols_evaluated == 3
    assert report.score == 100.0
    assert report.label == "Extreme greed"
    keys = {component.key for component in report.components}
    assert keys == {"momentum", "trend", "breadth", "volatility", "buy_pressure"}
    # Every component contributes a 0..100 score.
    for component in report.components:
        assert component.score is not None
        assert 0 <= component.score <= 100
    # Strongest symbol first.
    assert report.rows[0].symbol == "SOLUSDT"
    assert report.rows[0].return_pct and report.rows[0].return_pct > 0


def test_steady_downtrend_with_selling_pressure_scores_fear() -> None:
    report = _report(_fear_series())
    assert report.available is True
    # Momentum, trend, breadth and buy pressure are all at the fear end; the
    # zero-variance path keeps the volatility component greedy, so the blend
    # lands in Extreme fear rather than exactly zero.
    assert report.score is not None
    assert report.score < 25
    assert report.label == "Extreme fear"
    assert report.rows[0].return_pct is not None and report.rows[0].return_pct < 0


def test_empty_series_is_unavailable() -> None:
    report = _report({})
    assert report.available is False
    assert report.score is None
    assert report.label == "Insufficient data"
    assert report.components == ()
    assert report.history == ()
    assert report.rows == ()
    assert report.symbols_evaluated == 0


def test_history_is_bounded_and_last_point_matches_current_score() -> None:
    report = _report(_greed_series(), history_bars=5)
    assert len(report.history) == 5
    assert all(0 <= point.score <= 100 for point in report.history)
    assert report.history[-1].score == report.score
    assert report.history[-1].label == report.label

    disabled = _report(_greed_series(), history_bars=0)
    assert disabled.history == ()

    full = _report(_greed_series(), history_bars=24)
    assert len(full.history) == 24


def test_invalid_bounds_raise_validation_error() -> None:
    series = _greed_series()
    with pytest.raises(ValidationError):
        _report(series, lookback_days=0)
    with pytest.raises(ValidationError):
        _report(series, lookback_days=31)
    with pytest.raises(ValidationError):
        _report(series, history_bars=-1)
    with pytest.raises(ValidationError):
        _report(series, history_bars=121)
    with pytest.raises(ValidationError):
        _report(series, interval="2m")


def test_more_than_max_symbols_is_rejected() -> None:
    series = {
        f"S{i:02d}": _series("X", growth=1.0, buy_ratio=0.5, bars=3)
        for i in range(sentiment.MAX_SYMBOLS + 1)
    }
    with pytest.raises(ValidationError):
        _report(series)


@pytest.mark.asyncio
async def test_service_scopes_tenant_and_applies_symbol_filter() -> None:
    series = _greed_series()
    repo = FakeReadRepository(screener_series=series, symbols=list(series))
    service = QueryService(repo)

    report = await service.market_sentiment(
        TENANT_ID,
        interval="1h",
        lookback_days=7,
        symbols=["BTCUSDT", "ETHUSDT"],
        history_bars=4,
        to_ms=START + BARS * HOUR,
    )
    assert report.symbols_evaluated == 2
    assert len(report.history) == 4
    assert repo.screener_calls
    assert all(call[0] == TENANT_ID for call in repo.screener_calls)

    # The default (all tracked symbols) path resolves names through the repo.
    all_report = await service.market_sentiment(
        TENANT_ID, interval="1h", to_ms=START + BARS * HOUR
    )
    assert all_report.symbols_evaluated == 3

    with pytest.raises(ValidationError):
        await service.market_sentiment(
            TENANT_ID, symbols=[f"S{i}" for i in range(51)], to_ms=START
        )
    with pytest.raises(ValidationError):
        await service.market_sentiment(TENANT_ID, history_bars=999, to_ms=START)


def _headers() -> dict[str, str]:
    return {"x-tenant-id": TENANT_ID, "x-tenant-slug": "demo"}


def _app() -> object:
    app = create_app()
    app.state.query_service = QueryService(
        FakeReadRepository(screener_series=_greed_series())
    )
    return app


@pytest.mark.asyncio
async def test_sentiment_route_returns_report() -> None:
    async with AsyncClient(transport=ASGITransport(app=_app()), base_url="http://test") as client:
        resp = await client.get(
            "/v1/sentiment",
            headers=_headers(),
            params={
                "symbols": "BTCUSDT,ETHUSDT,SOLUSDT",
                "interval": "1h",
                "lookback_days": 7,
                "history_bars": 5,
                "to_ms": START + BARS * HOUR,
            },
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["available"] is True
    assert body["score"] == 100.0
    assert body["label"] == "Extreme greed"
    assert len(body["components"]) == 5
    assert len(body["history"]) == 5
    assert body["symbols_evaluated"] == 3
    assert {row["symbol"] for row in body["rows"]} == {"BTCUSDT", "ETHUSDT", "SOLUSDT"}


@pytest.mark.asyncio
async def test_sentiment_route_validates_bounds() -> None:
    async with AsyncClient(transport=ASGITransport(app=_app()), base_url="http://test") as client:
        too_much_history = await client.get(
            "/v1/sentiment", headers=_headers(), params={"history_bars": 999}
        )
        bad_window = await client.get(
            "/v1/sentiment", headers=_headers(), params={"lookback_days": 0}
        )
    assert too_much_history.status_code == 422
    assert bad_window.status_code == 422
