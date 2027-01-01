"""BookitLab usage data (docs/features/bookit-usage/DATA_MODEL.md).

Adds one nullable column, instruments.bookit_asset_id (String(64), unique, no default): BookitLab's Asset ID for
the unit, NULL when not matched. No backfill: every existing instrument gets NULL. Adds one new, empty table,
bookit_reservations: one row per BookitLab reservation, with only the asset, times, status and hours (no person,
group, budget, remark or billing column). Its instrument_id points at instruments.id with ON DELETE SET NULL, so
deleting an instrument leaves its reservations unmatched instead of failing. Times are stored without a time zone
(the export's Israel wall-clock times).

No existing row changes. Downgrade drops the table, then the unique constraint and the column, so uploaded
reservations and confirmed matches are lost; nothing else is.

Revision ID: 0034_bookit_usage
Revises: 0033_inferred_by_model
Create Date: 2026-12-31 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = '0034_bookit_usage'
down_revision: Union[str, None] = '0033_inferred_by_model'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("instruments", sa.Column("bookit_asset_id", sa.String(length=64), nullable=True))
    op.create_unique_constraint("uq_instruments_bookit_asset_id", "instruments", ["bookit_asset_id"])

    op.create_table(
        "bookit_reservations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("bookit_id", sa.String(length=64), nullable=False),
        sa.Column("asset_id", sa.String(length=64), nullable=False),
        sa.Column("instrument_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("equipment_id", sa.String(length=64), nullable=True),
        sa.Column("instrument_name", sa.String(length=255), nullable=False),
        sa.Column("service_group", sa.String(length=255), nullable=True),
        sa.Column("service_group_id", sa.String(length=64), nullable=True),
        sa.Column("start_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("record_date", sa.DateTime(timezone=False), nullable=True),
        sa.Column("status", sa.String(length=64), nullable=False),
        sa.Column("cancelled_before", sa.String(length=32), nullable=True),
        sa.Column("usage_count", sa.Integer(), nullable=True),
        sa.Column("duration_hours", sa.Numeric(8, 2), nullable=False),
        sa.Column("last_modified_at", sa.DateTime(timezone=False), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("bookit_id", name="uq_bookit_reservations_bookit_id"),
        sa.CheckConstraint("end_at >= start_at", name="ck_bookit_reservations_end_after_start"),
        sa.CheckConstraint("duration_hours >= 0", name="ck_bookit_reservations_duration_not_negative"),
    )
    op.create_index("ix_bookit_reservations_asset_id", "bookit_reservations", ["asset_id"])
    op.create_index("ix_bookit_reservations_instrument_start", "bookit_reservations", ["instrument_id", "start_at"])


def downgrade() -> None:
    op.drop_index("ix_bookit_reservations_instrument_start", table_name="bookit_reservations")
    op.drop_index("ix_bookit_reservations_asset_id", table_name="bookit_reservations")
    op.drop_table("bookit_reservations")
    op.drop_constraint("uq_instruments_bookit_asset_id", "instruments", type_="unique")
    op.drop_column("instruments", "bookit_asset_id")
