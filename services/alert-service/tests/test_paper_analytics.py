"""Paper-portfolio analytics: the pure metric computation."""

from __future__ import annotations

import statistics

import pytest

from app.domain.paper_analytics import ClosedTrade, compute_analytics


def trade(
    pnl: float, entry_notional: float = 1000.0, exit_time_ms: int = 0
) -> ClosedTrade:
    return ClosedTrade(
        pnl=pnl, entry_notional=entry_notional, exit_time_ms=exit_time_ms
    )


def compute(trades: list[ClosedTrade], *, equity: float = 10_000.0):
    return compute_analytics(
        initial_equity=10_000.0,
        equity=equity,
        realized_pnl=sum(t.pnl for t in trades),
        unrealized_pnl=0.0,
        trades=trades,
    )


class TestComputeAnalytics:
    def test_empty_history_returns_the_initial_state(self) -> None:
        result = compute([])

        assert result.closed_trades == 0
        assert result.win_rate_pct is None
        assert result.profit_factor is None
        assert result.sharpe is None
        assert result.max_drawdown_pct == 0.0
        assert [(p.time_ms, p.equity) for p in result.equity_curve] == [
            (0, 10_000.0)
        ]

    def test_win_rate_profit_factor_and_expectancy(self) -> None:
        result = compute(
            [
                trade(300, exit_time_ms=1),
                trade(-100, exit_time_ms=2),
                trade(200, exit_time_ms=3),
                trade(-50, exit_time_ms=4),
            ],
            equity=10_350.0,
        )

        assert result.closed_trades == 4
        assert result.wins == 2
        assert result.losses == 2
        assert result.win_rate_pct == 50.0
        assert result.avg_win == 250.0
        assert result.avg_loss == -75.0
        assert result.profit_factor == pytest.approx(500 / 150)
        assert result.expectancy == pytest.approx(87.5)

    def test_average_r_is_pnl_over_entry_notional(self) -> None:
        result = compute(
            [trade(100, entry_notional=1000), trade(-50, entry_notional=1000)]
        )

        assert result.average_r == pytest.approx(0.025)

    def test_max_drawdown_follows_the_realized_curve(self) -> None:
        # 10,000 → 10,200 → 10,100 → 10,400, then marked down to 10,350.
        result = compute(
            [
                trade(200, exit_time_ms=1),
                trade(-100, exit_time_ms=2),
                trade(300, exit_time_ms=3),
            ],
            equity=10_350.0,
        )

        # The deepest trough is 10,200 → 10,100, before the final mark.
        assert result.max_drawdown_pct == pytest.approx(100 / 10_200 * 100)

    def test_sharpe_is_mean_over_stdev_of_returns(self) -> None:
        result = compute(
            [
                trade(100, entry_notional=1000),
                trade(-50, entry_notional=1000),
                trade(200, entry_notional=1000),
            ]
        )

        returns = [0.1, -0.05, 0.2]
        assert result.sharpe == pytest.approx(
            statistics.mean(returns) / statistics.stdev(returns)
        )

    def test_zero_variance_returns_have_no_sharpe(self) -> None:
        result = compute(
            [trade(100, entry_notional=1000), trade(200, entry_notional=2000)]
        )

        assert result.sharpe is None

    def test_total_return_uses_the_marked_equity(self) -> None:
        result = compute([], equity=9_500.0)

        assert result.total_return_pct == pytest.approx(-5.0)


class TestCosts:
    def test_costs_are_reported_beside_the_metrics(self) -> None:
        result = compute_analytics(
            initial_equity=10_000.0,
            equity=10_050.0,
            realized_pnl=50.0,
            unrealized_pnl=0.0,
            trades=[trade(50.0)],
            fees_paid=1.25,
            slippage_paid=3.5,
        )

        assert result.fees_paid == 1.25
        assert result.slippage_paid == 3.5
        # Cost fields are informational: they do not rewrite the trade metrics.
        assert result.realized_pnl == 50.0
        assert result.win_rate_pct == 100.0

    def test_costs_default_to_zero(self) -> None:
        result = compute([trade(10.0)])

        assert result.fees_paid == 0.0
        assert result.slippage_paid == 0.0
