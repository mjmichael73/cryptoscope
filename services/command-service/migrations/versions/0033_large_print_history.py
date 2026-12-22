"""large-print history for large-print alert comparators

Revision ID: 0033_large_print_history
Revises: 0032_trading_costs
Create Date: 2026-12-22 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0033_large_print_history"
down_revision: str | None = "0032_trading_costs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The alert service's rolling large-print history, mirroring the in-memory
    # window. The primary key is the print's identity, so a redelivered event
    # upserts to the same row instead of double-counting.
    op.create_table(
        "large_print_history",
        sa.Column("tenant_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("ts_ms", sa.BigInteger(), nullable=False),
        sa.Column("buy", sa.Boolean(), nullable=False),
        sa.Column("price", sa.Float(), nullable=False),
        sa.Column("size", sa.Float(), nullable=False),
        sa.PrimaryKeyConstraint(
            "tenant_id",
            "symbol",
            "ts_ms",
            "buy",
            "price",
            "size",
            name="pk_large_print_history",
        ),
    )


def downgrade() -> None:
    op.drop_table("large_print_history")
