"""Return seasonality by UTC weekday and hour.

Every close-to-close return is attributed to the bar that closed it, then
bucketed by the bar's UTC weekday (Monday is 0) and hour. The 7x24 cells answer
"how does this symbol behave at this time", while the one-dimensional hour and
weekday summaries pool the cells so a sparse grid still reads. Means are None
for an empty bucket rather than zero, because no observation is not a flat
return.
"""

from __future__ import annotations

import itertools
import statistics
from dataclasses import dataclass
from datetime import UTC, datetime

from app.domain.models import Candle

WEEKDAYS = 7
HOURS = 24


@dataclass(frozen=True)
class Bucket:
    """One pooled summary: an hour, or a weekday."""

    key: int
    samples: int
    mean_return_pct: float | None
    median_return_pct: float | None
    hit_rate_pct: float | None


@dataclass(frozen=True)
class Cell:
    """One weekday-hour intersection."""

    weekday: int
    hour: int
    samples: int
    mean_return_pct: float | None
    median_return_pct: float | None
    hit_rate_pct: float | None


@dataclass(frozen=True)
class SeasonalityReport:
    """The full grid plus pooled summaries and the extremes."""

    bars: int
    returns: int
    hours: tuple[Bucket, ...]
    weekdays: tuple[Bucket, ...]
    cells: tuple[Cell, ...]
    best_cell: Cell | None
    worst_cell: Cell | None


class _Accumulator:
    """Counts and collects returns for one bucket."""

    def __init__(self) -> None:
        self.values: list[float] = []

    def add(self, value: float) -> None:
        self.values.append(value)

    def summary(self) -> tuple[int, float | None, float | None, float | None]:
        if not self.values:
            return 0, None, None, None
        return (
            len(self.values),
            statistics.fmean(self.values) * 100.0,
            statistics.median(self.values) * 100.0,
            sum(1 for value in self.values if value > 0) / len(self.values) * 100.0,
        )


def _bucket(key: int, accumulator: _Accumulator) -> Bucket:
    samples, mean, median, hit_rate = accumulator.summary()
    return Bucket(key, samples, mean, median, hit_rate)


def _cell(weekday: int, hour: int, accumulator: _Accumulator) -> Cell:
    samples, mean, median, hit_rate = accumulator.summary()
    return Cell(weekday, hour, samples, mean, median, hit_rate)


def build(candles: list[Candle]) -> SeasonalityReport:
    """Bucket every close-to-close return by the closing bar's UTC time."""
    hour_acc = {hour: _Accumulator() for hour in range(HOURS)}
    weekday_acc = {day: _Accumulator() for day in range(WEEKDAYS)}
    cell_acc = {
        (day, hour): _Accumulator()
        for day in range(WEEKDAYS)
        for hour in range(HOURS)
    }

    returns = 0
    for previous, candle in itertools.pairwise(candles):
        if previous.close <= 0:
            continue
        value = (candle.close - previous.close) / previous.close
        moment = datetime.fromtimestamp(candle.open_time_ms / 1000, tz=UTC)
        hour_acc[moment.hour].add(value)
        weekday_acc[moment.weekday()].add(value)
        cell_acc[(moment.weekday(), moment.hour)].add(value)
        returns += 1

    cells = tuple(
        _cell(weekday, hour, cell_acc[(weekday, hour)])
        for weekday in range(WEEKDAYS)
        for hour in range(HOURS)
    )

    populated = [cell for cell in cells if cell.samples > 0]
    best = (
        min(
            populated,
            key=lambda cell: (
                -(cell.mean_return_pct or 0.0),
                cell.weekday,
                cell.hour,
            ),
        )
        if populated
        else None
    )
    worst = (
        min(
            populated,
            key=lambda cell: (
                cell.mean_return_pct or 0.0,
                cell.weekday,
                cell.hour,
            ),
        )
        if populated
        else None
    )

    return SeasonalityReport(
        bars=len(candles),
        returns=returns,
        hours=tuple(_bucket(hour, hour_acc[hour]) for hour in range(HOURS)),
        weekdays=tuple(_bucket(day, weekday_acc[day]) for day in range(WEEKDAYS)),
        cells=cells,
        best_cell=best,
        worst_cell=worst,
    )
