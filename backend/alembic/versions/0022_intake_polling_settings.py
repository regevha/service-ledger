"""Store the automatic email polling settings shared by the API and pollers."""

import sqlalchemy as sa
from alembic import op

revision = "0022_intake_polling_settings"
down_revision = "0021_intake_health"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "intake_polling_settings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("interval_minutes", sa.Integer(), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_intake_polling_settings_singleton"),
        sa.CheckConstraint("interval_minutes BETWEEN 1 AND 60", name="ck_intake_polling_settings_interval"),
    )


def downgrade() -> None:
    op.drop_table("intake_polling_settings")
