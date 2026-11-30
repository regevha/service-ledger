"""Add expiring capabilities for the receipt confirmation page."""
from alembic import op
import sqlalchemy as sa

revision = "0023_intake_unsubscribe_tokens"
down_revision = "0022_intake_sender_receipts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "intake_unsubscribe_tokens",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("address", sa.String(254), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_intake_unsubscribe_tokens_expires_at", "intake_unsubscribe_tokens", ["expires_at"])


def downgrade() -> None:
    op.drop_table("intake_unsubscribe_tokens")
