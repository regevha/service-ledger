"""Keep held PDF names and add a per-file preview key."""
from alembic import op
import sqlalchemy as sa

revision = "0024_intake_held_review"
down_revision = "0023_intake_unsubscribe_tokens"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("intake_files", sa.Column("original_filename", sa.String(200), nullable=True))
    op.add_column("intake_files", sa.Column("preview_key", sa.Uuid(), nullable=True))
    op.execute("UPDATE intake_files SET preview_key = gen_random_uuid() WHERE outcome = 'held'")


def downgrade() -> None:
    op.drop_column("intake_files", "preview_key")
    op.drop_column("intake_files", "original_filename")
