"""Persist access grants, support status and append-only admin audit records."""

import sqlalchemy as sa
from alembic import op

revision = "0009_administration"
down_revision = "0008_billing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "support_status", sa.String(16), nullable=False, server_default="normal"
        ),
    )
    op.create_check_constraint(
        "ck_users_support_status",
        "users",
        "support_status IN ('normal', 'review', 'suspended')",
    )
    op.create_table(
        "access_grants",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column(
            "issuer_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "recipient_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "limits",
            sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("kind IN ('gift', 'test')", name="ck_access_grants_kind"),
        sa.CheckConstraint("expires_at > starts_at", name="ck_access_grants_period"),
        sa.CheckConstraint("length(reason) > 0", name="ck_access_grants_reason"),
    )
    op.create_index(
        "ix_access_grants_recipient_window",
        "access_grants",
        ["recipient_id", "starts_at", "expires_at"],
    )
    op.create_table(
        "admin_audit_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "actor_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("target_id", sa.String(64), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "metadata",
            sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), "postgresql"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_admin_audit_events_target_time",
        "admin_audit_events",
        ["target_id", "occurred_at"],
    )
    op.execute("""CREATE FUNCTION reject_admin_audit_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN
        RAISE EXCEPTION 'admin audit events are append-only';
        END $$""")
    op.execute("""CREATE TRIGGER trg_admin_audit_append_only
        BEFORE UPDATE OR DELETE ON admin_audit_events
        FOR EACH ROW EXECUTE FUNCTION reject_admin_audit_mutation()""")


def downgrade() -> None:
    op.execute("DROP TRIGGER trg_admin_audit_append_only ON admin_audit_events")
    op.execute("DROP FUNCTION reject_admin_audit_mutation()")
    op.drop_index("ix_admin_audit_events_target_time", table_name="admin_audit_events")
    op.drop_table("admin_audit_events")
    op.drop_index("ix_access_grants_recipient_window", table_name="access_grants")
    op.drop_table("access_grants")
    op.drop_constraint("ck_users_support_status", "users", type_="check")
    op.drop_column("users", "support_status")
