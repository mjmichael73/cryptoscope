"""Tests for the journal insights aggregation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient

from app.domain import journal
from app.domain.models import ChartNote
from app.domain.service import CommandService
from tests.conftest import TENANT_ID

OTHER_TENANT = "22222222-2222-2222-2222-222222222222"
HEADERS = {"X-Tenant-Id": TENANT_ID, "X-Tenant-Slug": "test"}


@dataclass
class Note:
    """Minimal stand-in for a stored chart note."""

    symbol: str
    tag: str
    note: str
    open_time_ms: int
    created_at: datetime


MONDAY = datetime(2026, 1, 5, tzinfo=UTC)  # Monday


def _note(
    symbol: str = "BTCUSDT",
    tag: str = "",
    note: str = "setup",
    at: datetime = MONDAY,
    anchor_ms: int = 60_000,
) -> Note:
    return Note(
        symbol=symbol,
        tag=tag,
        note=note,
        open_time_ms=anchor_ms,
        created_at=at,
    )


def test_an_empty_journal_is_all_zeros() -> None:
    insights = journal.build([])

    assert insights.total == 0
    assert insights.tagged == 0
    assert insights.untagged == 0
    assert insights.tags == ()
    assert insights.symbols == ()
    assert len(insights.hours) == 24
    assert all(count == 0 for count in insights.hours)
    assert len(insights.weekdays) == 7
    assert insights.avg_note_length == 0.0
    assert insights.first_anchor_ms is None
    assert insights.last_anchor_ms is None


def test_tags_are_counted_ranked_and_blank_counts_as_untagged() -> None:
    insights = journal.build(
        [
            _note(tag="setup"),
            _note(tag="setup"),
            _note(tag="mistake"),
            _note(tag=""),
            _note(tag="   "),
        ]
    )

    assert insights.total == 5
    assert insights.tagged == 3
    assert insights.untagged == 2
    assert [(count.key, count.count) for count in insights.tags] == [
        ("setup", 2),
        ("mistake", 1),
    ]


def test_symbols_are_counted_and_ties_sort_by_name() -> None:
    insights = journal.build(
        [
            _note(symbol="ETHUSDT"),
            _note(symbol="BTCUSDT"),
            _note(symbol="BTCUSDT"),
            _note(symbol="ADAUSDT"),
        ]
    )

    assert [(count.key, count.count) for count in insights.symbols] == [
        ("BTCUSDT", 2),
        ("ADAUSDT", 1),
        ("ETHUSDT", 1),
    ]


def test_hour_and_weekday_buckets_use_utc() -> None:
    insights = journal.build(
        [
            _note(at=MONDAY + timedelta(hours=9)),
            _note(at=MONDAY + timedelta(hours=9, minutes=30)),
            _note(at=MONDAY + timedelta(days=2, hours=14)),  # Wednesday
        ]
    )

    assert insights.hours[9] == 2
    assert insights.hours[14] == 1
    assert insights.weekdays[0] == 2
    assert insights.weekdays[2] == 1


def test_a_naive_timestamp_is_read_as_utc() -> None:
    insights = journal.build([_note(at=datetime(2026, 1, 5, 9, 0))])

    assert insights.hours[9] == 1
    assert insights.weekdays[0] == 1


def test_note_length_statistics() -> None:
    insights = journal.build(
        [_note(note="ab"), _note(note="abcd"), _note(note="abcdef")]
    )

    assert insights.avg_note_length == pytest.approx(4.0)
    assert insights.shortest_note_length == 2
    assert insights.longest_note_length == 6


def test_the_span_is_the_first_and_last_candle_anchor() -> None:
    # A note can be written long after the candle it annotates, so the span
    # follows the anchors, not created_at.
    insights = journal.build(
        [
            _note(at=MONDAY + timedelta(days=3), anchor_ms=120_000),
            _note(at=MONDAY, anchor_ms=480_000),
        ]
    )

    assert insights.first_anchor_ms == 120_000
    assert insights.last_anchor_ms == 480_000


# --- service -----------------------------------------------------------------


def _stored(note_id: str, tenant_id: str, **overrides: object) -> ChartNote:
    values: dict[str, object] = {
        "id": note_id,
        "tenant_id": tenant_id,
        "symbol": "BTCUSDT",
        "interval": "1m",
        "open_time_ms": 60_000,
        "price": 50_000.0,
        "note": "Breakout retest",
        "tag": "setup",
        "created_at": MONDAY,
    }
    values.update(overrides)
    return ChartNote(**values)  # type: ignore[arg-type]


class TestJournalService:
    async def test_aggregates_only_the_callers_notes(self, repo, publisher) -> None:
        repo.chart_notes["a"] = _stored("a", TENANT_ID, tag="setup")
        repo.chart_notes["b"] = _stored(
            "b", TENANT_ID, tag="", created_at=MONDAY + timedelta(hours=9)
        )
        repo.chart_notes["c"] = _stored("c", OTHER_TENANT, tag="mistake")

        insights = await CommandService(repo, publisher).journal_insights(TENANT_ID)

        assert insights.total == 2
        assert insights.tagged == 1
        assert insights.untagged == 1
        assert [(count.key, count.count) for count in insights.tags] == [("setup", 1)]
        assert insights.hours[9] == 1

    async def test_empty_journal_returns_zeroed_insights(
        self, repo, publisher
    ) -> None:
        insights = await CommandService(repo, publisher).journal_insights(TENANT_ID)

        assert insights.total == 0
        assert insights.tags == ()


# --- route -------------------------------------------------------------------


class TestJournalRoutes:
    async def test_route_aggregates_the_callers_journal(
        self, client: AsyncClient
    ) -> None:
        payload = {
            "symbol": "btcusdt",
            "interval": "1m",
            "open_time_ms": 60_000,
            "price": 50_000,
            "note": "Watching the retest",
            "tag": "Setup",
        }
        for key in ("note-1", "note-2"):
            created = await client.post(
                "/v1/chart-notes",
                headers={**HEADERS, "Idempotency-Key": key},
                json=payload,
            )
            assert created.status_code == 201
        await client.post(
            "/v1/chart-notes",
            headers={
                **HEADERS,
                "X-Tenant-Id": OTHER_TENANT,
                "Idempotency-Key": "note-other",
            },
            json=payload,
        )

        response = await client.get("/v1/journal-insights", headers=HEADERS)

        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 2
        assert body["tagged"] == 2
        assert body["tags"] == [{"key": "setup", "count": 2}]
        assert body["symbols"] == [{"key": "BTCUSDT", "count": 2}]
        assert len(body["hours"]) == 24
        assert len(body["weekdays"]) == 7
