"""market digest schedules and stored reports

Revision ID: 0023_market_digests
Revises: 0022_share_links
Create Date: 2026-12-19 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0023_market_digests"
down_revision: str | None = "0022_share_links"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "market_digest_settings",
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("tenants.id"),
            primary_key=True,
        ),
        # The opt-out switch; a row exists only after the tenant configures it.
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("hour", sa.Integer(), nullable=False, server_default="8"),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    op.create_table(
        "market_digest_reports",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("digest_date", sa.String(length=10), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "tenant_id", "digest_date", name="uq_market_digest_tenant_date"
        ),
    )
    op.create_index(
        "ix_market_digest_reports_tenant",
        "market_digest_reports",
        ["tenant_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_market_digest_reports_tenant", table_name="market_digest_reports"
    )
    op.drop_table("market_digest_reports")
    op.drop_table("market_digest_settings")
