"""paper-trading trading costs: fees and slippage on paper and replay fills

Revision ID: 0032_trading_costs
Revises: 0031_screener_screens
Create Date: 2026-12-22 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0032_trading_costs"
down_revision: str | None = "0031_screener_screens"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Costs in basis points per paper portfolio and replay session. Existing
    # rows default to zero, so old results keep their cost-free numbers.
    for table in ("paper_portfolios", "replay_sessions"):
        op.add_column(
            table,
            sa.Column(
                "fee_bps", sa.Float(), nullable=False, server_default="0"
            ),
        )
        op.add_column(
            table,
            sa.Column(
                "slippage_bps", sa.Float(), nullable=False, server_default="0"
            ),
        )
    # Every fill records the executed price, the raw market price, and the fee
    # it paid, so market result and costs stay separable after the fact.
    for table in ("paper_fills", "replay_fills"):
        op.add_column(
            table,
            sa.Column("fee", sa.Float(), nullable=False, server_default="0"),
        )
        op.add_column(table, sa.Column("raw_price", sa.Float(), nullable=True))


def downgrade() -> None:
    for table in ("paper_fills", "replay_fills"):
        op.drop_column(table, "raw_price")
        op.drop_column(table, "fee")
    for table in ("paper_portfolios", "replay_sessions"):
        op.drop_column(table, "slippage_bps")
        op.drop_column(table, "fee_bps")
