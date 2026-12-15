"""virtual paper-trading portfolios, positions, and fills

Revision ID: 0018_paper_trading
Revises: 0017_chart_notes
Create Date: 2026-12-15 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0018_paper_trading"
down_revision: str | None = "0017_chart_notes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "paper_portfolios",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column(
            "strategy_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("strategies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("interval", sa.String(length=8), nullable=False, server_default="1m"),
        sa.Column("initial_equity", sa.Float(), nullable=False),
        # Free cash; an open position's notional lives in paper_positions.
        sa.Column("cash", sa.Float(), nullable=False),
        sa.Column("position_size", sa.Float(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="active"),
        # Newest candle already applied, so a redelivered event cannot open or
        # close the same position twice.
        sa.Column("last_open_time_ms", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_paper_portfolios_tenant", "paper_portfolios", ["tenant_id"])
    op.create_index("ix_paper_portfolios_symbol", "paper_portfolios", ["symbol", "interval"])

    op.create_table(
        "paper_positions",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "portfolio_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("paper_portfolios.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("size", sa.Float(), nullable=False),
        sa.Column("entry_price", sa.Float(), nullable=False),
        sa.Column("entry_time_ms", sa.BigInteger(), nullable=False),
        sa.Column("exit_price", sa.Float(), nullable=True),
        sa.Column("exit_time_ms", sa.BigInteger(), nullable=True),
        sa.Column("pnl", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=8), nullable=False, server_default="open"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_paper_positions_portfolio", "paper_positions", ["portfolio_id", "status"])

    op.create_table(
        "paper_fills",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "portfolio_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("paper_portfolios.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("side", sa.String(length=4), nullable=False),
        sa.Column("price", sa.Float(), nullable=False),
        sa.Column("size", sa.Float(), nullable=False),
        sa.Column("notional", sa.Float(), nullable=False),
        sa.Column("reason", sa.String(length=16), nullable=False),
        sa.Column("fill_time_ms", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("portfolio_id", "fill_time_ms", "reason", name="uq_paper_fill_portfolio_time_reason"),
    )
    op.create_index("ix_paper_fills_portfolio", "paper_fills", ["portfolio_id", "fill_time_ms"])


def downgrade() -> None:
    op.drop_index("ix_paper_fills_portfolio", table_name="paper_fills")
    op.drop_table("paper_fills")
    op.drop_index("ix_paper_positions_portfolio", table_name="paper_positions")
    op.drop_table("paper_positions")
    op.drop_index("ix_paper_portfolios_symbol", table_name="paper_portfolios")
    op.drop_index("ix_paper_portfolios_tenant", table_name="paper_portfolios")
    op.drop_table("paper_portfolios")
