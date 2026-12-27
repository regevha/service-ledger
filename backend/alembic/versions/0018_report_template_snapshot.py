"""Pin the template definition each report is already using."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0018_report_template_snapshot"
down_revision = "0017_report_intake_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("reports", sa.Column("template_snapshot", postgresql.JSONB(none_as_null=True), nullable=True))
    # The currently stored definition is the earliest recoverable baseline.
    op.execute("""
        UPDATE reports AS r
        SET template_snapshot = jsonb_build_object(
            'instrument_type', t.instrument_type,
            'report_type', t.report_type,
            'model', t.model,
            'field_schema', t.field_schema
        )
        FROM report_templates AS t
        WHERE r.template_id = t.id
    """)


def downgrade() -> None:
    op.drop_column("reports", "template_snapshot")
