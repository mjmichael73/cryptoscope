"""snapshot the quote leg on cross-venue backtest runs

Revision ID: 0012_backtest_run_spread
Revises: 0011_notification_routing
Create Date: 2026-12-05 00:00:00.000000

A flat spread rule replays against both legs, so the run snapshots ``symbol_b``
beside the primary symbol like the rule itself does. Single-series runs keep
it NULL, which the worker reads as "replay one series".
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_backtest_run_spread"
down_revision: str | None = "0011_notification_routing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "backtest_runs", sa.Column("symbol_b", sa.String(length=32), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("backtest_runs", "symbol_b")
