"""Add expiring worker leases for recoverable ingestion jobs."""

import sqlalchemy as sa
from alembic import op

revision = "0002_ingestion_job_lease"
down_revision = "0001_document_catalog"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ingestion_jobs",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_ingestion_jobs_state_lease",
        "ingestion_jobs",
        ["state", "lease_expires_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_ingestion_jobs_state_lease", table_name="ingestion_jobs")
    op.drop_column("ingestion_jobs", "lease_expires_at")
