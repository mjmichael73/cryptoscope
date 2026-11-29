"""add composite expression trees to alert rules

Revision ID: 0010_alert_rule_expression
Revises: 0009_alert_rule_spread
Create Date: 2026-11-28 18:00:00.000000

Composite rules keep the flat ``symbol``/``comparator``/``threshold`` columns
populated from their first condition, so every existing reader and cooldown
query keeps working. ``expression`` is NULL for flat rules and
``schema_version`` records which tree shape a stored expression uses.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010_alert_rule_expression"
down_revision: str | None = "0009_alert_rule_spread"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "alert_rules",
        sa.Column("expression", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "alert_rules",
        sa.Column(
            "schema_version",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
        ),
    )
    # A composite trigger keeps the tree that fired and the condition that
    # decided it, so the trigger history stays explainable after a rule edit.
    op.add_column(
        "alert_triggers",
        sa.Column("expression", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "alert_triggers", sa.Column("matched_symbol", sa.String(length=32), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("alert_triggers", "matched_symbol")
    op.drop_column("alert_triggers", "expression")
    op.drop_column("alert_rules", "schema_version")
    op.drop_column("alert_rules", "expression")
