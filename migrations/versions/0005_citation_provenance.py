"""Keep native versus OCR provenance in persisted citation snapshots."""

import sqlalchemy as sa
from alembic import op

revision = "0005_citation_provenance"
down_revision = "0004_conversations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "citations",
        sa.Column("provenance", sa.String(16), nullable=False, server_default="native"),
    )


def downgrade() -> None:
    op.drop_column("citations", "provenance")
