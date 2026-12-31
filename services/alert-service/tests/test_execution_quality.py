from __future__ import annotations

import pytest

from app.domain.execution_quality import FillQualityInput, build_execution_quality


def fill(**overrides):
    base = {
        "side": "buy",
        "price": 101.0,
        "raw_price": 100.0,
        "size": 1.0,
        "notional": 101.0,
        "fee": 1.0,
        "fill_time_ms": 1000,
        "reason": "strategy",
    }
    base.update(overrides)
    return FillQualityInput(**base)


def test_empty_report_has_no_data_grade() -> None:
    report = build_execution_quality([])
    assert report.fills == 0
    assert report.grade == "no_data"
    assert report.cost_drag_bps == 0.0


def test_buy_slippage_and_fee_bps() -> None:
    report = build_execution_quality([fill()])
    assert report.fills == 1
    assert report.buy_fills == 1
    assert report.avg_slippage_bps == pytest.approx(100.0)
    assert report.avg_fee_bps == pytest.approx(99.0099, rel=1e-3)
    assert report.total_cost_drag > 0
    assert report.grade == "poor"


def test_sell_slippage_is_adverse_when_fill_below_market() -> None:
    report = build_execution_quality([fill(side="sell", price=99.0, raw_price=100.0, notional=99.0, fee=0.0)])
    assert report.avg_slippage_bps == pytest.approx(100.0)
    assert report.total_fees == 0.0


def test_zero_market_price_does_not_break() -> None:
    report = build_execution_quality([fill(raw_price=0.0, fee=0.0)])
    assert report.avg_slippage_bps == 0.0
    assert report.total_cost_drag == 0.0
    assert report.grade == "good"
