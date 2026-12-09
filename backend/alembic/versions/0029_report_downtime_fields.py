"""Fault date and half days for downtime tracking on repair reports.

Three nullable columns on reports: when the fault was first noticed (a date plus "am" or "pm") and the half
of the service date the service ended in. Downtime itself is computed, not stored. No backfill: older
reports stay blank, and only repairs that have a fault date count.
"""
from alembic import op
import sqlalchemy as sa

revision = "0029_report_downtime_fields"
down_revision = "0028_merge_snapshot_intake"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("reports", sa.Column("fault_noticed_date", sa.Date(), nullable=True))
    op.add_column("reports", sa.Column("fault_noticed_half", sa.String(2), nullable=True))
    op.add_column("reports", sa.Column("service_end_half", sa.String(2), nullable=True))
    op.create_check_constraint("ck_reports_fault_noticed_half", "reports", "fault_noticed_half in ('am', 'pm')")
    op.create_check_constraint("ck_reports_service_end_half", "reports", "service_end_half in ('am', 'pm')")


def downgrade() -> None:
    op.drop_constraint("ck_reports_service_end_half", "reports", type_="check")
    op.drop_constraint("ck_reports_fault_noticed_half", "reports", type_="check")
    op.drop_column("reports", "service_end_half")
    op.drop_column("reports", "fault_noticed_half")
    op.drop_column("reports", "fault_noticed_date")
