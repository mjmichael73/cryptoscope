"""persist rolling close history for alert evaluation

Revision ID: 0006_price_history
Revises: 0005_demo_tenant
Create Date: 2026-11-27 12:00:00.000000

The alert service keeps the last N closes per (tenant, symbol, interval) so
crossing, percent-change, and RSI comparators survive a restart. The table is
written by the alert service; like ``alert_triggers``, its schema is owned by
the command service's migration chain.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_price_history"
down_revision: str | None = "0005_demo_tenant"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "price_history",
        sa.Column("tenant_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("interval", sa.String(length=8), nullable=False),
        sa.Column("open_time_ms", sa.BigInteger(), nullable=False),
        sa.Column("close", sa.Float(), nullable=False),
        sa.PrimaryKeyConstraint(
            "tenant_id",
            "symbol",
            "interval",
            "open_time_ms",
            name="pk_price_history",
        ),
    )


def downgrade() -> None:
    op.drop_table("price_history")
