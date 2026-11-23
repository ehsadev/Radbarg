"""Create the document catalog and ingestion job tables."""

import sqlalchemy as sa
from alembic import op

revision = "0001_document_catalog"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("identity_subject", sa.String(255), nullable=False, unique=True),
    )
    op.create_table(
        "documents",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False, unique=True),
        sa.Column("original_filename", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("owner_id", "sha256", name="uq_documents_owner_sha256"),
        sa.CheckConstraint(
            "status IN ('queued', 'processing', 'ready', 'failed')",
            name="ck_documents_status",
        ),
    )
    op.create_index(
        "ix_documents_owner_created_id", "documents", ["owner_id", "created_at", "id"]
    )
    op.create_table(
        "ingestion_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "document_id", sa.Uuid(), sa.ForeignKey("documents.id"), nullable=False
        ),
        sa.Column("index_revision", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error_code", sa.String(64)),
        sa.UniqueConstraint(
            "document_id", "index_revision", name="uq_jobs_document_revision"
        ),
        sa.CheckConstraint("index_revision > 0", name="ck_jobs_positive_revision"),
        sa.CheckConstraint("attempt_count >= 0", name="ck_jobs_nonnegative_attempts"),
        sa.CheckConstraint(
            "state IN ('queued', 'processing', 'succeeded', 'failed')",
            name="ck_jobs_state",
        ),
    )


def downgrade() -> None:
    op.drop_table("ingestion_jobs")
    op.drop_index("ix_documents_owner_created_id", table_name="documents")
    op.drop_table("documents")
    op.drop_table("users")
