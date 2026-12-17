"""Keep the active reading and review progress on the report."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0030_report_review_state"
down_revision = "0029_report_downtime_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("reports", sa.Column("review_state", JSONB(none_as_null=True), nullable=True))


def downgrade() -> None:
    op.drop_column("reports", "review_state")
