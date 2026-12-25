"""Portfolio drift report: pure stateless computation."""

from __future__ import annotations

import pytest

from app.domain import portfolio_drift


def test_compute_equal_weight_drift() -> None:
    holdings = [
        portfolio_drift.HoldingInput("BTCUSDT", "long", 1.0, 100.0),
        portfolio_drift.HoldingInput("ETHUSDT", "long", 1.0, 300.0),
    ]
    result = portfolio_drift.compute(holdings, None, "equal_weight")
    assert result.total_value == pytest.approx(400.0)
    assert result.max_abs_drift_pct == pytest.approx(25.0)
    by = {r.symbol: r for r in result.rows}
    assert by["BTCUSDT"].current_weight == pytest.approx(0.25)
    assert by["BTCUSDT"].target_weight == pytest.approx(0.5)
    assert by["BTCUSDT"].drift_pct == pytest.approx(-25.0)
    assert by["ETHUSDT"].drift_pct == pytest.approx(25.0)


def test_compute_target_mode_normalizes_weights() -> None:
    holdings = [
        portfolio_drift.HoldingInput("BTCUSDT", "long", 2.0, 100.0),
        portfolio_drift.HoldingInput("ETHUSDT", "long", 1.0, 100.0),
    ]
    targets = [portfolio_drift.TargetInput("BTCUSDT", 1), portfolio_drift.TargetInput("ETHUSDT", 1)]
    result = portfolio_drift.compute(holdings, targets, "targets")
    by = {r.symbol: r for r in result.rows}
    # 50/50 targets, actual 2/3 vs 1/3
    assert by["BTCUSDT"].drift_pct == pytest.approx((2/3 - 0.5) * 100)
    assert by["ETHUSDT"].drift_pct == pytest.approx((1/3 - 0.5) * 100)


def test_compute_rejects_bad_mode() -> None:
    with pytest.raises(ValueError):
        portfolio_drift.compute([], None, "nope")
