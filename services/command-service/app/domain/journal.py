"""Journal insights: what a tenant's chart notes say about its process.

The notes themselves are already tenant-owned records; this module only
aggregates them, so it stays pure and testable without a database. It reads
duck-typed note objects (anything with ``symbol``, ``tag``, ``note``, and
``created_at``), which lets the service pass SQLAlchemy rows straight in.

Two rules keep the numbers honest: a blank or whitespace tag is untagged
rather than a tag named "", and timestamps are bucketed in UTC so a histogram
does not shift with the server's local zone.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol


class NoteLike(Protocol):
    """The note attributes the aggregation reads."""

    symbol: str
    tag: str
    note: str
    created_at: datetime


@dataclass(frozen=True)
class Count:
    """One ranked frequency: a tag or a symbol and how often it appears."""

    key: str
    count: int


@dataclass(frozen=True)
class JournalInsights:
    """Aggregate view of a tenant's trade journal."""

    total: int
    tagged: int
    untagged: int
    tags: tuple[Count, ...]
    symbols: tuple[Count, ...]
    # UTC histograms, always full length so a client can draw them directly.
    hours: tuple[int, ...]
    weekdays: tuple[int, ...]
    avg_note_length: float
    shortest_note_length: int
    longest_note_length: int
    first_ms: int | None
    last_ms: int | None


def _epoch_ms(moment: datetime) -> int:
    """Milliseconds since the epoch, treating a naive time as UTC."""
    aware = moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
    return int(aware.timestamp() * 1000)


def _ranked(counter: Counter[str]) -> tuple[Count, ...]:
    return tuple(
        Count(key, count)
        for key, count in sorted(counter.items(), key=lambda item: (-item[1], item[0]))
    )


def build(notes: Iterable[NoteLike]) -> JournalInsights:
    """Aggregate notes into totals, rankings, UTC histograms, and lengths."""
    rows = list(notes)
    if not rows:
        return JournalInsights(
            total=0,
            tagged=0,
            untagged=0,
            tags=(),
            symbols=(),
            hours=(0,) * 24,
            weekdays=(0,) * 7,
            avg_note_length=0.0,
            shortest_note_length=0,
            longest_note_length=0,
            first_ms=None,
            last_ms=None,
        )

    tag_counter: Counter[str] = Counter()
    symbol_counter: Counter[str] = Counter()
    hours = [0] * 24
    weekdays = [0] * 7
    lengths: list[int] = []
    stamps: list[int] = []
    for row in rows:
        tag = (row.tag or "").strip().lower()
        if tag:
            tag_counter[tag] += 1
        symbol_counter[row.symbol] += 1
        moment = row.created_at
        aware = moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
        utc = aware.astimezone(UTC)
        hours[utc.hour] += 1
        weekdays[utc.weekday()] += 1
        lengths.append(len(row.note or ""))
        stamps.append(_epoch_ms(moment))

    tagged = sum(tag_counter.values())
    return JournalInsights(
        total=len(rows),
        tagged=tagged,
        untagged=len(rows) - tagged,
        tags=_ranked(tag_counter),
        symbols=_ranked(symbol_counter),
        hours=tuple(hours),
        weekdays=tuple(weekdays),
        avg_note_length=round(sum(lengths) / len(lengths), 2),
        shortest_note_length=min(lengths),
        longest_note_length=max(lengths),
        first_ms=min(stamps),
        last_ms=max(stamps),
    )
