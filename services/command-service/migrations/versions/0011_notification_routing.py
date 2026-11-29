"""notification channels, per-rule routing, quiet hours, digests, delivery log

Revision ID: 0011_notification_routing
Revises: 0010_alert_rule_expression
Create Date: 2026-11-28 20:00:00.000000

The alert service evaluates rules; this schema lets it route a trigger to
tenant-owned channels instead of one process-wide fan-out. Delivery is queued in
``notification_outbox`` in the same transaction that writes the trigger, so a
slow channel can never delay or drop a trigger. Secrets are encrypted by the
service before they reach ``notification_channels.secret``; the column is
opaque to the database.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011_notification_routing"
down_revision: str | None = "0010_alert_rule_expression"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "notification_channels",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("config", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("secret", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("tenant_id", "name", name="uq_notification_channels_tenant_name"),
    )
    op.create_index(
        "ix_notification_channels_tenant_id", "notification_channels", ["tenant_id"]
    )

    op.create_table(
        "alert_rule_channels",
        sa.Column(
            "rule_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("alert_rules.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "channel_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("notification_channels.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=False), nullable=False),
    )
    op.create_index("ix_alert_rule_channels_tenant_id", "alert_rule_channels", ["tenant_id"])

    op.create_table(
        "notification_settings",
        sa.Column("tenant_id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "quiet_hours_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "quiet_start_minute", sa.Integer(), nullable=False, server_default=sa.text("1320")
        ),
        sa.Column(
            "quiet_end_minute", sa.Integer(), nullable=False, server_default=sa.text("420")
        ),
        sa.Column(
            "timezone", sa.String(length=64), nullable=False, server_default=sa.text("'UTC'")
        ),
        sa.Column(
            "digest_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("digest_hour", sa.Integer(), nullable=False, server_default=sa.text("8")),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    op.create_table(
        "notification_outbox",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("rule_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("trigger_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column(
            "channel_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("notification_channels.id"),
            nullable=True,
        ),
        sa.Column(
            "status", sa.String(length=20), nullable=False, server_default=sa.text("'pending'")
        ),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_notification_outbox_tenant_id", "notification_outbox", ["tenant_id"])
    op.create_index("ix_notification_outbox_rule_id", "notification_outbox", ["rule_id"])
    op.create_index("ix_notification_outbox_trigger_id", "notification_outbox", ["trigger_id"])
    op.create_index("ix_notification_outbox_status", "notification_outbox", ["status"])
    op.create_index(
        "ix_notification_outbox_due", "notification_outbox", ["status", "next_attempt_at"]
    )

    op.create_table(
        "delivery_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "outbox_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("notification_outbox.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "attempted_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_delivery_attempts_outbox_id", "delivery_attempts", ["outbox_id"])
    op.create_index("ix_delivery_attempts_tenant_id", "delivery_attempts", ["tenant_id"])

    op.create_table(
        "notification_digests",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column(
            "channel_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("notification_channels.id"),
            nullable=False,
        ),
        sa.Column("digest_date", sa.String(length=10), nullable=False),
        sa.Column("trigger_ids", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("trigger_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("status", sa.String(length=16), nullable=False, server_default=sa.text("'sent'")),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "tenant_id", "channel_id", "digest_date", name="uq_notification_digests_scope"
        ),
    )
    op.create_index("ix_notification_digests_tenant_id", "notification_digests", ["tenant_id"])


def downgrade() -> None:
    op.drop_table("notification_digests")
    op.drop_table("delivery_attempts")
    op.drop_table("notification_outbox")
    op.drop_table("notification_settings")
    op.drop_table("alert_rule_channels")
    op.drop_table("notification_channels")
