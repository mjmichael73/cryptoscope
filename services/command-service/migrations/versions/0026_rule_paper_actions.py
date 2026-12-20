"""alert-rule paper actions and trigger-keyed paper fills

Revision ID: 0026_rule_paper_actions
Revises: 0025_replay_trading
Create Date: 2026-12-21 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0026_rule_paper_actions"
down_revision: str | None = "0025_replay_trading"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A rule may carry one paper-trading action: buy or sell on its target
    # portfolio when it fires. Both columns are NULL for rules without one.
    op.add_column(
        "alert_rules", sa.Column("paper_action", sa.String(length=8), nullable=True)
    )
    op.add_column(
        "alert_rules",
        sa.Column(
            "paper_portfolio_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("paper_portfolios.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )

    # The trigger that produced an action fill. NULL for strategy fills, so
    # the unique index only constrains rule-driven ones and a redelivered
    # trigger can never trade twice.
    op.add_column(
        "paper_fills",
        sa.Column(
            "source_trigger_id", postgresql.UUID(as_uuid=False), nullable=True
        ),
    )
    op.create_index(
        "uq_paper_fill_source_trigger",
        "paper_fills",
        ["source_trigger_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_paper_fill_source_trigger", table_name="paper_fills")
    op.drop_column("paper_fills", "source_trigger_id")
    op.drop_column("alert_rules", "paper_portfolio_id")
    op.drop_column("alert_rules", "paper_action")
