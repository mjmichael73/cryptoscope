"""derivatives samples for the funding overlay

Revision ID: 0021_derivatives
Revises: 0020_portfolios
Create Date: 2026-12-19 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021_derivatives"
down_revision: str | None = "0020_portfolios"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "derivative_samples",
        sa.Column("symbol", sa.String(length=32), primary_key=True),
        sa.Column("ts_millis", sa.BigInteger(), primary_key=True),
        sa.Column("funding_rate", sa.Float(), nullable=False),
        sa.Column("mark_price", sa.Float(), nullable=True),
        sa.Column("open_interest", sa.Float(), nullable=True),
        sa.Column("long_short_ratio", sa.Float(), nullable=True),
        sa.Column("source", sa.String(length=16), nullable=False, server_default="binance"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    # Reads are always "newest N for one symbol", which the primary key's
    # leading symbol column already serves, newest-first by ts_millis.


def downgrade() -> None:
    op.drop_table("derivative_samples")
