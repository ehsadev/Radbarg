"""Persist external identities, sign-in challenges, OIDC state and sessions."""

import sqlalchemy as sa
from alembic import op

revision = "0007_account_identity"
down_revision = "0006_index_backoff"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_table(
        "external_identities",
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("subject", sa.String(512), nullable=False),
        sa.Column("email", sa.String(320)),
        sa.Column(
            "email_verified", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.PrimaryKeyConstraint("provider", "subject", name="pk_external_identities"),
        sa.CheckConstraint(
            "length(provider) > 0", name="ck_external_identities_provider"
        ),
        sa.CheckConstraint(
            "length(subject) > 0", name="ck_external_identities_subject"
        ),
    )
    op.create_index(
        "ix_external_identities_account", "external_identities", ["account_id"]
    )

    op.create_table(
        "identity_challenges",
        sa.Column("token_digest", sa.String(64), primary_key=True),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column(
            "account_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE")
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "(purpose = 'sign_in' AND account_id IS NULL) OR "
            "(purpose = 'link_email' AND account_id IS NOT NULL)",
            name="ck_identity_challenges_scope",
        ),
    )

    op.create_table(
        "oidc_login_challenges",
        sa.Column("state_digest", sa.String(64), primary_key=True),
        sa.Column("browser_digest", sa.String(64), nullable=False),
        sa.Column("nonce", sa.String(256), nullable=False),
        sa.Column("code_verifier", sa.String(256), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "identity_sessions",
        sa.Column("token_digest", sa.String(64), primary_key=True),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Index("ix_identity_sessions_account", "account_id"),
    )


def downgrade() -> None:
    op.drop_table("identity_sessions")
    op.drop_table("oidc_login_challenges")
    op.drop_table("identity_challenges")
    op.drop_index("ix_external_identities_account", table_name="external_identities")
    op.drop_table("external_identities")
    op.drop_column("users", "created_at")
