"""Fleet fault patterns: the vendor summary (GET /instrument-models/{id}/fault-patterns/summary, .pdf, .csv;
services/fault_pattern_summary.py).

The endpoints use the server's date, so reports are dated relative to `date.today()`. Invented models,
makers, institutes, people, addresses, contract numbers and serial numbers only (AC-22).
"""
from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from pypdf import PdfReader
from sqlalchemy import select

from app import models
from app.db import Base
from app.services import claude_client

MODEL = "Invented Model 700"
MAKER = "Invented Maker"
UNI = "Invented University"
OTHER = "Other Invented Institute"
LEFT_OUT = (
    "Left out on purpose: people's names and contact details, email sender details, contract and work-order "
    "numbers, prices, report documents and page images, and links into the app."
)
CSV_HEADER = ["model", "manufacturer", "pattern", "institute", "serial_number", "report_date", "fault_category", "parts", "fault_description", "root_cause"]


def ago(days: int) -> date:
    return date.today() - timedelta(days=days)


def _unit(client, serial, *, institution=None, location=None, name=None, lab_manager=None, model=MODEL):
    body = {"name": name or f"Bench {serial}", "model": model, "serial_number": serial, "manufacturer": MAKER}
    for key, value in (("institution", institution), ("location", location), ("lab_manager", lab_manager)):
        if value:
            body[key] = value
    r = client.post("/instruments", json=body)
    assert r.status_code == 201, r.text
    return uuid.UUID(r.json()["id"])


def _template(client, model=MODEL):
    r = client.post(
        "/report-templates",
        json={"instrument_type": "flow_cytometer", "report_type": "repair", "model": model, "fields": [{"name": "summary", "type": "text"}]},
    )
    assert r.status_code == 201, r.text
    return uuid.UUID(r.json()["id"])


def _report(db, unit, template, days, fields, **columns):
    report = models.Report(
        instrument_id=unit,
        template_id=template,
        status=models.ReportStatus.finalized,
        report_date=ago(days),
        extracted_fields=fields,
        **columns,
    )
    db.add(report)
    db.commit()
    return report.id


def _model_id(client, name=MODEL):
    return next(m for m in client.get("/instrument-models").json() if m["name"] == name)["id"]


def _url(model_id, suffix=""):
    return f"/instrument-models/{model_id}/fault-patterns/summary{suffix}"


def _get(client, model_id, suffix="", **params):
    r = client.get(_url(model_id, suffix), params=params)
    assert r.status_code == 200, r.text
    return r


def _pdf_text(content: bytes) -> str:
    """The PDF's text with every run of whitespace as one space."""
    reader = PdfReader(io.BytesIO(content))
    return " ".join(" ".join(page.extract_text() or "" for page in reader.pages).split())


def _csv(content: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(content.decode("utf-8"))))


def _all_three(client, model_id, **params) -> tuple[dict, str, str]:
    """The preview, the PDF's text and the CSV's text of one summary."""
    preview = _get(client, model_id, **params).json()
    pdf = _pdf_text(_get(client, model_id, ".pdf", **params).content)
    csv_text = _get(client, model_id, ".csv", **params).content.decode("utf-8")
    return preview, pdf, csv_text


# AC-16, AC-17, AC-20: one builder, every value checked against the reports it lists ---------------------


def test_preview_pdf_and_csv_hold_the_values_of_the_listed_reports(client, db_session):
    a = _unit(client, "TST-7001", institution=UNI, location="Invented Room 4")
    b = _unit(client, "TST-7002", institution=UNI)
    t = _template(client)
    _report(db_session, a, t, 50, {
        "fault_category": ["Laser"],
        "components_replaced": [{"part_name": "Laser diode", "part_number": "LD-405", "qty": 1}],
        "fault_description": "Laser power low",
        "root_cause": "Diode aged",
    })
    _report(db_session, b, t, 30, {
        "fault_category": ["Laser", "Optics"],
        "components_replaced": [
            {"part_name": "Laser diode", "part_number": "LD-405", "qty": 2},
            {"part_name": "Filter", "part_number": None, "qty": 1.5},
            "not a row",
        ],
        "fault_description": "No signal",
    })
    _report(db_session, a, t, 10, {"fault_category": ["Laser"], "components_replaced": [], "root_cause": "Fan blocked"})
    model_id = _model_id(client)
    patterns = client.get(f"/instrument-models/{model_id}/fault-patterns").json()["patterns"]
    assert "category:Laser" in [p["key"] for p in patterns]

    preview = _get(client, model_id, pattern="category:Laser").json()  # one institute: pre-picked (AC-23)
    rows = [
        {
            "serial_number": "TST-7001",
            "report_date": ago(50).isoformat(),
            "fault_categories": ["Laser"],
            "parts": [{"part_name": "Laser diode", "part_number": "LD-405", "qty": 1}],
            "fault_description": "Laser power low",
            "root_cause": "Diode aged",
        },
        {
            "serial_number": "TST-7002",
            "report_date": ago(30).isoformat(),
            "fault_categories": ["Laser", "Optics"],
            "parts": [
                {"part_name": "Laser diode", "part_number": "LD-405", "qty": 2},
                {"part_name": "Filter", "part_number": None, "qty": 1.5},
            ],
            "fault_description": "No signal",
            "root_cause": None,
        },
        {
            "serial_number": "TST-7001",
            "report_date": ago(10).isoformat(),
            "fault_categories": ["Laser"],
            "parts": [],
            "fault_description": None,
            "root_cause": "Fan blocked",
        },
    ]
    assert preview == {
        "title": "Fault pattern summary",
        "model_name": MODEL,
        "manufacturer": MAKER,
        "pattern_kind": "fault_category",
        "pattern_label": "Laser",
        "rule": "The same fault category on 2 or more units of this model within 90 days.",
        "institution": UNI,
        "first_date": ago(50).isoformat(),
        "newest_date": ago(10).isoformat(),
        "units_listed": 2,
        "repairs_listed": 3,
        "units_elsewhere": 0,
        "made_on": date.today().isoformat(),
        "rows": rows,
        "left_out_note": LEFT_OUT,
    }

    csv_rows = _csv(_get(client, model_id, ".csv", pattern="category:Laser").content)
    common = [MODEL, MAKER, "Laser", UNI]
    assert csv_rows == [
        CSV_HEADER,
        common + ["TST-7001", ago(50).isoformat(), "Laser", "Laser diode (LD-405) x1", "Laser power low", "Diode aged"],
        common + ["TST-7002", ago(30).isoformat(), "Laser; Optics", "Laser diode (LD-405) x2; Filter x1.5", "No signal", ""],
        common + ["TST-7001", ago(10).isoformat(), "Laser", "", "", "Fan blocked"],
    ]

    pdf = _get(client, model_id, ".pdf", pattern="category:Laser")
    reader = PdfReader(io.BytesIO(pdf.content))
    assert len(reader.pages) == 1
    assert reader.metadata.title == "Fault pattern summary"
    text = _pdf_text(pdf.content)
    for value in (
        "Fault pattern summary",
        f"Made on {date.today().isoformat()}",
        MODEL,
        MAKER,
        "The same fault category on 2 or more units of this model within 90 days.",
        UNI,
        f"{ago(50).isoformat()} to {ago(10).isoformat()}",
        "3 repairs on 2 units",
        LEFT_OUT,
    ):
        assert value in text, value
    for row in rows:
        for value in (row["serial_number"], row["report_date"], row["fault_description"], row["root_cause"]):
            if value:
                assert value in text, value
    for value in ("Laser, Optics", "Laser diode (LD-405) x1", "Laser diode (LD-405) x2", "Filter x1.5"):
        assert value in text, value
    assert "elsewhere" not in text


def test_part_pattern_summary(client, db_session):
    a, b = _unit(client, "TST-7101", institution=UNI), _unit(client, "TST-7102", institution=UNI)
    t = _template(client)
    _report(db_session, a, t, 20, {"components_replaced": [{"part_name": "Pump seal", "part_number": "P-100", "qty": 1}]})
    _report(db_session, b, t, 5, {"components_replaced": [{"part_name": "pump  seal", "part_number": "p-100", "qty": "2"}]})
    out = _get(client, _model_id(client), pattern="part-number:p-100").json()
    assert (out["pattern_kind"], out["pattern_label"]) == ("part", "pump seal (p-100)")
    assert out["rule"] == "The same part on 2 or more units of this model within 90 days."
    assert [r["parts"] for r in out["rows"]] == [
        [{"part_name": "Pump seal", "part_number": "P-100", "qty": 1}],
        [{"part_name": "pump seal", "part_number": "p-100", "qty": 2}],  # the scrub collapses spaces
    ]
    assert [r["fault_categories"] for r in out["rows"]] == [[], []]


def test_a_long_pattern_continues_on_the_next_page(client, db_session):
    a, b = _unit(client, "TST-7201", institution=UNI), _unit(client, "TST-7202", institution=UNI)
    t = _template(client)
    for i in range(40):
        _report(db_session, a if i % 2 else b, t, 2 + 2 * i, {"fault_category": ["Laser"], "fault_description": f"Step {i}"})
    model_id = _model_id(client)
    pdf = _get(client, model_id, ".pdf", pattern="category:Laser").content
    assert len(PdfReader(io.BytesIO(pdf)).pages) >= 2
    text = _pdf_text(pdf)
    assert all(ago(2 + 2 * i).isoformat() in text for i in range(40))
    assert text.count("Serial number") >= 2  # the header repeats on the next page
    assert len(_csv(_get(client, model_id, ".csv", pattern="category:Laser").content)) == 41


# AC-23 / R-10: one institute listed, the others only counted -------------------------------------------


def test_other_institutes_units_are_only_counted(client, db_session):
    a1 = _unit(client, "TST-1001", institution=UNI)
    a2 = _unit(client, "TST-1002", institution=UNI)
    b1 = _unit(client, "TST-2001", institution=OTHER)
    b2 = _unit(client, "TST-2002", institution=OTHER, location="Invented Room 9")
    t = _template(client)
    _report(db_session, a1, t, 60, {"fault_category": ["Fluidics"], "fault_description": "Same leak as tst-2001 at other invented institute"})
    _report(db_session, a2, t, 20, {"fault_category": ["Fluidics"], "root_cause": "Valve; see TST-2002 notes"})
    _report(db_session, b1, t, 45, {"fault_category": ["Fluidics"], "fault_description": "Leak"})
    _report(db_session, b2, t, 5, {"fault_category": ["Fluidics"], "fault_description": "Leak again, as at Invented University on TST-1001"})
    model_id = _model_id(client)
    pattern = next(p for p in client.get(f"/instrument-models/{model_id}/fault-patterns").json()["patterns"] if p["key"] == "category:Fluidics")
    ids = {g["name"]: g["institution_id"] for g in pattern["institutions"]}

    preview, pdf, csv_text = _all_three(client, model_id, pattern="category:Fluidics", institution=ids[UNI])
    assert preview["institution"] == UNI
    assert (preview["units_listed"], preview["repairs_listed"], preview["units_elsewhere"]) == (2, 2, 2)
    assert (preview["first_date"], preview["newest_date"]) == (ago(60).isoformat(), ago(20).isoformat())
    assert [r["serial_number"] for r in preview["rows"]] == ["TST-1001", "TST-1002"]
    assert preview["rows"][0]["fault_description"] == "Same leak as at"
    assert preview["rows"][1]["root_cause"] == "Valve; see notes"
    assert "2 more units elsewhere" in pdf
    assert "elsewhere" not in csv_text
    for text in (json.dumps(preview), pdf, csv_text):
        lower = text.lower()
        for absent in ("tst-2001", "tst-2002", OTHER.lower(), "invented room 9", ago(45).isoformat(), ago(5).isoformat()):
            assert absent not in lower, absent

    other, other_pdf, _ = _all_three(client, model_id, pattern="category:Fluidics", institution=ids[OTHER])
    assert [r["serial_number"] for r in other["rows"]] == ["TST-2001", "TST-2002"]
    assert other["units_elsewhere"] == 2
    assert other["rows"][1]["fault_description"] == "Leak again, as at on"
    for text in (json.dumps(other), other_pdf):
        for absent in ("TST-1001", "TST-1002", UNI, ago(60).isoformat(), ago(20).isoformat()):
            assert absent not in text, absent


def test_units_with_no_institute_form_their_own_group(client, db_session):
    a, b = _unit(client, "TST-3001"), _unit(client, "TST-3002")
    t = _template(client)
    _report(db_session, a, t, 30, {"fault_category": ["Optics"]})
    _report(db_session, b, t, 10, {"fault_category": ["Optics"]})
    model_id = _model_id(client)
    picked = _get(client, model_id, pattern="category:Optics").json()
    assert picked["institution"] is None and picked["units_listed"] == 2
    assert _get(client, model_id, pattern="category:Optics", institution="none").json() == picked
    assert "No institute recorded" in _pdf_text(_get(client, model_id, ".pdf", pattern="category:Optics").content)
    assert _csv(_get(client, model_id, ".csv", pattern="category:Optics").content)[1][3] == "No institute recorded"


# AC-18 / R-9: no person, contact, contract, email source, id or link ------------------------------------


def test_people_contacts_contracts_ids_and_links_never_go_in(client, db_session):
    a = _unit(client, "TST-4001", institution=UNI, name="Zeta wing bench", lab_manager="Orrin Madeup")
    b = _unit(client, "TST-4002", institution=UNI, name="Kappa wing bench", lab_manager="Orrin Madeup")
    t = _template(client)
    first = _report(
        db_session, a, t, 40,
        {
            "fault_category": ["Laser"],
            "fault_description": "Engineer: Quillon Testperson found the beam weak; write to field.tech@invented.example",
            "root_cause": "Covered by Contract No. CN48213",
            "components_replaced": [{"part_name": "Lens (signed by Quillon Testperson)", "part_number": "LN-1", "qty": 1}],
            "work_order_number": "WO-55120",
            "labor_hours": 3,
            "price": "4321 EUR",
        },
        technician_name="Marlo Fictus",
        issuer="Fictus Field Services",
    )
    second = _report(db_session, b, t, 15, {"fault_category": ["Laser"], "fault_description": "Approved by Marlo Fictus"}, technician_name="Marlo Fictus")
    db_session.add(
        models.ReportSource(
            report_id=second,
            channel=models.ReportSourceChannel.email,
            sender_address="intake.bot@invented.example",
            sender_label="Invented vendor inbox",
            received_at=datetime.now(timezone.utc),
            original_filename="scan-invented-77.pdf",
        )
    )
    db_session.commit()
    model_id = _model_id(client)

    preview, pdf, csv_text = _all_three(client, model_id, pattern="category:Laser")
    assert preview["rows"][0]["fault_description"] == "engineer found the beam weak; write to"
    assert preview["rows"][0]["root_cause"] == "Covered by"
    assert preview["rows"][0]["parts"][0]["part_name"] == "Lens ()"
    for text in (json.dumps(preview), pdf, csv_text):
        for absent in (
            "Quillon", "Testperson", "invented.example", "CN48213",  # scrubbed from free text
            "Orrin", "Madeup", "Marlo", "Fictus",  # lab manager, technician, issuer
            "Invented vendor inbox", "scan-invented-77",  # email source
            "WO-55120", "4321", "Zeta wing", "Kappa wing",  # work order, price, instrument names
            str(first), str(second), str(model_id), "http", "/reports", "/instruments",  # ids and links
        ):
            assert absent not in text, absent


def test_the_listed_reports_own_people_are_removed_from_free_text_without_a_role_label(client, db_session):
    a = _unit(client, "TST-4101", institution=UNI, lab_manager="Brisa Nonreal")
    b = _unit(client, "TST-4102", institution=UNI)
    t = _template(client)
    _report(
        db_session, a, t, 30,
        {"fault_category": ["Laser"], "fault_description": "Talvo Black swapped the board, Brisa Nonreal agreed; display black"},
        technician_name="Talvo Black",
    )
    second = _report(
        db_session, b, t, 12,
        {"fault_category": ["Laser"], "fault_description": "Reported by the MADEUPCO inbox; Nonreal saw it"},
    )
    db_session.add(
        models.ReportSource(
            report_id=second,
            channel=models.ReportSourceChannel.email,
            sender_address="desk@madeupco.example",
            sender_label="Madeupco",
            received_at=datetime.now(timezone.utc),
            original_filename="scan-invented-78.pdf",
        )
    )
    db_session.commit()

    preview, pdf, csv_text = _all_three(client, _model_id(client), pattern="category:Laser")
    descriptions = [r["fault_description"] for r in preview["rows"]]
    assert descriptions == ["swapped the board, agreed; display black", "Reported by the inbox; saw it"]
    for text in (json.dumps(preview), pdf, csv_text):
        for absent in ("Talvo", "Black", "Brisa", "Nonreal", "Madeupco", "MADEUPCO"):
            assert absent not in text, absent


def test_a_quantity_that_is_not_a_finite_number_is_left_out():
    from app.services.fault_pattern_summary import _qty

    assert [_qty(v) for v in ("2", "1.5", 3, "nan", "inf", float("nan"), "x", True)] == [2, 1.5, 3, None, None, None, None, None]


def test_csv_cells_are_guarded_against_formulas(client, db_session):
    a, b = _unit(client, "TST-5001", institution=UNI), _unit(client, "TST-5002", institution=UNI)
    t = _template(client)
    _report(db_session, a, t, 20, {"fault_category": ["Laser"], "fault_description": "=HYPERLINK(1)", "root_cause": "+1"})
    _report(db_session, b, t, 10, {"fault_category": ["Laser"], "fault_description": "@sum"})
    rows = _csv(_get(client, _model_id(client), ".csv", pattern="category:Laser").content)
    assert [r[8:] for r in rows[1:]] == [["'=HYPERLINK(1)", "'+1"], ["'@sum", ""]]


# Errors, in the contract's order (same for all three) --------------------------------------------------


@pytest.mark.parametrize("suffix", ["", ".pdf", ".csv"])
def test_errors_in_order(client, db_session, suffix):
    a1 = _unit(client, "TST-6001", institution=UNI, location="Invented Room 2")
    b1 = _unit(client, "TST-6002", institution=OTHER)
    t = _template(client)
    _report(db_session, a1, t, 30, {"fault_category": ["Laser"]})
    _report(db_session, b1, t, 10, {"fault_category": ["Laser"]})
    model_id = _model_id(client)
    unknown_model = uuid.uuid4()
    room_id = db_session.get(models.Instrument, a1).place_id
    assert db_session.get(models.Place, room_id).kind != "institution"

    def get(model, **params):
        return client.get(_url(model, suffix), params=params)

    # 1. pattern missing (FastAPI's own body), or blank, before anything else
    r = get(unknown_model, institution="bad")
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["query", "pattern"]
    r = get(unknown_model, pattern="  ", institution="bad")
    assert (r.status_code, r.json()) == (422, {"detail": "Say which fault pattern."})
    # 2. model not found
    r = get(unknown_model, pattern="category:Nothing", institution="bad")
    assert (r.status_code, r.json()) == (404, {"detail": "Model not found"})
    # 3. institution neither an id nor "none"
    r = get(model_id, pattern="category:Nothing", institution="bad")
    assert (r.status_code, r.json()) == (422, {"detail": 'institution must be an institute id or "none".'})
    # 4. no active pattern with that key
    r = get(model_id, pattern="category:Nothing", institution=str(uuid.uuid4()))
    assert (r.status_code, r.json()) == (404, {"detail": "No active fault pattern matches this. It may have ended or changed; reload the patterns."})
    # 5. institution left out, units at more than one
    r = get(model_id, pattern="category:Laser")
    assert (r.status_code, r.json()) == (422, {"detail": "Pick the institute for the summary: this pattern has units at more than one."})
    # 6. none of the pattern's units at that group: unknown id, "none", a place that is not an institution
    for institution in (str(uuid.uuid4()), "none", str(room_id)):
        r = get(model_id, pattern="category:Laser", institution=institution)
        assert (r.status_code, r.json()) == (409, {"detail": "None of this pattern's units are at that institute."})


# AC-19: built in memory, nothing stored, no Claude call; download headers --------------------------------


def _snapshot(db) -> dict:
    db.expire_all()
    return {t.name: sorted(map(repr, db.execute(select(t)).all())) for t in Base.metadata.sorted_tables}


def test_downloads_store_nothing_and_call_no_claude(client, db_session, monkeypatch):
    def no_claude(*args, **kwargs):
        raise AssertionError("the summary must not call Claude")

    monkeypatch.setattr(claude_client, "call_claude_tool", no_claude)
    a, b = _unit(client, "TST-8001", institution=UNI), _unit(client, "TST-8002", institution=UNI)
    t = _template(client)
    _report(db_session, a, t, 20, {"fault_category": ["Laser"]})
    _report(db_session, b, t, 10, {"fault_category": ["Laser"]})
    model_id = _model_id(client)
    before = _snapshot(db_session)
    preview = _get(client, model_id, pattern="category:Laser")
    pdf = _get(client, model_id, ".pdf", pattern="category:Laser")
    csv_file = _get(client, model_id, ".csv", pattern="category:Laser")
    assert _snapshot(db_session) == before

    today = date.today().isoformat()
    assert preview.headers["content-type"] == "application/json"
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")
    assert csv_file.headers["content-type"] == "text/csv; charset=utf-8"
    for response, suffix in ((pdf, "pdf"), (csv_file, "csv")):
        assert response.headers["content-disposition"] == f'attachment; filename="fault-pattern-summary-{today}.{suffix}"'
        assert response.headers["cache-control"] == "no-store"
