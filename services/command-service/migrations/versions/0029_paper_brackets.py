"""paper-trading protective brackets

Revision ID: 0029_paper_brackets
Revises: 0028_imbalance_history
Create Date: 2026-12-22 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029_paper_brackets"
down_revision: str | None = "0028_imbalance_history"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Optional protective exits applied to every entry of a paper portfolio,
    # as percentages of the entry price. NULL disables that bracket.
    for column in ("stop_loss_pct", "take_profit_pct", "trailing_stop_pct"):
        op.add_column(
            "paper_portfolios", sa.Column(column, sa.Float(), nullable=True)
        )
    # Highest price seen since entry, so a trailing stop's level survives a
    # restart. NULL on positions opened before this migration.
    op.add_column(
        "paper_positions", sa.Column("peak_price", sa.Float(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("paper_positions", "peak_price")
    for column in ("stop_loss_pct", "take_profit_pct", "trailing_stop_pct"):
        op.drop_column("paper_portfolios", column)
