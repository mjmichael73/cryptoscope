"""persist walk-forward optimization runs

Revision ID: 0024_optimization_runs
Revises: 0023_market_digests
Create Date: 2026-12-20 00:00:00.000000

An optimization replays one alert rule over a fixed range for every point of
a parameter grid, splitting the range into an in-sample and an out-of-sample
window so the ranking cannot be fitted to the data it is scored on. Like the
backtest tables, the alert service writes and reads it while the command
service's migration chain owns the schema.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0024_optimization_runs"
down_revision: str | None = "0023_market_digests"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "optimization_runs",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("rule_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("symbol", sa.String(length=20), nullable=False),
        sa.Column("symbol_b", sa.String(length=32), nullable=True),
        sa.Column("interval", sa.String(length=8), nullable=False),
        sa.Column("comparator", sa.String(length=32), nullable=False),
        # The rule's current values; the grid is swept around them.
        sa.Column("threshold", sa.Float(), nullable=False),
        sa.Column("window_seconds", sa.Integer(), nullable=True),
        sa.Column("cooldown_seconds", sa.Integer(), nullable=False),
        sa.Column("expression", postgresql.JSONB(), nullable=True),
        # {"thresholds": [...], "windows": [...]} as submitted.
        sa.Column("grid", postgresql.JSONB(), nullable=False),
        sa.Column(
            "train_fraction",
            sa.Float(),
            nullable=False,
            server_default=sa.text("0.7"),
        ),
        sa.Column("from_ms", sa.BigInteger(), nullable=False),
        sa.Column("to_ms", sa.BigInteger(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'pending'"),
        ),
        sa.Column(
            "combinations", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column("completed", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("best", postgresql.JSONB(), nullable=True),
        sa.Column("result", postgresql.JSONB(), nullable=True),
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
        "ix_optimization_runs_tenant_created",
        "optimization_runs",
        ["tenant_id", "created_at"],
    )
    op.create_index(
        "ix_optimization_runs_rule_created",
        "optimization_runs",
        ["rule_id", "created_at"],
    )
    op.create_index(
        "ix_optimization_runs_status_created",
        "optimization_runs",
        ["status", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_optimization_runs_status_created", table_name="optimization_runs")
    op.drop_index("ix_optimization_runs_rule_created", table_name="optimization_runs")
    op.drop_index("ix_optimization_runs_tenant_created", table_name="optimization_runs")
    op.drop_table("optimization_runs")
