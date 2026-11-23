"""Persist billing event identities and current subscription snapshots."""

import sqlalchemy as sa
from alembic import op

revision = "0008_billing"
down_revision = "0007_account_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "billing_events",
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("event_id", sa.String(256), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("provider", "event_id", name="pk_billing_events"),
    )
    op.create_table(
        "billing_subscriptions",
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("subscription_id", sa.String(256), nullable=False),
        sa.Column("event_id", sa.String(256), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("plan_id", sa.String(128), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "quota_limits",
            sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint(
            "provider", "subscription_id", name="pk_billing_subscriptions"
        ),
        sa.CheckConstraint("revision >= 0", name="ck_billing_subscriptions_revision"),
        sa.CheckConstraint(
            "period_end > period_start", name="ck_billing_subscriptions_period"
        ),
        sa.CheckConstraint(
            "status IN ('active', 'canceled', 'past_due', 'refunded')",
            name="ck_billing_subscriptions_status",
        ),
    )
    op.create_index(
        "ix_billing_subscriptions_account", "billing_subscriptions", ["account_id"]
    )


def downgrade() -> None:
    op.drop_index(
        "ix_billing_subscriptions_account", table_name="billing_subscriptions"
    )
    op.drop_table("billing_subscriptions")
    op.drop_table("billing_events")
