"""Template bundles version 2: instrument types, makers and models travel with the templates.
All names are invented."""
from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import HTTPException, Request
from sqlalchemy.exc import IntegrityError

from app import models
from app.routers import report_templates
from tests.conftest import TestSessionLocal

URL = "/report-templates/transfer"


def tpl(instrument_type, model=None, field="Voltage", report_type="repair"):
    return {
        "instrument_type": instrument_type, "model": model, "report_type": report_type,
        "fields": [{"name": field, "type": "number", "unit": "V"}],
    }


def bundle(templates, types=(), makers=(), model_records=(), version=2):
    return {
        "format": "service-ledger-report-templates", "version": version,
        "instrument_types": list(types), "manufacturers": list(makers), "models": list(model_records),
        "templates": list(templates),
    }


def kind(key="syn_scope", name="Synthetic scope"):
    return {"key": key, "display_name": name}


def maker(name="Acme Optics", aliases=()):
    return {"name": name, "aliases": list(aliases)}


def model(name="Zeta 100", instrument_type="syn_scope", manufacturer="Acme Optics", interval=12):
    return {"name": name, "instrument_type": instrument_type, "manufacturer": manufacturer, "service_interval_months": interval}


def full_bundle():
    return bundle([tpl("syn_scope", "Zeta 100")], [kind()], [maker("Acme Optics", ["Acme"])], [model()])


def preview(client, data):
    response = client.post(f"{URL}/preview", json=data)
    assert response.status_code == 200, response.text
    return response.json()


def do_import(client, data, selected=(0,), choices=None, revision=None):
    payload = {"bundle": data, "revision": revision or preview(client, data)["revision"], "selected": list(selected)}
    if choices is not None:
        payload["choices"] = choices
    return client.post(f"{URL}/import", json=payload)


def states(plan):
    return {k: {i["key"]: i["state"] for i in plan["items"][k]} for k in ("types", "manufacturers", "models")}


def snapshot_tables():
    with TestSessionLocal() as db:
        return (
            sorted((t.key, t.display_name) for t in db.query(models.InstrumentType)),
            sorted((m.name, tuple(m.aliases)) for m in db.query(models.Manufacturer)),
            sorted((m.name, m.instrument_type, m.manufacturer, m.service_interval_months) for m in db.query(models.InstrumentModel)),
            sorted(((t.instrument_type, t.report_type.value, t.model or "") for t in db.query(models.ReportTemplate))),
        )


def seed_existing(client, display="Synthetic scope", makers_=("Acme Optics", ["Acme"]), interval=12, manufacturer="Acme Optics"):
    assert client.post("/instrument-types", json={"display_name": display}).status_code == 201
    if makers_:
        assert client.post("/manufacturers", json={"name": makers_[0], "aliases": makers_[1]}).status_code == 201
    created = client.post("/instrument-models", json={
        "name": "Zeta 100", "instrument_type": "synthetic_scope", "manufacturer": manufacturer,
        "service_interval_months": interval, "notes": "private note",
    })
    assert created.status_code == 201, created.text


def test_export_includes_only_referenced_type_maker_model(client):
    do_import(client, full_bundle(), [0]).raise_for_status()
    client.post("/instrument-types", json={"display_name": "Unrelated kind"})
    client.post("/manufacturers", json={"name": "Unrelated Maker", "aliases": []})
    client.post("/instrument-models", json={"name": "Unrelated 1", "instrument_type": "unrelated_kind"})
    mine = next(t for t in client.get("/report-templates/all").json() if t["model"] == "Zeta 100")
    exported = client.post(f"{URL}/export", json={"ids": [mine["id"]]}).json()
    assert exported["version"] == 2
    assert exported["instrument_types"] == [kind()]
    assert exported["manufacturers"] == [maker("Acme Optics", ["Acme"])]
    assert exported["models"] == [model()]
    assert len(exported["templates"]) == 1


def test_export_has_no_ids_serials_instruments_notes(client):
    seed_existing(client)
    client.post("/report-templates", json=tpl("synthetic_scope", "Zeta 100"))
    text = client.post(f"{URL}/export", json={}).text
    for word in ("serial", "private note", '"id"', '"instruments"'):
        assert word not in text
    exported = client.post(f"{URL}/export", json={}).json()
    assert set(exported) == {"format", "version", "instrument_types", "manufacturers", "models", "templates"}
    assert set(exported["models"][0]) == {"name", "instrument_type", "manufacturer", "service_interval_months"}


def test_v1_file_still_imports_with_existing_types(client):
    data = bundle([tpl("flow_cytometer", "Synthetic V1")], version=1)
    del data["instrument_types"], data["manufacturers"], data["models"]
    plan = preview(client, data)
    assert plan["items"] == {"types": [], "manufacturers": [], "models": []}
    assert do_import(client, data).json()["created"] == 1


def test_rejects_version_3_unknown_keys_duplicates_missing_references_oversize(client):
    before = snapshot_tables()
    url = f"{URL}/preview"
    ok = full_bundle()
    assert client.post(url, json={**ok, "version": 3}).status_code == 422
    assert "newer ServiceLedger" in client.post(url, json={**ok, "version": 3}).text
    assert client.post(url, json={**ok, "instruments": []}).status_code == 422
    assert client.post(url, json={**ok, "models": [{**model(), "serial_number": "X1"}]}).status_code == 422
    assert client.post(url, json={**ok, "instrument_types": [kind(), kind()]}).status_code == 422
    assert client.post(url, json={**ok, "manufacturers": [maker(), maker("ACME  optics")]}).status_code == 422
    assert client.post(url, json={**ok, "manufacturers": [maker("A"), maker("B", ["a"])]}).status_code == 422
    assert client.post(url, json={**ok, "models": [model(), model()]}).status_code == 422
    assert client.post(url, json={**ok, "instrument_types": []}).status_code == 422  # type missing everywhere
    assert client.post(url, json={**ok, "manufacturers": []}).status_code == 422  # maker missing everywhere
    assert client.post(url, json={**ok, "models": [model(instrument_type="nowhere")]}).status_code == 422
    assert client.post(url, json={**ok, "instrument_types": [kind(key="Bad Key")]}).status_code == 422
    assert client.post(url, json={**ok, "models": [model(interval=601)]}).status_code == 422
    assert client.post(url, json={**ok, "manufacturers": [maker(aliases=[str(i) for i in range(51)])]}).status_code == 422
    assert client.post(url, json={**ok, "manufacturers": [maker("x" * 201)]}).status_code == 422
    assert client.post(url, json={**ok, "instrument_types": [kind(key=f"k{i}") for i in range(201)]}).status_code == 422
    assert client.post(url, json={**ok, "models": [model(name=f"m{i}") for i in range(2001)]}).status_code == 422
    huge = client.post(url, content=b" " * (5 * 1024 * 1024 + 10), headers={"content-type": "application/json"})
    assert huge.status_code == 413
    assert client.post(f"{URL}/import", content=b" " * (5 * 1024 * 1024 + 10),
                       headers={"content-type": "application/json"}).status_code == 413
    assert snapshot_tables() == before


def test_preview_states_new_same_different_blocked_for_type_maker_model(client):
    plan = preview(client, full_bundle())
    assert states(plan) == {"types": {"syn_scope": "new"}, "manufacturers": {"Acme Optics": "new"}, "models": {"Zeta 100": "new"}}
    assert [r["kind"] + ":" + r["key"] for r in plan["rows"][0]["needs"]] == [
        "type:syn_scope", "model:Zeta 100", "manufacturer:Acme Optics"]
    assert plan["items"]["types"][0]["used_by"] == [0]
    assert do_import(client, full_bundle()).status_code == 200
    assert states(preview(client, full_bundle())) == {
        "types": {"syn_scope": "same"}, "manufacturers": {"Acme Optics": "same"}, "models": {"Zeta 100": "same"}}
    changed = bundle(
        [tpl("syn_scope", "Zeta 100")], [kind(name="Renamed scope")], [maker("Acme Optics", ["Acme", "AO"])],
        [model(interval=24)],
    )
    plan = preview(client, changed)
    assert states(plan) == {
        "types": {"syn_scope": "different"}, "manufacturers": {"Acme Optics": "different"}, "models": {"Zeta 100": "different"}}
    assert plan["items"]["types"][0]["before"] == {"display_name": "Synthetic scope"}
    other_type = bundle([tpl("flow_cytometer", "Zeta 100")], [], [], [model(instrument_type="flow_cytometer")])
    plan = preview(client, other_type)
    assert plan["items"]["models"][0]["state"] == "blocked"
    assert plan["rows"][0]["blocked_by"] == [{"kind": "model", "key": "Zeta 100"}]
    clash = bundle([tpl("syn_scope")], [kind()], [maker("Other Name", ["Acme"])])
    assert states(preview(client, clash))["manufacturers"] == {"Other Name": "blocked"}


def test_maker_matched_by_alias_is_same_or_different_not_new(client):
    client.post("/manufacturers", json={"name": "Acme Optics", "aliases": ["Acme Co"]})
    data = bundle([tpl("flow_cytometer", "M1")], [], [maker("acme-co")], [model("M1", "flow_cytometer", "acme-co", None)])
    plan = preview(client, data)
    assert plan["items"]["manufacturers"][0]["state"] == "different"
    assert plan["items"]["models"][0]["incoming"]["manufacturer"] == "Acme Optics"
    same_spelling = bundle([tpl("flow_cytometer", "M1")], [], [maker("ACME optics", ["Acme Co"])], [model("M1", "flow_cytometer", "ACME optics", None)])
    assert preview(client, same_spelling)["items"]["manufacturers"][0]["state"] == "same"


def test_default_reuse_leaves_existing_rows_untouched(client):
    seed_existing(client, manufacturer="Acme Optics")
    data = bundle(
        [tpl("synthetic_scope", "Zeta 100")], [kind("synthetic_scope", "Renamed scope")],
        [maker("Acme Optics", ["Acme", "AO"])], [model(instrument_type="synthetic_scope", interval=24)],
    )
    before = snapshot_tables()
    result = do_import(client, data).json()
    assert (result["created"], result["replaced"]) == (1, 0)
    after = snapshot_tables()
    assert after[:3] == before[:3]
    assert len(after[3]) == len(before[3]) + 1


def _different(client):
    seed_existing(client)
    return bundle(
        [tpl("synthetic_scope", "Zeta 100")], [kind("synthetic_scope", "Renamed scope")],
        [maker("Acme Optics", ["Acme", "AO"])], [model(instrument_type="synthetic_scope", interval=24)],
    )


def test_replace_type_display_name(client):
    data = _different(client)
    assert do_import(client, data, choices={"types": {"synthetic_scope": "replace"}}).json()["replaced"] == 1
    assert ("synthetic_scope", "Renamed scope") in snapshot_tables()[0]


def test_replace_maker_adds_aliases(client):
    data = _different(client)
    do_import(client, data, choices={"manufacturers": {"Acme Optics": "replace"}}).raise_for_status()
    assert ("Acme Optics", ("Acme", "AO")) in snapshot_tables()[1]


def test_replace_model_manufacturer_and_interval(client):
    seed_existing(client)
    client.post("/manufacturers", json={"name": "Beta Works", "aliases": []})
    with TestSessionLocal() as db:
        db.add(models.Instrument(name="Synthetic unit", model="Zeta 100", manufacturer="Acme Optics",
                                 instrument_type="synthetic_scope", serial_number="SYN-0001"))
        db.commit()
    data = bundle([tpl("synthetic_scope", "Zeta 100")], [kind("synthetic_scope")], [maker("Beta Works")],
                  [model(instrument_type="synthetic_scope", manufacturer="Beta Works", interval=36)])
    plan = preview(client, data)
    assert plan["items"]["models"][0]["state"] == "different"
    do_import(client, data, choices={"models": {"Zeta 100": "replace"}}).raise_for_status()
    with TestSessionLocal() as db:
        record = db.query(models.InstrumentModel).filter_by(name="Zeta 100").one()
        unit = db.query(models.Instrument).filter_by(name="Synthetic unit").one()
        assert (record.manufacturer, record.service_interval_months) == ("Beta Works", 36)
        assert record.manufacturer_record.name == "Beta Works"
        assert unit.manufacturer == "Beta Works" and unit.serial_number == "SYN-0001"
        assert record.instrument_type == "synthetic_scope"


def test_replace_model_with_other_type_is_blocked(client):
    seed_existing(client)
    data = bundle([tpl("flow_cytometer", "Zeta 100")], [], [], [model(instrument_type="flow_cytometer", manufacturer=None)])
    before = snapshot_tables()
    response = do_import(client, data, choices={"models": {"Zeta 100": "replace"}})
    assert response.status_code == 422
    assert do_import(client, data).status_code == 422  # the template that needs it cannot be selected
    assert snapshot_tables() == before


def test_choices_for_unneeded_new_or_same_items_are_422(client):
    # Refused: "replace" on an item that is new, the same or unneeded, an unknown key and an unknown value.
    # An explicit "reuse" on an item that is in the file is accepted and is not checked here.
    data = full_bundle()
    before = snapshot_tables()
    assert do_import(client, data, choices={"types": {"syn_scope": "replace"}}).status_code == 422  # new
    assert do_import(client, data, choices={"types": {"nope": "reuse"}}).status_code == 422  # unknown
    assert do_import(client, data, choices={"types": {"syn_scope": "maybe"}}).status_code == 422
    assert snapshot_tables() == before
    do_import(client, data).raise_for_status()
    assert do_import(client, data, choices={"manufacturers": {"Acme Optics": "replace"}}).status_code == 422  # same
    extra = bundle([tpl("syn_scope", "Zeta 100"), tpl("syn_scope", "Other 1", report_type="preventive_maintenance")],
                   [kind(name="Renamed")], [maker("Acme Optics", ["Acme"])], [model(), model("Other 1")])
    # type is different and needed by template 0, so replace is valid when 0 is selected...
    assert do_import(client, extra, [1], choices={"types": {"syn_scope": "replace"}}).status_code == 200
    # ...but a different, unneeded item is refused: nothing selected needs the maker's replace
    third = bundle([tpl("syn_scope", None, report_type="installation_upgrade")], [kind(name="Renamed again")],
                   [maker("Acme Optics", ["Acme", "AO"])], [])
    assert do_import(client, third, [0], choices={"manufacturers": {"Acme Optics": "replace"}}).status_code == 422


def test_unselected_template_creates_no_dependencies(client):
    data = bundle(
        [tpl("syn_scope", "Zeta 100"), tpl("syn_two", "Other 2")],
        [kind(), kind("syn_two", "Second scope")], [maker(), maker("Second Maker")],
        [model(), model("Other 2", "syn_two", "Second Maker")],
    )
    data["manufacturers"][0] = maker("Acme Optics")
    result = do_import(client, data, [0]).json()
    assert (result["created"], result["types_created"], result["manufacturers_created"], result["models_created"]) == (1, 1, 1, 1)
    tables = snapshot_tables()
    assert "syn_two" not in [t[0] for t in tables[0]]
    assert "Second Maker" not in [m[0] for m in tables[1]]
    assert "Other 2" not in [m[0] for m in tables[2]]


@pytest.mark.parametrize("change", ["type", "maker", "model", "new_clashing_maker"])
def test_stale_revision_409_when_type_or_maker_or_model_changed_after_preview(client, change):
    seed_existing(client)
    data = bundle([tpl("synthetic_scope", "Zeta 100")], [kind("synthetic_scope")], [maker("Acme Optics", ["Acme"])],
                  [model(instrument_type="synthetic_scope")])
    if change == "new_clashing_maker":
        data = bundle([tpl("synthetic_scope", "Zeta 200")], [kind("synthetic_scope")], [maker("Fresh Maker")],
                      [model("Zeta 200", "synthetic_scope", "Fresh Maker")])
    revision = preview(client, data)["revision"]
    with TestSessionLocal() as db:
        if change == "type":
            db.query(models.InstrumentType).filter_by(key="synthetic_scope").one().display_name = "Edited"
        elif change == "maker":
            db.query(models.Manufacturer).filter_by(name="Acme Optics").one().aliases = ["Acme", "Other"]
        elif change == "model":
            db.query(models.InstrumentModel).filter_by(name="Zeta 100").one().service_interval_months = 99
        else:
            db.add(models.Manufacturer(name="Someone Else", aliases=["Fresh Maker"]))
        db.commit()
    before = snapshot_tables()
    response = do_import(client, data, revision=revision)
    assert response.status_code == 409
    assert snapshot_tables() == before


def test_failure_midway_rolls_back_everything(client, monkeypatch):
    data = full_bundle()
    before = snapshot_tables()
    revision = preview(client, data)["revision"]
    from sqlalchemy.orm import Session

    original = Session.flush

    def failing(self, *args, **kwargs):
        if any(isinstance(o, models.ReportTemplate) for o in self.new):
            raise IntegrityError("insert", {}, Exception("injected"))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Session, "flush", failing)
    response = client.post(f"{URL}/import", json={"bundle": data, "revision": revision, "selected": [0]})
    monkeypatch.undo()
    assert response.status_code == 409
    assert snapshot_tables() == before


def test_race_on_the_model_insert_is_409_and_rolls_back(client, monkeypatch):
    data = full_bundle()
    before = snapshot_tables()
    revision = preview(client, data)["revision"]
    from sqlalchemy.orm import Session

    original = Session.flush

    def failing(self, *args, **kwargs):
        if any(isinstance(o, models.InstrumentModel) for o in self.new):
            raise IntegrityError("insert", {}, Exception("injected"))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Session, "flush", failing)
    response = client.post(f"{URL}/import", json={"bundle": data, "revision": revision, "selected": [0]})
    monkeypatch.undo()
    assert response.status_code == 409
    assert snapshot_tables() == before


@pytest.mark.parametrize("step", ["preview", "import"])
def test_oversize_chunked_body_is_413(client, step):
    def body():
        for _ in range(6):
            yield b" " * (1024 * 1024)
        yield b"{}"

    before = snapshot_tables()
    response = client.post(f"{URL}/{step}", content=body(), headers={"content-type": "application/json"})
    assert response.status_code == 413
    assert snapshot_tables() == before


def test_upload_cut_off_midway_is_400(client):
    messages = [{"type": "http.request", "body": b"{", "more_body": True}, {"type": "http.disconnect"}]

    async def receive():
        return messages.pop(0)

    route = next(r for r in report_templates.transfer_router.routes if r.path.endswith("/preview"))
    scope = {"type": "http", "method": "POST", "path": route.path, "headers": [], "query_string": b""}
    with pytest.raises(HTTPException) as caught:
        asyncio.run(route.get_route_handler()(Request(scope, receive)))
    assert caught.value.status_code == 400


def test_chunked_file_under_the_cap_previews_and_imports(client):
    def send(step, payload):
        raw = json.dumps(payload).encode()
        parts = (raw[i:i + 64] for i in range(0, len(raw), 64))
        return client.post(f"{URL}/{step}", content=parts, headers={"content-type": "application/json"})

    previewed = send("preview", full_bundle())
    assert previewed.status_code == 200, previewed.text
    imported = send("import", {"bundle": full_bundle(), "revision": previewed.json()["revision"], "selected": [0]})
    assert imported.status_code == 200, imported.text
    assert imported.json()["created"] == 1


def test_import_twice_is_idempotent(client):
    data = full_bundle()
    first = do_import(client, data).json()
    assert (first["created"], first["types_created"], first["manufacturers_created"], first["models_created"]) == (1, 1, 1, 1)
    plan = preview(client, data)
    assert plan["rows"][0]["action"] == "unchanged"
    assert all(i["state"] == "same" for k in plan["items"].values() for i in k)
    second = do_import(client, data).json()
    assert second == {"created": 0, "updated": 0, "types_created": 0, "manufacturers_created": 0, "models_created": 0, "replaced": 0}


def test_model_import_creates_no_duplicate_maker(client):
    client.post("/manufacturers", json={"name": "Acme Optics", "aliases": ["Acme"]})
    data = bundle([tpl("flow_cytometer", "Zeta 100")], [], [maker("Acme Optics", ["Acme"])],
                  [model(instrument_type="flow_cytometer", manufacturer="acme")])
    do_import(client, data).raise_for_status()
    with TestSessionLocal() as db:
        assert db.query(models.Manufacturer).filter(models.Manufacturer.name.ilike("acme%")).count() == 1
        record = db.query(models.InstrumentModel).filter_by(name="Zeta 100").one()
        assert record.manufacturer == "Acme Optics" and record.manufacturer_record is not None
    # and a model that brings its own new maker links to exactly that one
    fresh = bundle([tpl("flow_cytometer", "Zeta 300")], [], [maker("Gamma Lab", ["GL"])],
                   [model("Zeta 300", "flow_cytometer", "GL")])
    do_import(client, fresh).raise_for_status()
    with TestSessionLocal() as db:
        assert db.query(models.Manufacturer).filter_by(name="Gamma Lab").count() == 1
        assert db.query(models.Manufacturer).filter(models.Manufacturer.name == "GL").count() == 0
        assert db.query(models.InstrumentModel).filter_by(name="Zeta 300").one().manufacturer == "Gamma Lab"
