"""instruments.lab_manager (SL-177, AC-12): upgrade, downgrade, upgrade on an isolated database, then alembic check."""
import os
import subprocess
import sys
import uuid
from pathlib import Path
from urllib.parse import urlencode

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

BACKEND = Path(__file__).resolve().parents[1]
BEFORE, AFTER = "0031_report_photos", "0032_instrument_lab_manager"


def _alembic(url, *args):
    result = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND,
                            env={**os.environ, "DATABASE_URL": url}, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def _columns(engine) -> dict:
    return {c["name"]: c for c in inspect(engine).get_columns("instruments")}


def test_lab_manager_migration_round_trip():
    base = make_url(os.environ["DATABASE_URL"])
    name = f"sl_labmgr_{uuid.uuid4().hex[:8]}"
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
        # An existing instrument survives both directions unchanged, and gets no lab manager.
        instrument_id = uuid.uuid4()
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO instruments (id, name, instrument_type, model, serial_number, status) "
                              "VALUES (:id, 'Sorter A', 'flow_cytometer', 'Model X', 'SN-TEST-0001', 'active')"),
                         {"id": instrument_id})
        assert "lab_manager" not in _columns(engine)
        for _ in range(2):
            _alembic(url, "upgrade", AFTER)
            column = _columns(engine)["lab_manager"]
            assert column["nullable"] is True and column["default"] is None
            assert str(column["type"]) == "VARCHAR"
            assert column["comment"] == "Possibly sensitive: a person's name (issue #450)"
            assert not [i for i in inspect(engine).get_indexes("instruments") if "lab_manager" in i["column_names"]]
            with engine.begin() as conn:
                assert conn.execute(text("SELECT lab_manager FROM instruments")).scalar_one() is None
                conn.execute(text("UPDATE instruments SET lab_manager = 'Dana Example'"))
            _alembic(url, "downgrade", BEFORE)
            assert "lab_manager" not in _columns(engine)
            with engine.connect() as conn:
                row = conn.execute(text("SELECT id, name, serial_number FROM instruments")).one()
            assert (row.id, row.name, row.serial_number) == (instrument_id, "Sorter A", "SN-TEST-0001")
        _alembic(url, "upgrade", "head")
        assert "lab_manager" in _columns(engine)
        # The models match the migrations.
        _alembic(url, "check")
    finally:
        if engine is not None:
            engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
