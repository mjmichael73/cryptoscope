"""liquidation history for liquidation alert comparators

Revision ID: 0027_liquidation_history
Revises: 0026_rule_paper_actions
Create Date: 2026-12-21 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0027_liquidation_history"
down_revision: str | None = "0026_rule_paper_actions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The alert service's rolling forced-order history, mirroring the
    # in-memory window. The primary key is the forced order's identity, so a
    # redelivered event upserts to the same row instead of double-counting.
    op.create_table(
        "liquidation_history",
        sa.Column("tenant_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("ts_ms", sa.BigInteger(), nullable=False),
        sa.Column("side", sa.String(length=8), nullable=False),
        sa.Column("price", sa.Float(), nullable=False),
        sa.Column("size", sa.Float(), nullable=False),
        sa.PrimaryKeyConstraint(
            "tenant_id",
            "symbol",
            "ts_ms",
            "side",
            "price",
            "size",
            name="pk_liquidation_history",
        ),
    )


def downgrade() -> None:
    op.drop_table("liquidation_history")
