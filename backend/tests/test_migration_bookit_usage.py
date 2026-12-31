"""Migration 0034_bookit_usage (SL-236, AC-04, AC-05, AC-09): upgrade, downgrade, upgrade on an isolated database,
then alembic check. Existing instruments keep every value and get no BookitLab asset ID."""
import os
import subprocess
import sys
import uuid
from pathlib import Path
from urllib.parse import urlencode

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

BACKEND = Path(__file__).resolve().parents[1]
BEFORE, AFTER = "0033_inferred_by_model", "0034_bookit_usage"
TABLE = "bookit_reservations"


def _alembic(url, *args):
    result = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND,
                            env={**os.environ, "DATABASE_URL": url}, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def _columns(engine, table="instruments") -> dict:
    return {c["name"]: c for c in inspect(engine).get_columns(table)}


def _check_upgraded(engine):
    insp = inspect(engine)
    column = _columns(engine)["bookit_asset_id"]
    assert column["nullable"] is True and column["default"] is None
    assert str(column["type"]) == "VARCHAR(64)"
    assert {u["name"]: u["column_names"] for u in insp.get_unique_constraints("instruments")}[
        "uq_instruments_bookit_asset_id"] == ["bookit_asset_id"]

    assert set(_columns(engine, TABLE)) == {
        "id", "bookit_id", "asset_id", "instrument_id", "equipment_id", "instrument_name", "service_group",
        "service_group_id", "start_at", "end_at", "record_date", "status", "cancelled_before", "usage_count",
        "duration_hours", "last_modified_at", "created_at", "updated_at",
    }
    for name in ("start_at", "end_at", "record_date", "last_modified_at"):
        assert str(_columns(engine, TABLE)[name]["type"]) == "TIMESTAMP"  # without time zone (D-8)
    assert {u["name"] for u in insp.get_unique_constraints(TABLE)} == {"uq_bookit_reservations_bookit_id"}
    assert {c["name"] for c in insp.get_check_constraints(TABLE)} == {
        "ck_bookit_reservations_end_after_start", "ck_bookit_reservations_duration_not_negative"}
    # The unique constraint brings its own index; the other two are the ones the queries use.
    assert {i["name"]: i["column_names"] for i in insp.get_indexes(TABLE)} == {
        "uq_bookit_reservations_bookit_id": ["bookit_id"],
        "ix_bookit_reservations_asset_id": ["asset_id"],
        "ix_bookit_reservations_instrument_start": ["instrument_id", "start_at"],
    }
    [fk] = insp.get_foreign_keys(TABLE)
    assert fk["referred_table"] == "instruments" and fk["constrained_columns"] == ["instrument_id"]
    assert fk["options"].get("ondelete") == "SET NULL"
    with engine.connect() as conn:
        assert conn.execute(text(f"SELECT count(*) FROM {TABLE}")).scalar_one() == 0


def test_bookit_usage_migration_round_trip():
    base = make_url(os.environ["DATABASE_URL"])
    name = f"sl_bookit_{uuid.uuid4().hex[:8]}"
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
        # Existing instruments survive both directions unchanged and get no asset ID.
        ids = [uuid.uuid4(), uuid.uuid4()]
        with engine.begin() as conn:
            for n, instrument_id in enumerate(ids, 1):
                conn.execute(text("INSERT INTO instruments (id, name, instrument_type, model, serial_number, status, "
                                  "distributor, lab_manager) VALUES (:id, :name, 'flow_cytometer', 'Model X', :serial, "
                                  "'active', 'Invented Distribution', 'Invented Manager')"),
                             {"id": instrument_id, "name": f"Sorter {n}", "serial": f"TST-M{n:03d}"})
            before = conn.execute(text("SELECT * FROM instruments ORDER BY serial_number")).mappings().all()
        assert "bookit_asset_id" not in _columns(engine)
        assert TABLE not in inspect(engine).get_table_names()
        for _ in range(2):
            _alembic(url, "upgrade", AFTER)
            _check_upgraded(engine)
            with engine.begin() as conn:
                rows = conn.execute(text("SELECT * FROM instruments ORDER BY serial_number")).mappings().all()
                assert [r["bookit_asset_id"] for r in rows] == [None, None]
                assert [{k: v for k, v in r.items() if k != "bookit_asset_id"} for r in rows] == [dict(r) for r in before]
                # Data this feature adds, which the downgrade drops.
                conn.execute(text("UPDATE instruments SET bookit_asset_id = 'TST-A001' WHERE id = :id"), {"id": ids[0]})
                conn.execute(text(f"INSERT INTO {TABLE} (id, bookit_id, asset_id, instrument_id, instrument_name, "
                                  "start_at, end_at, status, duration_hours) VALUES (:id, 'TST-B1', 'TST-A001', :i, "
                                  "'Invented Unit', '2026-06-01 09:00', '2026-06-01 11:00', 'Completed', 2)"),
                             {"id": uuid.uuid4(), "i": ids[0]})
            _alembic(url, "downgrade", BEFORE)
            assert "bookit_asset_id" not in _columns(engine)
            assert TABLE not in inspect(engine).get_table_names()
            assert "uq_instruments_bookit_asset_id" not in {
                u["name"] for u in inspect(engine).get_unique_constraints("instruments")}
            with engine.connect() as conn:
                after = conn.execute(text("SELECT * FROM instruments ORDER BY serial_number")).mappings().all()
            assert [dict(r) for r in after] == [dict(r) for r in before]
        _alembic(url, "upgrade", "head")
        _check_upgraded(engine)
        # The models match the migrations.
        _alembic(url, "check")
    finally:
        if engine is not None:
            engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
