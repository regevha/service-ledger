"""Keep the Gmail thread ID while a threaded receipt is pending."""

import sqlalchemy as sa
from alembic import op

revision = "0026_gmail_receipt_thread"
down_revision = "0025_email_source_filename"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("intake_messages", sa.Column("reply_thread_id", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("intake_messages", "reply_thread_id")
