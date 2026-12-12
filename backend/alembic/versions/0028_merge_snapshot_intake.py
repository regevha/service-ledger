"""Merge the template snapshot branch and the email intake branch.

main added 0018_report_template_snapshot (reports.template_snapshot) while the email intake
work added 0018_email_intake .. 0027_gmail_receipt_thread (intake_* tables, report_sources).
The two touch independent tables and columns, so this merge has nothing to do. No existing
revision is renamed, so databases already at 0027 or at 0018_report_template_snapshot upgrade cleanly.
"""

revision = "0028_merge_snapshot_intake"
down_revision = ("0018_report_template_snapshot", "0027_gmail_receipt_thread")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
