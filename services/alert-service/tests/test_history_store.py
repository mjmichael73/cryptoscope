"""Tests for close-batch handling in the price-history store."""

from __future__ import annotations

from app.infra.history_store import _dedupe_closes


def test_dedupe_closes_keeps_the_last_value_and_sorts() -> None:
    assert _dedupe_closes([(2_000, 101.0), (1_000, 100.0), (1_000, 100.5)]) == [
        (1_000, 100.5),
        (2_000, 101.0),
    ]


def test_dedupe_closes_handles_empty_input() -> None:
    assert _dedupe_closes([]) == []
