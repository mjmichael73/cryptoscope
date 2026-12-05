"""persist tenant-scoped chart analyses

Revision ID: 0013_chart_analyses
Revises: 0012_backtest_run_spread
Create Date: 2026-12-06 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013_chart_analyses"
down_revision: str | None = "0012_backtest_run_spread"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "chart_analyses",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("chart_id", sa.String(length=32), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("interval", sa.String(length=8), nullable=False),
        sa.Column("response", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index(
        "ix_chart_analyses_scope_created",
        "chart_analyses",
        ["tenant_id", "chart_id", "symbol", "interval", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_chart_analyses_scope_created", table_name="chart_analyses")
    op.drop_table("chart_analyses")
