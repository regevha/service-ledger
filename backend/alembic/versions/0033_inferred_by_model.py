"""inferred_by_model: fault category is accepted from 60% confidence (#645)

Fault category is not printed on the form; the model infers it. In repair
templates, and in the template copy saved on each repair report
(`reports.template_snapshot`), a `fault_category` field marked
`"filled_by_person": true` loses that key and gets `"inferred_by_model": true`
and `"accept_level": 0.6`. Without the snapshot half, reports already saved
would keep asking for the category to be checked. Data only; no columns change.

The downgrade turns exactly that combination back into `filled_by_person`. A
repair `fault_category` given the same two values by hand after the upgrade is
turned back too.

Revision ID: 0033_inferred_by_model
Revises: 0032_instrument_lab_manager
Create Date: 2026-12-21 20:00:00.000000

"""
import json
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0033_inferred_by_model'
down_revision: Union[str, None] = '0032_instrument_lab_manager'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

FIELD_NAME = "fault_category"
ACCEPT_LEVEL = 0.6


def _infer(field: dict) -> dict:
    if field.get("name") == FIELD_NAME and field.get("filled_by_person") is True:
        del field["filled_by_person"]
        field["inferred_by_model"] = True
        field["accept_level"] = ACCEPT_LEVEL
    return field


def _restore(field: dict) -> dict:
    if (
        field.get("name") == FIELD_NAME
        and field.get("inferred_by_model") is True
        and field.get("accept_level") == ACCEPT_LEVEL
    ):
        del field["inferred_by_model"]
        del field["accept_level"]
        field["filled_by_person"] = True
    return field


def _changed_schema(schema, change) -> dict | None:
    """The field schema with `change` applied to each field, or None when nothing changes."""
    if not isinstance(schema, dict) or not isinstance(schema.get("fields"), list):
        return None
    fields = [change(dict(f)) if isinstance(f, dict) else f for f in schema["fields"]]
    return None if fields == schema["fields"] else {**schema, "fields": fields}


def _rewrite(change) -> None:
    conn = op.get_bind()
    templates = conn.execute(
        sa.text("SELECT id, field_schema FROM report_templates WHERE report_type = 'repair'")
    ).fetchall()
    for row_id, schema in templates:
        new = _changed_schema(schema, change)
        if new is not None:
            conn.execute(
                sa.text("UPDATE report_templates SET field_schema = CAST(:value AS JSONB) WHERE id = :id"),
                {"value": json.dumps(new), "id": row_id},
            )

    snapshots = conn.execute(
        sa.text("SELECT id, template_snapshot FROM reports WHERE template_snapshot ->> 'report_type' = 'repair'")
    ).fetchall()
    for row_id, snapshot in snapshots:
        new = _changed_schema(snapshot.get("field_schema"), change)
        if new is not None:
            conn.execute(
                sa.text("UPDATE reports SET template_snapshot = CAST(:value AS JSONB) WHERE id = :id"),
                {"value": json.dumps({**snapshot, "field_schema": new}), "id": row_id},
            )


def upgrade() -> None:
    _rewrite(_infer)


def downgrade() -> None:
    _rewrite(_restore)
