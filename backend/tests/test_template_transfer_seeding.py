"""Startup seeding is insert-only, so SEED_ON_STARTUP never undoes an import."""
from __future__ import annotations

from app import models
from app.main import run_startup_seeds
from app.services.instrument_types import DEFAULT_TYPE_KEY, ensure_default_types
from app.services.manufacturers import ensure_default_makers
from tests.conftest import TestSessionLocal
from tests.test_template_transfer_items import (
    bundle,
    do_import,
    kind,
    maker,
    model,
    snapshot_tables,
    tpl,
)

URL = "/report-templates/transfer"


def test_startup_seed_keeps_imported_flow_cytometer_template_and_does_not_delete_it(client):
    seeded_fields = [{"name": "Imported field", "type": "text"}]
    data = bundle(
        [
            {**tpl(DEFAULT_TYPE_KEY, None), "fields": seeded_fields},  # replaces a seeded row
            tpl(DEFAULT_TYPE_KEY, "Imported Only 1"),  # a row the seed list does not know
            tpl("syn_seed", "Zeta 100"),
        ],
        [kind("syn_seed")], [maker()], [model(instrument_type="syn_seed")],
    )
    preview = client.post(f"{URL}/preview", json=data).json()
    assert preview["rows"][0]["action"] == "update"
    assert do_import(client, data, [0, 1, 2]).status_code == 200
    before = snapshot_tables()
    with TestSessionLocal() as db:
        fields_before = {t.id: t.field_schema for t in db.query(models.ReportTemplate)}
        run_startup_seeds(db, True)
        run_startup_seeds(db, True)
        after = {t.id: t.field_schema for t in db.query(models.ReportTemplate)}
    assert snapshot_tables() == before
    assert after == fields_before
    generic = next(t for t in after if t in fields_before and fields_before[t]["fields"][0]["name"] == "Imported field")
    assert [f["name"] for f in after[generic]["fields"]] == ["Imported field"]


def test_ensure_default_types_and_makers_keep_replaced_values(client):
    with TestSessionLocal() as db:
        db.query(models.InstrumentType).filter_by(key=DEFAULT_TYPE_KEY).one().display_name = "Replaced name"
        bd = db.query(models.Manufacturer).filter_by(name="BD").one()
        bd.aliases = ["Becton Dickinson", "Custom alias"]
        db.commit()
        ensure_default_types(db)
        ensure_default_makers(db)
        db.expire_all()
        assert db.query(models.InstrumentType).filter_by(key=DEFAULT_TYPE_KEY).one().display_name == "Replaced name"
        bd = db.query(models.Manufacturer).filter_by(name="BD").one()
        assert bd.name == "BD" and "Custom alias" in bd.aliases
