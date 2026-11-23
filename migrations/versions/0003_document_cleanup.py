"""Add durable document cleanup requests and deleting status."""

import sqlalchemy as sa
from alembic import op

revision = "0003_document_cleanup"
down_revision = "0002_ingestion_job_lease"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_documents_status", "documents", type_="check")
    op.create_check_constraint(
        "ck_documents_status",
        "documents",
        "status IN ('queued', 'processing', 'ready', 'failed', 'deleting')",
    )
    # Some development databases applied the pre-release migration before this
    # revision was split out. IF NOT EXISTS keeps that transition safe.
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_documents_status_id ON documents (status, id)"
    )
    op.create_table(
        "document_cleanup",
        sa.Column(
            "document_id",
            sa.Uuid(),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error_code", sa.String(64)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )


def downgrade() -> None:
    op.drop_table("document_cleanup")
    op.drop_index("ix_documents_status_id", table_name="documents")
    op.drop_constraint("ck_documents_status", "documents", type_="check")
    op.create_check_constraint(
        "ck_documents_status",
        "documents",
        "status IN ('queued', 'processing', 'ready', 'failed')",
    )
