"""Lab manager on the instrument.

Adds one nullable column, instruments.lab_manager (free text, no length, like distributor): the instrument's
current lab manager, NULL when none. No index, no foreign key. No data is copied into it: no lab manager was ever
entered on a report (reports.technician_name is left as it is here; a later migration drops it). The column
carries a comment that tags it as possibly sensitive (a person's name, issue #450).

No existing row changes. Downgrade drops the column, so lab managers entered since the upgrade are lost.
"""
from alembic import op
import sqlalchemy as sa

revision = "0032_instrument_lab_manager"
down_revision = "0031_report_photos"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "instruments",
        sa.Column("lab_manager", sa.String(), nullable=True, comment="Possibly sensitive: a person's name (issue #450)"),
    )


def downgrade() -> None:
    op.drop_column("instruments", "lab_manager")
