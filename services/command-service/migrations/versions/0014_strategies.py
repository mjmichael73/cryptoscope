"""tenant-owned strategy definitions for the strategy lab

Revision ID: 0014_strategies
Revises: 0013_chart_analyses
Create Date: 2026-12-14 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014_strategies"
down_revision: str | None = "0013_chart_analyses"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "strategies",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("interval", sa.String(length=8), nullable=False, server_default="1m"),
        sa.Column("entry_expression", postgresql.JSONB(), nullable=False),
        sa.Column("exit_expression", postgresql.JSONB(), nullable=False),
        sa.Column("position_size", sa.Float(), nullable=False, server_default="1"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("tenant_id", "name", name="uq_strategy_tenant_name"),
    )
    op.create_index("ix_strategy_tenant", "strategies", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_strategy_tenant", table_name="strategies")
    op.drop_table("strategies")
