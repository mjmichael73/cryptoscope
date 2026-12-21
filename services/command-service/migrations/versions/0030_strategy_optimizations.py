"""strategy walk-forward optimizations on the shared run queue

Revision ID: 0030_strategy_optimizations
Revises: 0029_paper_brackets
Create Date: 2026-12-22 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0030_strategy_optimizations"
down_revision: str | None = "0029_paper_brackets"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A strategy sweep shares the rule optimizer's queue and state machine, so
    # the rule id becomes optional and the run says which kind it is. Strategy
    # runs keep their saved trees in strategy_snapshot rather than the flat
    # rule columns.
    op.alter_column(
        "optimization_runs",
        "rule_id",
        existing_type=postgresql.UUID(as_uuid=False),
        nullable=True,
    )
    op.add_column(
        "optimization_runs",
        sa.Column(
            "kind", sa.String(length=16), nullable=False, server_default="rule"
        ),
    )
    op.add_column(
        "optimization_runs",
        sa.Column("strategy_id", postgresql.UUID(as_uuid=False), nullable=True),
    )
    op.add_column(
        "optimization_runs",
        sa.Column("strategy_snapshot", postgresql.JSONB(), nullable=True),
    )
    op.create_index(
        "ix_optimization_runs_strategy_id",
        "optimization_runs",
        ["strategy_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_optimization_runs_strategy_id", table_name="optimization_runs")
    op.drop_column("optimization_runs", "strategy_snapshot")
    op.drop_column("optimization_runs", "strategy_id")
    op.drop_column("optimization_runs", "kind")
    op.alter_column(
        "optimization_runs",
        "rule_id",
        existing_type=postgresql.UUID(as_uuid=False),
        nullable=False,
    )
