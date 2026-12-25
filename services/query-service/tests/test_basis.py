from __future__ import annotations

from app.domain import basis
from app.domain.models import Candle


def _c(ts: int, close: float) -> Candle:
    return Candle(open_time_ms=ts, open=close, high=close, low=close, close=close, volume=1.0)


def test_basis_aligns_and_computes_bps_and_ratio() -> None:
    a = [_c(0, 110.0), _c(60_000, 105.0), _c(120_000, 100.0)]
    b = [_c(0, 100.0), _c(60_000, 100.0), _c(120_000, 100.0)]
    result = basis.compute("BTCUSDT", a, "ETHUSDT", b)
    assert [p.time_ms for p in result.points] == [0, 60_000, 120_000]
    assert result.points[0].bps == 1000.0
    assert result.points[1].bps == 500.0
    assert result.points[2].ratio == 1.0
    assert result.summary.current_bps == 0.0
    assert result.summary.min_bps == 0.0
    assert result.summary.max_bps == 1000.0


def test_basis_skips_unaligned_or_zero() -> None:
    a = [_c(0, 110.0), _c(60_000, 100.0)]
    b = [_c(60_000, 0.0), _c(120_000, 100.0)]
    result = basis.compute("A", a, "B", b)
    assert result.points == []
    assert result.summary.current_bps is None
