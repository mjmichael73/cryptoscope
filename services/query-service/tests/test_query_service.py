"""Unit tests for the read-side use cases."""

from __future__ import annotations

import pytest

from app.domain.errors import ValidationError
from app.domain.models import SymbolSummary
from app.domain.service import QueryService
from tests.conftest import TENANT_ID, FakeReadRepository, make_candles


async def test_get_candles_uppercases_symbol_and_scopes_tenant():
    repo = FakeReadRepository(candles=make_candles([1, 2, 3]))
    service = QueryService(repo)

    candles = await service.get_candles(TENANT_ID, "btcusdt", "1m", 0, 10**12)

    assert len(candles) == 3
    assert repo.calls[0][0] == TENANT_ID
    assert repo.calls[0][1] == "BTCUSDT"


async def test_get_candles_rejects_unknown_interval():
    service = QueryService(FakeReadRepository())
    with pytest.raises(ValidationError):
        await service.get_candles(TENANT_ID, "BTCUSDT", "3m", 0, 1)


async def test_get_candles_rejects_reversed_range():
    service = QueryService(FakeReadRepository())
    with pytest.raises(ValidationError):
        await service.get_candles(TENANT_ID, "BTCUSDT", "1m", 10, 5)


async def test_get_indicator_folds_candles():
    repo = FakeReadRepository(candles=make_candles([1, 2, 3, 4, 5]))
    service = QueryService(repo)

    points = await service.get_indicator(TENANT_ID, "BTCUSDT", "1m", "sma", 3, 0, 10**12)
    assert [p.value for p in points] == [2.0, 3.0, 4.0]


async def test_get_indicators_fetches_candles_once_for_every_series():
    repo = FakeReadRepository(candles=make_candles([1, 2, 3, 4, 5]))
    service = QueryService(repo)

    series = await service.get_indicators(
        TENANT_ID, "btcusdt", "1m", ["sma", "ema", "rsi"], 3, 0, 10**12
    )

    assert set(series) == {"sma", "ema", "rsi"}
    assert [p.value for p in series["sma"]] == [2.0, 3.0, 4.0]
    # The range is read once, not once per type.
    assert len(repo.calls) == 1
    assert repo.calls[0][1] == "BTCUSDT"


async def test_get_indicators_rejects_an_unknown_type_before_reading():
    repo = FakeReadRepository(candles=make_candles([1, 2, 3]))
    service = QueryService(repo)

    with pytest.raises(ValidationError):
        await service.get_indicators(
            TENANT_ID, "BTCUSDT", "1m", ["sma", "momentum"], 3, 0, 10**12
        )

    assert repo.calls == []


async def test_get_indicators_rejects_an_empty_list():
    service = QueryService(FakeReadRepository())

    with pytest.raises(ValidationError):
        await service.get_indicators(TENANT_ID, "BTCUSDT", "1m", [], 3, 0, 10**12)


async def test_get_indicators_rejects_more_than_the_cap():
    service = QueryService(FakeReadRepository())

    with pytest.raises(ValidationError):
        await service.get_indicators(
            TENANT_ID, "BTCUSDT", "1m", ["sma"] * 21, 3, 0, 10**12
        )


async def test_list_symbols_passes_through():
    repo = FakeReadRepository(symbols=["BTCUSDT", "ETHUSDT"])
    service = QueryService(repo)

    assert await service.list_symbols(TENANT_ID) == ["BTCUSDT", "ETHUSDT"]


def _summary(symbol: str) -> SymbolSummary:
    return SymbolSummary(
        symbol=symbol,
        first_open_time_ms=1_000_000,
        last_open_time_ms=2_000_000,
        candle_count=10,
        intervals=["1m", "5m"],
    )


async def test_search_symbols_returns_summaries():
    repo = FakeReadRepository(summaries=[_summary("BTCUSDT")])
    service = QueryService(repo)

    result = await service.search_symbols(TENANT_ID, "BTC", 50)

    assert result == [_summary("BTCUSDT")]
    assert repo.search_calls[0] == (TENANT_ID, "BTC", 50)


async def test_search_symbols_uppercases_and_strips_query():
    repo = FakeReadRepository()
    service = QueryService(repo)

    await service.search_symbols(TENANT_ID, "  eth ", 10)

    assert repo.search_calls[0] == (TENANT_ID, "ETH", 10)


async def test_search_symbols_rejects_limit_below_one():
    service = QueryService(FakeReadRepository())
    with pytest.raises(ValidationError):
        await service.search_symbols(TENANT_ID, "", 0)


async def test_search_symbols_rejects_limit_above_200():
    service = QueryService(FakeReadRepository())
    with pytest.raises(ValidationError):
        await service.search_symbols(TENANT_ID, "", 201)


async def test_search_symbols_rejects_overlong_query():
    service = QueryService(FakeReadRepository())
    with pytest.raises(ValidationError):
        await service.search_symbols(TENANT_ID, "A" * 101, 50)


async def test_price_action_defaults_to_the_last_500_bars_and_scopes_every_read():
    import time

    now_ms = int(time.time() * 1000)
    repo = FakeReadRepository(
        candles=make_candles([100 + i for i in range(40)], start_ms=now_ms - 40 * 60_000)
    )
    service = QueryService(repo)

    before = int(time.time() * 1000)
    report = await service.price_action(TENANT_ID, "btcusdt", "1m")
    after = int(time.time() * 1000)

    assert report.bars == 40
    chart_call, *mtf_calls = repo.calls
    assert chart_call[0] == TENANT_ID
    assert chart_call[1] == "BTCUSDT"
    assert chart_call[2] == "1m"
    assert before <= chart_call[4] <= after
    assert chart_call[4] - chart_call[3] == 500 * 60_000
    assert [call[2] for call in mtf_calls] == ["5m", "1h", "1d"]
    assert all(call[4] == chart_call[4] for call in mtf_calls)
    assert all(call[0] == TENANT_ID and call[1] == "BTCUSDT" for call in mtf_calls)
    assert mtf_calls[0][4] - mtf_calls[0][3] == 200 * 300_000


async def test_price_action_uses_an_explicit_window_and_caps_it():
    repo = FakeReadRepository(candles=make_candles([100] * 5))
    service = QueryService(repo)

    await service.price_action(
        TENANT_ID, "BTCUSDT", "1m", 0, 10 * 60_000, intervals=["5m"]
    )
    assert repo.calls[0][3:5] == (0, 10 * 60_000)

    repo.calls.clear()
    with pytest.raises(ValidationError):
        await service.price_action(
            TENANT_ID, "BTCUSDT", "1m", 0, 5_001 * 60_000, intervals=["5m"]
        )
    assert repo.calls == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"interval": "7m"},
        {"from_ms": 10, "to_ms": 5},
        {"from_ms": -1},
        {"symbol": "  "},
        {"intervals": ["7m"]},
        {"bars": 10},
        {"lookback": 0},
        {"tolerance_pct": 9},
    ],
)
async def test_price_action_rejects_bad_parameters_before_reading(kwargs):
    repo = FakeReadRepository(candles=make_candles([100] * 5))
    service = QueryService(repo)
    args = {"symbol": "BTCUSDT", "interval": "1m", **kwargs}

    with pytest.raises(ValidationError):
        await service.price_action(TENANT_ID, **args)

    assert repo.calls == []
