"""Store encrypted per-account compatible provider settings."""

import sqlalchemy as sa
from alembic import op

revision = "0010_provider_settings"
down_revision = "0009_administration"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "provider_settings",
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("endpoint_origin", sa.String(512), nullable=False),
        sa.Column("model_id", sa.String(128), nullable=False),
        sa.Column("encrypted_api_key", sa.Text(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "length(endpoint_origin) > 0", name="ck_provider_origin_nonempty"
        ),
        sa.CheckConstraint("length(model_id) > 0", name="ck_provider_model_nonempty"),
        sa.CheckConstraint(
            "length(encrypted_api_key) > 0", name="ck_provider_key_nonempty"
        ),
    )


def downgrade() -> None:
    op.drop_table("provider_settings")
