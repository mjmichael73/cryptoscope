from __future__ import annotations

from app.domain.rebalance import HoldingInput, TargetInput, plan


def test_equal_weight_plan() -> None:
    result = plan(
        [
            HoldingInput("BTCUSDT", "long", 1.0, 100.0),
            HoldingInput("ETHUSDT", "long", 1.0, 100.0),
        ],
        None,
        "equal_weight",
    )
    assert result.total_value == 200.0
    by = {r.symbol: r for r in result.rows}
    assert by["BTCUSDT"].target_weight == 0.5
    assert by["BTCUSDT"].action == "hold"
    assert by["ETHUSDT"].delta_value == 0.0


def test_custom_targets_generate_trades() -> None:
    result = plan(
        [HoldingInput("BTCUSDT", "long", 2.0, 100.0), HoldingInput("ETHUSDT", "long", 0.0, 100.0)],
        [TargetInput("BTCUSDT", 0.5), TargetInput("ETHUSDT", 0.5)],
        "targets",
    )
    by = {r.symbol: r for r in result.rows}
    assert by["BTCUSDT"].action == "sell"
    assert by["ETHUSDT"].action == "buy"
    assert round(by["BTCUSDT"].delta_value, 2) == -100.0
