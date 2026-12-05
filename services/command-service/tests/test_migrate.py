"""Tests for the advisory-locked migration entrypoint."""

from __future__ import annotations

import pytest

from app.migrate import run_migrations


class FakeConnection:
    def __init__(self, *, fail_on_lock: bool = False, fail_on_unlock: bool = False) -> None:
        self.statements: list[str] = []
        self.closed = False
        self._fail_on_lock = fail_on_lock
        self._fail_on_unlock = fail_on_unlock

    def execute(self, statement) -> None:
        sql = str(statement)
        self.statements.append(sql)
        if "pg_advisory_unlock" in sql and self._fail_on_unlock:
            raise RuntimeError("unlock failed")
        if "pg_advisory_lock" in sql and self._fail_on_lock:
            raise RuntimeError("lock failed")

    def close(self) -> None:
        self.closed = True


def test_upgrade_runs_between_lock_and_unlock() -> None:
    connection = FakeConnection()
    events: list[str] = []
    original_execute = connection.execute

    def recording_execute(statement) -> None:
        events.append("statement")
        original_execute(statement)

    connection.execute = recording_execute  # type: ignore[method-assign]

    run_migrations(
        connect=lambda: connection,
        upgrade=lambda: events.append("upgrade"),
    )

    assert events == ["statement", "upgrade", "statement"]
    assert "pg_advisory_lock" in connection.statements[0]
    assert "pg_advisory_unlock" in connection.statements[1]
    assert connection.closed is True


def test_unlock_runs_and_connection_closes_when_upgrade_fails() -> None:
    connection = FakeConnection()

    def failing_upgrade() -> None:
        raise RuntimeError("migration exploded")

    with pytest.raises(RuntimeError, match="migration exploded"):
        run_migrations(connect=lambda: connection, upgrade=failing_upgrade)

    assert "pg_advisory_unlock" in connection.statements[-1]
    assert connection.closed is True


def test_upgrade_is_skipped_when_the_lock_cannot_be_taken() -> None:
    connection = FakeConnection(fail_on_lock=True)
    upgraded = False

    def upgrade() -> None:
        nonlocal upgraded
        upgraded = True

    with pytest.raises(RuntimeError, match="lock failed"):
        run_migrations(connect=lambda: connection, upgrade=upgrade)

    assert upgraded is False
    assert connection.closed is True


def test_unlock_failure_does_not_mask_a_successful_upgrade() -> None:
    connection = FakeConnection(fail_on_unlock=True)

    # Must not raise: closing the connection releases the session lock.
    run_migrations(connect=lambda: connection, upgrade=lambda: None)

    assert connection.closed is True
