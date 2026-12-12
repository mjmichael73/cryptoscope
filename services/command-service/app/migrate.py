"""Run Alembic migrations under a PostgreSQL advisory lock.

Every replica used to run ``alembic upgrade head`` at boot — the Kubernetes
initContainer, the Swarm shell prefix with ``replicas: 2``, the local Compose
command. Concurrent boots could apply the same migration twice or interleave
DDL, because nothing serialized them.

This entrypoint takes a session-level advisory lock on a dedicated connection
before upgrading and releases it afterwards (closing the connection releases
it too, so a crashed migrator cannot wedge the rest). Replicas that lose the
race simply wait for the winner's upgrade to finish and then find nothing to
do. ``make migrate`` and all deployment entrypoints call this module instead
of invoking ``alembic`` directly.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

LOCK_NAME = "cryptoscope_command_migrations"
_LOCK_SQL = text(f"SELECT pg_advisory_lock(hashtext('{LOCK_NAME}'))")
_UNLOCK_SQL = text(f"SELECT pg_advisory_unlock(hashtext('{LOCK_NAME}'))")


def run_migrations(*, connect: Callable[[], Any], upgrade: Callable[[], None]) -> None:
    """Run ``upgrade`` while holding the migration lock on one connection.

    ``connect`` and ``upgrade`` are seams so the lock ordering is testable
    without a database. The unlock is best-effort: if it fails, closing the
    connection releases the session lock anyway, and masking the upgrade's
    own error would hide the real failure.
    """
    connection = connect()
    try:
        connection.execute(_LOCK_SQL)
        try:
            upgrade()
        finally:
            # Best effort: closing the connection releases the session lock
            # anyway, and masking the upgrade's error would hide the real one.
            with contextlib.suppress(Exception):
                connection.execute(_UNLOCK_SQL)
    finally:
        connection.close()


def _alembic_upgrade() -> None:
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config("alembic.ini"), "head")


def _sync_dsn() -> str:
    from app.settings import Settings

    dsn = Settings().sqlalchemy_dsn
    return dsn.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)


def main() -> None:
    engine = create_engine(_sync_dsn(), poolclass=NullPool)
    try:
        run_migrations(connect=engine.connect, upgrade=_alembic_upgrade)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
