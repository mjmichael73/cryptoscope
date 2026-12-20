"""Liquidation heatmap: the pure price × time bucketing."""

from __future__ import annotations

from app.domain.liquidation_heatmap import aggregate
from app.domain.models import Liquidation


def row(
    ts_ms: int, price: float, size: float, side: str = "long"
) -> Liquidation:
    return Liquidation(
        symbol="BTCUSDT",
        ts_ms=ts_ms,
        source="binance",
        side=side,
        price=price,
        size=size,
    )


class TestAggregate:
    def test_empty_rows_make_an_empty_grid(self) -> None:
        grid = aggregate([])

        assert grid.cells == []
        assert grid.max_notional == 0.0
        assert grid.from_ms == grid.to_ms == 0

    def test_rows_bucket_by_price_and_time_and_split_by_side(self) -> None:
        grid = aggregate(
            [
                row(1000, 100.0, 1.0, side="long"),
                row(1000, 100.0, 2.0, side="short"),
                row(3000, 200.0, 1.0, side="long"),
            ],
            price_buckets=2,
            time_buckets=2,
        )

        assert (grid.from_ms, grid.to_ms) == (1000, 3000)
        assert (grid.price_min, grid.price_max) == (100.0, 200.0)
        assert [(c.time_bucket, c.price_bucket) for c in grid.cells] == [
            (0, 0),
            (1, 1),
        ]
        first, second = grid.cells
        assert first.long_notional == 100.0
        assert first.short_notional == 200.0
        assert first.notional == 300.0
        assert first.count == 2
        assert second.long_notional == 200.0
        assert grid.max_notional == 300.0

    def test_one_price_and_time_collapses_to_a_single_cell(self) -> None:
        grid = aggregate(
            [row(1000, 100.0, 1.0), row(1000, 100.0, 2.0)],
            price_buckets=10,
            time_buckets=10,
        )

        assert len(grid.cells) == 1
        cell = grid.cells[0]
        assert (cell.price_bucket, cell.time_bucket) == (0, 0)
        assert cell.count == 2

    def test_edge_values_land_in_the_last_bucket(self) -> None:
        grid = aggregate(
            [row(1000, 100.0, 1.0), row(2000, 200.0, 1.0)],
            price_buckets=4,
            time_buckets=4,
        )

        assert {cell.price_bucket for cell in grid.cells} == {0, 3}
        assert {cell.time_bucket for cell in grid.cells} == {0, 3}
