"""Issue #708 (SL-249): a reports list row carries a one-line summary from the report's own fields, so the
instrument page's Work dates table can say what each report was (owner's pick of January 2, 2027)."""
from __future__ import annotations

import uuid

import pytest

from app import models
from app.services.report_views import SUMMARY_LENGTH, summary


@pytest.mark.parametrize(
    ("fields", "report_type", "expected"),
    [
        ({"fault_description": "Laser 2 drops out", "work_performed": "Replaced the fibre"}, "repair", "Laser 2 drops out"),
        ({"fault_description": "Laser 2 drops out", "work_performed": "Replaced the fibre"}, "preventive_maintenance", "Replaced the fibre"),
        ({"work_performed": "  ", "service_description": "Yearly\n  check"}, "preventive_maintenance", "Yearly check"),
        ({"fault_description": "", "work_performed": "Aligned the optics"}, "repair", "Aligned the optics"),
        ({"work_performed": ["a", "list"], "other": "text"}, "installation_upgrade", None),
        ({}, "repair", None),
        (None, None, None),
    ],
)
def test_summary_takes_the_first_field_with_text_for_the_report_type(fields, report_type, expected):
    assert summary(fields, report_type) == expected


def test_a_long_summary_is_cut_at_a_word_with_an_ellipsis():
    text = "Replaced the sheath pump and the fluidics tubing, " * 6
    out = summary({"work_performed": text}, "preventive_maintenance")
    assert out is not None and out.endswith("…") and len(out) <= SUMMARY_LENGTH
    assert text.startswith(out[:-1])
    assert not out[:-1].endswith(" ")


def _template(client, report_type: str) -> dict:
    resp = client.post("/report-templates", json={
        "instrument_type": "flow_cytometer", "report_type": report_type, "model": f"Summary Rig {uuid.uuid4().hex[:6]}",
        "fields": [{"name": "fault_description", "type": "text"}, {"name": "work_performed", "type": "text"}],
    })
    assert resp.status_code == 201, resp.text
    return resp.json()


def _report(client, db, report_type: str, fields: dict) -> str:
    template = _template(client, report_type)
    snapshot = {"instrument_type": template["instrument_type"], "report_type": report_type,
                "model": template["model"], "field_schema": template["field_schema"]}
    report = models.Report(template_id=uuid.UUID(template["id"]), template_snapshot=snapshot,
                           status=models.ReportStatus.in_review, extracted_fields=fields)
    db.add(report)
    db.commit()
    return str(report.id)


def test_the_reports_list_and_a_single_item_carry_the_summary(client, db_session):
    repair = _report(client, db_session, "repair", {"fault_description": "No signal on the violet laser", "work_performed": "Fibre swapped"})
    pm = _report(client, db_session, "preventive_maintenance", {"work_performed": "Yearly service done"})
    empty = _report(client, db_session, "preventive_maintenance", {})
    rows = {item["id"]: item["summary"] for item in client.get("/reports").json()}
    assert rows[repair] == "No signal on the violet laser"
    assert rows[pm] == "Yearly service done"
    assert rows[empty] is None
    assert client.get(f"/reports/{repair}/item").json()["summary"] == "No signal on the violet laser"
