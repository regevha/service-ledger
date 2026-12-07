"""Preserve the original email filename with a draft's source."""
from alembic import op
import sqlalchemy as sa

revision = "0026_email_source_filename"
down_revision = "0025_intake_held_review"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("report_sources", sa.Column("original_filename", sa.String(200), nullable=True))


def downgrade() -> None:
    op.drop_column("report_sources", "original_filename")
