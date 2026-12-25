"""saved dashboard layouts

Revision ID: 0037_dashboard_layouts
Revises: 0036_paper_portfolio_name
Create Date: 2026-12-25 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0037_dashboard_layouts"
down_revision: str | None = "0036_paper_portfolio_name"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dashboard_layouts",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("interval", sa.String(length=8), nullable=False, server_default="1h"),
        sa.Column("widgets", postgresql.ARRAY(sa.String()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "tenant_id", "name", name="uq_dashboard_layout_tenant_name"
        ),
    )
    op.create_index("ix_dashboard_layout_tenant", "dashboard_layouts", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_dashboard_layout_tenant", table_name="dashboard_layouts")
    op.drop_table("dashboard_layouts")
