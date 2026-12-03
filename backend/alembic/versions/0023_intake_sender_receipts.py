"""Store per-address receipt preferences without changing existing addresses."""

import sqlalchemy as sa
from alembic import op

revision = "0023_intake_sender_receipts"
down_revision = "0022_intake_polling_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("intake_allow_entries", sa.Column("send_receipts", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    op.drop_column("intake_allow_entries", "send_receipts")
