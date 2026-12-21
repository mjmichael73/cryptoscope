"""imbalance history for book-imbalance alert comparators

Revision ID: 0028_imbalance_history
Revises: 0027_liquidation_history
Create Date: 2026-12-21 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0028_imbalance_history"
down_revision: str | None = "0027_liquidation_history"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The alert service's imbalance window, mirroring the depth feed it reads.
    # One row per snapshot, keyed by symbol and time so a redelivered event
    # converges instead of shifting the newest value twice.
    op.create_table(
        "imbalance_history",
        sa.Column("tenant_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("ts_ms", sa.BigInteger(), nullable=False),
        sa.Column("imbalance", sa.Float(), nullable=False),
        sa.PrimaryKeyConstraint(
            "tenant_id",
            "symbol",
            "ts_ms",
            name="pk_imbalance_history",
        ),
    )


def downgrade() -> None:
    op.drop_table("imbalance_history")
