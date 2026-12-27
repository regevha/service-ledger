"""The lab manager lives on the instrument (docs/features/lab-manager, AC-03 to AC-11).

Every report shows its instrument's current lab manager under the old wire name `technician_name`: the list
row, the report, the instrument model's report list, the duplicates list, the CSV export and the PDF. The
`technician` filter (reports list, export, analytics, saved filters, search questions) matches the
instrument's value. Nothing is stored per report, and the value is never sent to a model. Invented names only.
"""
from __future__ import annotations

import csv
import io
import json
import uuid
from types import SimpleNamespace

from pypdf import PdfReader

from app import models
from app.services import classification, claude_client

NAME = "Dana Example"
OTHER = "Sam Sample"


def _report(db, *, model="LSRFortessa", status=models.ReportStatus.in_review, instrument=True) -> models.Report:
    """A report with the seeded repair template, on the seeded instrument of `model` (or on none)."""
    template = (
        db.query(models.ReportTemplate)
        .filter(models.ReportTemplate.report_type == models.ReportType.repair)
        .filter((models.ReportTemplate.model == model) | (models.ReportTemplate.model.is_(None)))
        .first()
    )
    inst = db.query(models.Instrument).filter(models.Instrument.model == model).one() if instrument else None
    report = models.Report(
        instrument_id=inst.id if inst else None,
        template_id=template.id,
        status=status,
        extracted_fields={"fault_description": "pump noise"},
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return report


def _set_lab_manager(client, instrument_id, value):
    res = client.patch(f"/instruments/{instrument_id}", json={"lab_manager": value})
    assert res.status_code == 200, res.text
    return res.json()


def _csv_rows(client, **params) -> list[dict]:
    res = client.get("/reports/export", params=params)
    assert res.status_code == 200
    return list(csv.DictReader(io.StringIO(res.text)))


def _pdf_text(client, report_id) -> str:
    res = client.get(f"/reports/{report_id}/pdf")
    assert res.status_code == 200
    return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(res.content)).pages)


def _shown(client, report: models.Report) -> dict:
    """What each place shows for this report's lab manager."""
    rid = str(report.id)
    listed = {r["id"]: r for r in client.get("/reports").json()}
    csv_rows = {r["id"]: r for r in _csv_rows(client)}
    return {
        "report": client.get(f"/reports/{rid}").json()["technician_name"],
        "list": listed[rid]["technician_name"],
        "item": client.get(f"/reports/{rid}/item").json()["technician_name"],
        "csv": csv_rows[rid]["technician_name"],
    }


# ---------- AC-03, AC-04, AC-05: every place shows the instrument's current value ----------


def test_every_report_of_an_instrument_shows_its_current_lab_manager(client, seeded):
    draft = _report(seeded, status=models.ReportStatus.draft)
    finalized = _report(seeded, status=models.ReportStatus.finalized)
    _set_lab_manager(client, draft.instrument_id, f"  {NAME} ")

    for report in (draft, finalized):
        assert _shown(client, report) == {"report": NAME, "list": NAME, "item": NAME, "csv": NAME}
        assert NAME in _pdf_text(client, report.id)

    # The instrument model's report list reads the same value.
    model_id = seeded.get(models.Instrument, draft.instrument_id).model_id
    detail = client.get(f"/instrument-models/{model_id}").json()
    by_id = {r["id"]: r for r in detail["reports"]}
    assert by_id[str(draft.id)]["technician_name"] == NAME
    assert by_id[str(finalized.id)]["technician_name"] == NAME

    # AC-04: a change shows at once everywhere, with no other step.
    _set_lab_manager(client, draft.instrument_id, OTHER)
    assert _shown(client, finalized) == {"report": OTHER, "list": OTHER, "item": OTHER, "csv": OTHER}
    assert OTHER in _pdf_text(client, finalized.id) and NAME not in _pdf_text(client, finalized.id)

    # AC-05: cleared, it shows none (empty CSV cell, a dash in the PDF).
    _set_lab_manager(client, draft.instrument_id, "")
    assert _shown(client, finalized) == {"report": None, "list": None, "item": None, "csv": ""}
    text = _pdf_text(client, finalized.id)
    assert OTHER not in text and "—" in text


def test_another_instruments_lab_manager_is_not_shown(client, seeded):
    mine = _report(seeded, model="LSRFortessa")
    other = _report(seeded, model="FACSAria III")
    _set_lab_manager(client, other.instrument_id, OTHER)
    assert _shown(client, mine) == {"report": None, "list": None, "item": None, "csv": ""}
    assert _shown(client, other)["report"] == OTHER


def test_a_report_with_no_instrument_shows_none(client, seeded):
    for inst in seeded.query(models.Instrument).all():
        inst.lab_manager = NAME
    seeded.commit()
    bare = client.post("/reports", json={}).json()
    assert bare["technician_name"] is None
    assert client.get(f"/reports/{bare['id']}").json()["technician_name"] is None
    assert client.get(f"/reports/{bare['id']}/item").json()["technician_name"] is None
    assert {r["id"]: r for r in _csv_rows(client)}[bare["id"]]["technician_name"] == ""
    # Nor does the lab manager filter ever find it.
    assert bare["id"] not in [r["id"] for r in client.get("/reports", params={"technician": "dana"}).json()]


def test_the_duplicates_list_shows_the_instruments_lab_manager(client, seeded):
    first = _report(seeded, status=models.ReportStatus.finalized)
    second = _report(seeded, status=models.ReportStatus.finalized)
    for report in (first, second):
        seeded.add(models.Attachment(report_id=report.id, file_path=f"/nonexistent/{uuid.uuid4()}.pdf",
                                     file_type="application/pdf", work_order_number="91000077"))
    seeded.commit()
    _set_lab_manager(client, first.instrument_id, NAME)
    found = client.get(f"/reports/{second.id}/duplicates").json()
    assert [d["id"] for d in found] == [str(first.id)]
    assert found[0]["technician_name"] == NAME


def test_the_csv_formula_guard_still_covers_the_lab_manager(client, seeded):
    report = _report(seeded)
    _set_lab_manager(client, report.instrument_id, '=HYPERLINK("x")')
    assert {r["id"]: r for r in _csv_rows(client)}[str(report.id)]["technician_name"] == "'" + '=HYPERLINK("x")'


# ---------- AC-06: nothing is stored per report ----------


def test_post_reports_ignores_a_technician_name(client):
    res = client.post("/reports", json={"technician_name": NAME})
    assert res.status_code == 201
    assert res.json()["technician_name"] is None
    assert client.get(f"/reports/{res.json()['id']}").json()["technician_name"] is None


def test_fields_patch_ignores_a_technician_name_and_shows_the_instruments(client, seeded):
    report = _report(seeded)
    _set_lab_manager(client, report.instrument_id, NAME)
    res = client.patch(f"/reports/{report.id}/fields", json={"technician_name": OTHER, "service_actions": "Cleaned"})
    assert res.status_code == 200
    assert res.json()["technician_name"] == NAME
    assert res.json()["service_actions"] == "Cleaned"
    assert seeded.get(models.Instrument, report.instrument_id).lab_manager == NAME
    assert OTHER not in json.dumps(client.get(f"/reports/{report.id}").json())


def test_a_finalized_report_still_refuses_a_technician_name(client, seeded):
    report = _report(seeded, status=models.ReportStatus.finalized)
    assert client.patch(f"/reports/{report.id}/fields", json={"technician_name": OTHER}).status_code == 409


# ---------- AC-07, AC-08, AC-09: the filter matches the instrument's value ----------


def test_the_filter_matches_the_instruments_lab_manager_in_the_list_export_and_analytics(client, seeded):
    fort = _report(seeded, model="LSRFortessa", status=models.ReportStatus.finalized)
    aria = _report(seeded, model="FACSAria III", status=models.ReportStatus.finalized)
    _report(seeded, status=models.ReportStatus.finalized, instrument=False)
    _set_lab_manager(client, fort.instrument_id, NAME)
    _set_lab_manager(client, aria.instrument_id, OTHER)

    for text in ("example", "  DANA ex  ", "Dana Example"):
        res = client.get("/reports", params={"technician": text})
        assert [r["id"] for r in res.json()] == [str(fort.id)], text
        assert res.headers["X-Total-Count"] == "1"
        assert [r["id"] for r in _csv_rows(client, technician=text)] == [str(fort.id)]
    assert client.get("/reports", params={"technician": "nobody"}).json() == []
    # Blank means no filter.
    assert len(client.get("/reports", params={"technician": "   "}).json()) == 3

    # Analytics goes through the same filter (finalized reports by default).
    seeded.get(models.Report, fort.id).extracted_fields = {"labor_hours": 2}
    seeded.get(models.Report, aria.id).extracted_fields = {"labor_hours": 3}
    seeded.commit()
    assert client.get("/analytics/fleet", params={"technician": "sample"}).json()["total_labor_hours"] == 3.0


def test_a_saved_filter_with_the_technician_key_matches_the_instruments_value(client, seeded):
    fort = _report(seeded, model="LSRFortessa")
    _report(seeded, model="FACSAria III")
    _set_lab_manager(client, fort.instrument_id, NAME)
    saved = client.post("/saved-report-filters", json={"name": "By lab manager", "filters": {"technician": "dana"}})
    assert saved.status_code == 201, saved.text
    filters = saved.json()["filters"]
    assert filters == {"technician": "dana"}  # stored as it was given
    assert [r["id"] for r in client.get("/reports", params=filters).json()] == [str(fort.id)]


def test_a_search_question_naming_a_person_matches_the_instruments_value(client, seeded):
    fort = _report(seeded, model="LSRFortessa")
    _report(seeded, model="FACSAria III")
    _set_lab_manager(client, fort.instrument_id, NAME)
    parsed = client.post("/reports/parse-search", json={"text": "reports by Dana"}).json()
    assert parsed["filters"].get("technician") == "dana"
    assert any(p["label"].startswith("Lab manager") for p in parsed["understood"])
    assert [r["id"] for r in client.get("/reports", params=parsed["filters"]).json()] == [str(fort.id)]


# ---------- AC-10, AC-11: reading a document and the models ----------


def test_a_report_read_from_a_document_shows_only_its_instruments_lab_manager(client, run_worker, seeded):
    for inst in seeded.query(models.Instrument).all():
        inst.lab_manager = f"{NAME} {inst.serial_number}"
    seeded.commit()
    before = {i.id: i.lab_manager for i in seeded.query(models.Instrument).all()}

    report = client.post("/reports", json={}).json()
    att = client.post(
        f"/reports/{report['id']}/attachments",
        files={"file": ("aria_pm_2026.pdf", b"%PDF-1.4 fake pm scan", "application/pdf")},
    ).json()
    client.post(f"/attachments/{att['id']}/classify")
    run_worker()
    assert client.post(f"/attachments/{att['id']}/extract").status_code == 202
    run_worker()

    read = client.get(f"/reports/{report['id']}").json()
    assert read["status"] == "extracted"
    instrument = seeded.get(models.Instrument, uuid.UUID(read["instrument_id"]))
    seeded.refresh(instrument)
    assert read["technician_name"] == f"{NAME} {instrument.serial_number}"
    # Reading changed no instrument's lab manager.
    seeded.expire_all()
    assert {i.id: i.lab_manager for i in seeded.query(models.Instrument).all()} == before


class _FakeMessages:
    def __init__(self):
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", input={
            "instrument_model": "LSRFortessa", "instrument_confidence": 0.95,
            "report_type": "repair", "report_type_confidence": 0.92,
        })])


def test_the_lab_manager_is_not_in_the_reading_prompt(client, run_worker, seeded, monkeypatch):
    for inst in seeded.query(models.Instrument).all():
        inst.lab_manager = NAME
    seeded.commit()
    monkeypatch.setattr(classification.settings, "use_live_claude", True)
    monkeypatch.setattr(claude_client.settings, "view_prompts", True)
    fake = SimpleNamespace(messages=_FakeMessages())
    monkeypatch.setattr(classification, "_get_client", lambda: fake)

    report = client.post("/reports", json={}).json()
    att = client.post(
        f"/reports/{report['id']}/attachments",
        files={"file": ("scan.pdf", b"%PDF-1.4 fake", "application/pdf")},
    ).json()
    job_id = client.post(f"/attachments/{att['id']}/classify").json()["id"]
    run_worker()
    job = client.get(f"/extraction-jobs/{job_id}").json()
    assert job["status"] == "awaiting_approval"
    assert NAME not in json.dumps(job["prompt_preview"])

    assert client.post(f"/extraction-jobs/{job_id}/approve").status_code == 200
    run_worker()
    assert len(fake.messages.calls) == 1
    assert NAME not in json.dumps(fake.messages.calls[0], default=str)
