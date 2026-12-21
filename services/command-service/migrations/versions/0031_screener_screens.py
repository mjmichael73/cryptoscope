"""saved screener screens

Revision ID: 0031_screener_screens
Revises: 0030_strategy_optimizations
Create Date: 2026-12-22 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0031_screener_screens"
down_revision: str | None = "0030_strategy_optimizations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Named screener filter sets. The filters stay a JSON document so the
    # screener's query surface can grow without another migration.
    op.create_table(
        "screener_screens",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("filters", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_screener_screens_tenant",
        "screener_screens",
        ["tenant_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_screener_screens_tenant", table_name="screener_screens")
    op.drop_table("screener_screens")
