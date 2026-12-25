"""portfolio valuation snapshots history

Revision ID: 0034_portfolio_snapshots
Revises: 0033_large_print_history
Create Date: 2026-12-25 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0034_portfolio_snapshots"
down_revision: str | None = "0033_large_print_history"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "portfolio_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("portfolio_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("total_market_value", sa.Float(), nullable=False),
        sa.Column("total_cost_basis", sa.Float(), nullable=False),
        sa.Column("total_unrealized_pnl", sa.Float(), nullable=False),
        sa.Column("as_of_ms", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["portfolio_id"], ["portfolios.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_portfolio_snapshot_portfolio_time",
        "portfolio_snapshots",
        ["portfolio_id", "as_of_ms"],
    )


def downgrade() -> None:
    op.drop_index("ix_portfolio_snapshot_portfolio_time", table_name="portfolio_snapshots")
    op.drop_table("portfolio_snapshots")
