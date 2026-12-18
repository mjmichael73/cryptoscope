"""manual portfolios and their holdings

Revision ID: 0020_portfolios
Revises: 0019_copilot_drafts
Create Date: 2026-12-19 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0020_portfolios"
down_revision: str | None = "0019_copilot_drafts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "portfolios",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_portfolio_tenant", "portfolios", ["tenant_id"])
    op.create_unique_constraint(
        "uq_portfolio_tenant_name", "portfolios", ["tenant_id", "name"]
    )

    op.create_table(
        "portfolio_positions",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "portfolio_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("portfolios.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("side", sa.String(length=8), nullable=False, server_default="long"),
        sa.Column("quantity", sa.Float(), nullable=False),
        # Weighted average entry price of the open quantity.
        sa.Column("average_cost", sa.Float(), nullable=False),
        # Accumulated PnL of the closes already realized on this position.
        sa.Column("realized_pnl", sa.Float(), nullable=False, server_default="0"),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint(
            "portfolio_id",
            "symbol",
            "side",
            name="uq_portfolio_position_symbol_side",
        ),
    )
    op.create_index(
        "ix_portfolio_position_tenant",
        "portfolio_positions",
        ["tenant_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_portfolio_position_tenant", table_name="portfolio_positions"
    )
    op.drop_table("portfolio_positions")
    op.drop_constraint("uq_portfolio_tenant_name", "portfolios", type_="unique")
    op.drop_index("ix_portfolio_tenant", table_name="portfolios")
    op.drop_table("portfolios")
