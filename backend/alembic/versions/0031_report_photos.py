"""Report photos table.

A new table, report_photos: one row per photo added to a report, with the paths of the stored photo and its
thumbnail relative to the storage root (the same rule as attachments.file_path), an optional caption, the
stored size and whether the server blurred a face. Nothing about where the photo came from is stored (R-7).
The foreign key to reports cascades on delete, so deleting a report deletes its photo rows. One index,
(report_id, created_at), for the photo strip in order and the photo count per report; it also serves lookups
by report_id alone, so there is no separate report_id index.

No existing table or row changes. Downgrade drops the index and the table.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0031_report_photos"
down_revision = "0030_job_worker_id"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "report_photos",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("report_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("file_path", sa.String(), nullable=False),
        sa.Column("thumbnail_path", sa.String(), nullable=False),
        sa.Column("caption", sa.String(length=200), nullable=True),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("server_blurred", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["report_id"], ["reports.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_report_photos_report_id_created_at", "report_photos", ["report_id", "created_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_report_photos_report_id_created_at", table_name="report_photos")
    op.drop_table("report_photos")
