"""Worker owner column on extraction jobs.

One nullable column, extraction_jobs.worker_id: the ID of the worker that claimed the job, so that a later
change can stop one worker writing over another's job. No default and no backfill: jobs claimed before this
migration stay NULL. No index, because every query that reads it also filters by the primary key.
"""
from alembic import op
import sqlalchemy as sa

revision = "0030_job_worker_id"
down_revision = "0029_report_downtime_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("extraction_jobs", sa.Column("worker_id", sa.String(255), nullable=True))


def downgrade() -> None:
    op.drop_column("extraction_jobs", "worker_id")
