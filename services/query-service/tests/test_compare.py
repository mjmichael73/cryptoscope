"""Tests for normalized symbol comparison."""

from __future__ import annotations

from app.domain.compare import normalize
from app.domain.models import Candle
from app.domain.service import QueryService
from tests.conftest import TENANT_ID


def _candle(ts: int, close: float) -> Candle:
    return Candle(open_time_ms=ts, open=close, high=close, low=close, close=close, volume=1.0)


def test_normalize_rebases_to_first_close() -> None:
    series = normalize("BTCUSDT", [_candle(1, 100.0), _candle(2, 110.0), _candle(3, 90.0)])
    assert series.symbol == "BTCUSDT"
    assert [p.time_ms for p in series.points] == [1, 2, 3]
    assert series.points[0].value == 0.0
    assert abs(series.points[1].value - 10.0) < 1e-9
    assert abs(series.points[2].value - (-10.0)) < 1e-9


def test_normalize_empty() -> None:
    assert normalize("X", []).points == []


class _Repo:
    def __init__(self, by_symbol):
        self.by_symbol = by_symbol

    async def candles(self, tenant_id, symbol, interval, from_ms, to_ms):
        return [c for c in self.by_symbol.get(symbol, []) if from_ms <= c.open_time_ms <= to_ms]


async def test_compare_service_returns_normalized_series() -> None:
    repo = _Repo({
        "BTCUSDT": [_candle(1, 100.0), _candle(2, 120.0)],
        "ETHUSDT": [_candle(1, 200.0), _candle(2, 210.0)],
    })
    svc = QueryService(repo)
    out = await svc.compare(TENANT_ID, ["BTCUSDT", "ETHUSDT"], "1h", 0, 10)
    assert [s.symbol for s in out] == ["BTCUSDT", "ETHUSDT"]
    assert out[0].points[-1].value == 20.0
    assert abs(out[1].points[-1].value - 5.0) < 1e-9
