"""0033_inferred_by_model (SL-222, #645): upgrade, downgrade, upgrade on an isolated database with
invented templates and reports, then alembic check."""
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
from urllib.parse import urlencode

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

BACKEND = Path(__file__).resolve().parents[1]
BEFORE, AFTER = "0032_instrument_lab_manager", "0033_inferred_by_model"

SERIAL = {"name": "serial_number", "type": "text", "unit": None, "notes": None, "filled_by_person": True}
CATEGORY = {"name": "fault_category", "type": "enum[]", "unit": None, "notes": "n", "options": ["optics"]}
OLD = {"fields": [SERIAL, {**CATEGORY, "filled_by_person": True}]}
NEW = {"fields": [SERIAL, {**CATEGORY, "inferred_by_model": True, "accept_level": 0.6}]}
PLAIN = {"fields": [CATEGORY]}  # someone already turned the flag off: stays as it is


def _alembic(url, *args):
    result = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND,
                            env={**os.environ, "DATABASE_URL": url}, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def _snapshot(report_type, schema):
    return {"instrument_type": "flow_cytometer", "report_type": report_type, "model": None, "field_schema": schema}


def _seed(engine) -> None:
    with engine.begin() as conn:
        for name, report_type, model, schema in (
            ("repair", "repair", None, OLD),
            ("plain", "repair", "Model Y", PLAIN),
            ("pm", "preventive_maintenance", None, OLD),
        ):
            conn.execute(
                text("INSERT INTO report_templates (id, instrument_type, report_type, model, field_schema) "
                     "VALUES (:id, 'flow_cytometer', :rt, :model, CAST(:schema AS JSONB))"),
                {"id": uuid.uuid5(uuid.NAMESPACE_OID, name), "rt": report_type, "model": model,
                 "schema": json.dumps(schema)},
            )
        for name, snapshot in (
            ("repair", _snapshot("repair", OLD)),
            ("plain", _snapshot("repair", PLAIN)),
            ("pm", _snapshot("preventive_maintenance", OLD)),
            ("none", None),
        ):
            conn.execute(
                text("INSERT INTO reports (id, status, extracted_fields, template_snapshot) "
                     "VALUES (:id, 'draft', '{}', CAST(:snapshot AS JSONB))"),
                {"id": uuid.uuid5(uuid.NAMESPACE_OID, name),
                 "snapshot": json.dumps(snapshot) if snapshot else None},
            )


def _state(engine) -> tuple[dict, dict]:
    def by_id(conn, sql):
        return {row[0]: row[1] for row in conn.execute(text(sql))}

    with engine.connect() as conn:
        templates = by_id(conn, "SELECT id, field_schema FROM report_templates")
        reports = by_id(conn, "SELECT id, template_snapshot FROM reports")
    key = lambda name: uuid.uuid5(uuid.NAMESPACE_OID, name)  # noqa: E731
    return (
        {n: templates[key(n)] for n in ("repair", "plain", "pm")},
        {n: reports[key(n)] for n in ("repair", "plain", "pm", "none")},
    )


def _expected(repair_schema):
    return (
        {"repair": repair_schema, "plain": PLAIN, "pm": OLD},
        {"repair": _snapshot("repair", repair_schema), "plain": _snapshot("repair", PLAIN),
         "pm": _snapshot("preventive_maintenance", OLD), "none": None},
    )


def test_inferred_by_model_migration_round_trip():
    base = make_url(os.environ["DATABASE_URL"])
    name = f"sl_inferred_{uuid.uuid4().hex[:8]}"
    admin = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    engine = None
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    # Keep Unix socket path slashes literal (see test_migration_email_intake.py).
    url = base.set(database=name, query={}).render_as_string(hide_password=False)
    if base.query:
        url += "?" + urlencode(base.query, doseq=True, safe="/")
    try:
        _alembic(url, "upgrade", BEFORE)
        engine = create_engine(url)
        _seed(engine)
        assert _state(engine) == _expected(OLD)
        for _ in range(2):
            _alembic(url, "upgrade", AFTER)
            assert _state(engine) == _expected(NEW)
            _alembic(url, "downgrade", BEFORE)
            assert _state(engine) == _expected(OLD)
        _alembic(url, "upgrade", "head")
        assert _state(engine) == _expected(NEW)
        # The models match the migrations.
        _alembic(url, "check")
    finally:
        if engine is not None:
            engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
