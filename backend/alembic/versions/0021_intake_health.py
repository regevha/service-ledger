"""Retain the last check and success for each email connection activity."""

import sqlalchemy as sa
from alembic import op

revision = "0021_intake_health"
down_revision = "0020_receipt_filenames"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "intake_connection_health",
        sa.Column("activity", sa.String(12), primary_key=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("succeeded_at", sa.DateTime(timezone=True)),
        sa.Column("error_code", sa.String(24)),
    )


def downgrade() -> None:
    op.drop_table("intake_connection_health")
