"""Track ready index revisions and schedule failed cleanup retries."""

import sqlalchemy as sa
from alembic import op

revision = "0006_index_backoff"
down_revision = "0005_citation_provenance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "documents", sa.Column("ready_index_revision", sa.Integer(), nullable=True)
    )
    op.add_column(
        "document_cleanup",
        sa.Column(
            "available_after",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )


def downgrade() -> None:
    op.drop_column("document_cleanup", "available_after")
    op.drop_column("documents", "ready_index_revision")
