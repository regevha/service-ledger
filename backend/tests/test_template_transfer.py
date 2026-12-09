from app.models import DEFAULT_INSTRUMENT_TYPE_KEY


def definition(model, name="Voltage"):
    return {
        "instrument_type": DEFAULT_INSTRUMENT_TYPE_KEY,
        "model": model,
        "report_type": "repair",
        "fields": [{"name": name, "type": "number", "unit": "V"}],
    }


def bundle(*templates):
    return {"format": "service-ledger-report-templates", "version": 1, "templates": list(templates)}


def test_template_export_and_import_preserve_identity(client):
    url = "/report-templates"
    count = len(client.get(f"{url}/all").json())
    client.post("/instrument-types", json={"display_name": "Synthetic transfer type"})
    original = client.post(url, json=definition("Synthetic A")).json()
    assert "id" in original
    other = client.post(url, json=definition("Synthetic B")).json()
    selected_export = client.post(f"{url}/transfer/export", json={"ids": [original["id"]]})
    assert selected_export.status_code == 200
    exported = selected_export.json()
    assert exported["version"] == 2
    assert len(exported["templates"]) == 1
    assert "id" not in exported["templates"][0]
    assert len(client.post(f"{url}/transfer/export", json={}).json()["templates"]) == count + 2
    assert client.post(f"{url}/transfer/export", json={"ids": ["10000000-0000-0000-0000-000000000000"]}).status_code == 404

    incoming = bundle(definition("Synthetic A", "Updated voltage"), {**definition(None), "instrument_type": "synthetic_transfer_type"}, definition("Synthetic B"))
    preview = client.post(f"{url}/transfer/preview", json=incoming).json()
    assert [entry["action"] for entry in preview["rows"]] == ["update", "create", "unchanged"]
    assert preview["rows"][0]["before_fields"][0]["name"] == "Voltage"
    assert client.get(f"{url}/{original['id']}").json() == original
    result = client.post(f"{url}/transfer/import", json={
        "bundle": incoming, "revision": preview["revision"], "selected": [0, 1, 2]
    })
    assert (result.json()["created"], result.json()["updated"]) == (1, 1)
    updated = client.get(f"{url}/{original['id']}").json()
    assert updated["field_schema"]["fields"][0]["name"] == "Updated voltage"
    assert client.get(f"{url}/{other['id']}").json() == other
    assert client.post(f"{url}/transfer/import", json={
        "bundle": incoming, "revision": preview["revision"], "selected": [0, 1]
    }).status_code == 409


def test_import_rejects_bad_versions_duplicate_keys_and_unknown_types(client):
    url = "/report-templates/transfer/preview"
    before = client.get("/report-templates/all").json()
    item = definition(None)
    assert client.post(url, json={**bundle(item), "version": 3}).status_code == 422
    assert client.post(url, json=bundle(item, item)).status_code == 422
    assert client.post(url, json=bundle({**item, "instrument_type": "unknown-synthetic-type"})).status_code == 422
    assert client.get("/report-templates/all").json() == before


def test_import_can_skip_existing_updates_and_rejects_invalid_selection(client):
    url = "/report-templates"
    count = len(client.get(f"{url}/all").json())
    existing = client.post(url, json=definition("Synthetic A")).json()
    incoming = bundle(definition("Synthetic A", "Other field"), definition("Synthetic C"))
    preview = client.post(f"{url}/transfer/preview", json=incoming).json()
    payload = {"bundle": incoming, "revision": preview["revision"]}
    assert client.post(f"{url}/transfer/import", json={**payload, "selected": [0, 9]}).status_code == 422
    assert len(client.get(f"{url}/all").json()) == count + 1
    result = client.post(f"{url}/transfer/import", json={**payload, "selected": [1]}).json()
    assert (result["created"], result["updated"]) == (1, 0)
    assert client.get(f"{url}/{existing['id']}").json() == existing


def test_import_update_keeps_existing_report_snapshot_and_new_reports_get_new_fields(client):
    url = "/report-templates"

    def import_bundle(payload):
        preview = client.post(f"{url}/transfer/preview", json=payload)
        assert preview.status_code == 200, preview.text
        data = preview.json()
        result = client.post(
            f"{url}/transfer/import",
            json={"bundle": payload, "revision": data["revision"], "selected": [0]},
        )
        assert result.status_code == 200, result.text
        return data["rows"][0]["action"], result.json()["created"], result.json()["updated"]

    instruments = client.get("/instruments").json()
    instrument = next(i for i in instruments if i["instrument_type"] == DEFAULT_INSTRUMENT_TYPE_KEY)
    brand = "Synthetic transfer history"
    initial = definition(brand)
    assert import_bundle(bundle(initial)) == ("create", 1, 0)
    template = next(t for t in client.get(f"{url}/all").json() if t["model"] == brand)

    def create_report():
        created = client.post("/reports", json={})
        assert created.status_code == 201, created.text
        report_id = created.json()["id"]
        applied = client.patch(
            f"/reports/{report_id}/template",
            json={"instrument_id": instrument["id"], "template_id": template["id"]},
        )
        assert applied.status_code == 200, applied.text
        return report_id

    old_id = create_report()
    fields = client.patch(f"/reports/{old_id}/fields", json={"extracted_fields": {"Voltage": 12.5}})
    assert fields.status_code == 200, fields.text

    changed = {**initial, "fields": [{"name": "Voltage", "type": "text"}, {"name": "Notes", "type": "text"}]}
    assert import_bundle(bundle(changed)) == ("update", 0, 1)
    new_id = create_report()

    old = client.get(f"/reports/{old_id}").json()
    new = client.get(f"/reports/{new_id}").json()
    assert old["template_id"] == new["template_id"] == template["id"]
    assert old["applied_template"]["field_schema"]["fields"][0]["type"] == "number"
    assert old["applied_template"]["field_schema"]["fields"][0]["unit"] == "V"
    assert old["extracted_fields"] == {"Voltage": 12.5}
    assert [f["name"] for f in new["applied_template"]["field_schema"]["fields"]] == ["Voltage", "Notes"]
    assert new["applied_template"]["field_schema"]["fields"][0]["type"] == "text"
    exported = client.post(f"{url}/transfer/export", json={"ids": [template["id"]]}).json()
    assert exported["templates"][0]["fields"][0]["type"] == "text"
    assert "applied_template" not in exported["templates"][0]
