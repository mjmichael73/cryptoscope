"""persist asynchronous price-history backfill jobs

Revision ID: 0007_backfill_jobs
Revises: 0006_price_history
Create Date: 2026-11-27 13:30:00.000000

Backfills run as alert-service background jobs so an admin request returns
immediately and the UI can poll progress. The alert service writes and reads
this table; like the other alert tables, its schema is owned by the command
service's migration chain.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007_backfill_jobs"
down_revision: str | None = "0006_price_history"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "backfill_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("interval", sa.String(length=8), nullable=False),
        sa.Column("from_ms", sa.BigInteger(), nullable=False),
        sa.Column("to_ms", sa.BigInteger(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'pending'"),
        ),
        sa.Column("imported", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("stored", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_backfill_jobs_tenant_created",
        "backfill_jobs",
        ["tenant_id", "created_at"],
    )
    op.create_index(
        "ix_backfill_jobs_status_created",
        "backfill_jobs",
        ["status", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_backfill_jobs_status_created", table_name="backfill_jobs")
    op.drop_index("ix_backfill_jobs_tenant_created", table_name="backfill_jobs")
    op.drop_table("backfill_jobs")
