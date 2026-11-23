"""Record durable idempotent quota reservations."""

import sqlalchemy as sa
from alembic import op

revision = "0011_usage_reservations"
down_revision = "0010_provider_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "usage_reservations",
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("quota", sa.String(64), nullable=False),
        sa.Column("operation_id", sa.Uuid(), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("account_id", "quota", "operation_id"),
        sa.CheckConstraint("amount > 0", name="ck_usage_reservation_amount"),
    )
    op.create_index(
        "ix_usage_reservation_window",
        "usage_reservations",
        ["account_id", "quota", "window_start"],
    )


def downgrade() -> None:
    op.drop_table("usage_reservations")
