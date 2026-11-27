"""add a second symbol for cross-venue spread rules

Revision ID: 0009_alert_rule_spread
Revises: 0008_backtest_runs
Create Date: 2026-11-28 12:00:00.000000

Spread comparators compare two tenant-owned series, so a rule and the trigger it
produces carry the quote leg's symbol. Single-series rules keep ``symbol_b``
NULL, which the alert engine reads as "evaluate one series".
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_alert_rule_spread"
down_revision: str | None = "0008_backtest_runs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "alert_rules", sa.Column("symbol_b", sa.String(length=32), nullable=True)
    )
    op.add_column(
        "alert_triggers", sa.Column("symbol_b", sa.String(length=32), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("alert_triggers", "symbol_b")
    op.drop_column("alert_rules", "symbol_b")
