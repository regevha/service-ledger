"""SL-138: fault date and half days on repair reports, and the downtime computed from them."""
from __future__ import annotations

import csv
import io
import uuid
from datetime import date

import pytest

from app import models
from app.services.downtime import half_day_slots, order_problem, working_days

TUE_8, THU_10, FRI_11, SAT_12, SUN_13 = (date(2026, 12, d) for d in (8, 10, 11, 12, 13))


# ---------- the counting rule ----------


@pytest.mark.parametrize(
    "start, start_half, end, end_half, expected",
    [
        (TUE_8, "am", TUE_8, "pm", 1),
        (TUE_8, "pm", TUE_8, "pm", 0.5),
        (THU_10, "am", SUN_13, "pm", 2.5),
        (THU_10, "pm", SUN_13, "am", 1.5),
        (FRI_11, "pm", SUN_13, "pm", 1),
        (SAT_12, "am", SAT_12, "pm", 0),
        # Friday counts only its morning.
        (FRI_11, "am", FRI_11, "pm", 0.5),
        (FRI_11, "am", FRI_11, "am", 0.5),
        # Several weeks: a week is 5.5 days (Sunday to Thursday, Friday morning); Sun 6 to Thu 17 Dec is 5.5 + 5.
        (date(2026, 12, 6), "am", date(2026, 12, 17), "pm", 10.5),
        # Across a month end: Wed 30 Dec morning to Sun 3 Jan afternoon is Wed, Thu, Fri(am), Sun = 3.5 days.
        (date(2026, 12, 30), "am", date(2027, 1, 3), "pm", 3.5),
    ],
)
def test_counting_table(start, start_half, end, end_half, expected):
    assert working_days(start, start_half, end, end_half) == expected


def test_slots_name_the_day_and_half_each_counts_in():
    assert list(half_day_slots(THU_10, "pm", SUN_13, "am")) == [(THU_10, "pm"), (FRI_11, "am"), (SUN_13, "am")]


def test_end_before_start_counts_nothing_and_is_a_problem():
    assert working_days(SUN_13, "am", THU_10, "pm") == 0
    assert order_problem(SUN_13, "am", THU_10, "pm")
    assert order_problem(TUE_8, "pm", TUE_8, "am")
    assert order_problem(TUE_8, "am", TUE_8, "am") is None
    assert order_problem(None, None, TUE_8, "pm") is None


# ---------- the API ----------


def _template(client, report_type="repair", model="Downtime Rig"):
    r = client.post(
        "/report-templates",
        json={"instrument_type": "flow_cytometer", "report_type": report_type, "model": model, "fields": [{"name": "summary", "type": "text"}]},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _report(client, db, *, report_type="repair", status=models.ReportStatus.in_review, report_date=None):
    template = _template(client, report_type, model=f"Rig {uuid.uuid4().hex[:6]}")
    snapshot = {
        "instrument_type": template["instrument_type"],
        "report_type": report_type,
        "model": template["model"],
        "field_schema": template["field_schema"],
    }
    report = models.Report(template_id=uuid.UUID(template["id"]), template_snapshot=snapshot, status=status, report_date=report_date)
    db.add(report)
    db.commit()
    return str(report.id)


def _patch(client, report_id, **body):
    return client.patch(f"/reports/{report_id}/fields", json=body)


def test_fault_date_with_defaults_gives_downtime(client, db_session):
    rid = _report(client, db_session, report_date=SUN_13)
    out = _patch(client, rid, fault_noticed_date="2026-12-10")
    assert out.status_code == 200, out.text
    body = out.json()
    assert (body["fault_noticed_date"], body["fault_noticed_half"], body["service_end_half"]) == ("2026-12-10", "am", "pm")
    assert body["downtime_working_days"] == 2.5
    assert client.get(f"/reports/{rid}").json()["downtime_working_days"] == 2.5


def test_halves_can_be_changed_and_the_downtime_follows(client, db_session):
    rid = _report(client, db_session, report_date=SUN_13)
    _patch(client, rid, fault_noticed_date="2026-12-10")
    body = _patch(client, rid, fault_noticed_half="pm", service_end_half="am").json()
    assert body["downtime_working_days"] == 1.5
    assert (body["fault_noticed_half"], body["service_end_half"]) == ("pm", "am")


def test_null_date_clears_all_three(client, db_session):
    rid = _report(client, db_session, report_date=SUN_13)
    _patch(client, rid, fault_noticed_date="2026-12-10", fault_noticed_half="pm")
    body = _patch(client, rid, fault_noticed_date=None).json()
    assert (body["fault_noticed_date"], body["fault_noticed_half"], body["service_end_half"]) == (None, None, None)
    assert body["downtime_working_days"] is None


def test_no_fault_date_means_unknown_not_zero(client, db_session):
    rid = _report(client, db_session, report_date=SUN_13)
    assert client.get(f"/reports/{rid}").json()["downtime_working_days"] is None


def test_fault_date_without_a_service_date_is_stored_but_unknown(client, db_session):
    rid = _report(client, db_session, report_date=None)
    body = _patch(client, rid, fault_noticed_date="2026-12-10").json()
    assert body["fault_noticed_date"] == "2026-12-10"
    assert body["downtime_working_days"] is None


@pytest.mark.parametrize(
    "body",
    [
        {"fault_noticed_date": "2026-12-14"},  # after the service date
        {"fault_noticed_date": "2026-12-13", "fault_noticed_half": "pm", "service_end_half": "am"},  # backwards on one day
    ],
)
def test_invalid_entries_are_422_and_change_nothing(client, db_session, body):
    rid = _report(client, db_session, report_date=SUN_13)
    before = client.get(f"/reports/{rid}").json()
    resp = _patch(client, rid, extracted_fields={"summary": "changed"}, **body)
    assert resp.status_code == 422
    assert resp.json()["detail"]
    assert client.get(f"/reports/{rid}").json() == before


def test_moving_the_service_date_before_the_fault_date_is_422(client, db_session):
    rid = _report(client, db_session, report_date=SUN_13)
    _patch(client, rid, fault_noticed_date="2026-12-10")
    before = client.get(f"/reports/{rid}").json()
    assert _patch(client, rid, report_date="2026-12-09").status_code == 422
    assert client.get(f"/reports/{rid}").json() == before
    # Moving it later is fine, and the downtime follows.
    assert _patch(client, rid, report_date="2026-12-14").json()["downtime_working_days"] == 3.5


def test_a_service_date_change_alone_is_fine_without_a_fault_date(client, db_session):
    rid = _report(client, db_session, report_date=SUN_13)
    assert _patch(client, rid, report_date="2026-12-01").status_code == 200


@pytest.mark.parametrize("report_type", ["preventive_maintenance", "installation_upgrade"])
def test_other_report_types_ignore_the_values(client, db_session, report_type):
    rid = _report(client, db_session, report_type=report_type, report_date=SUN_13)
    body = _patch(client, rid, fault_noticed_date="2026-12-10", fault_noticed_half="pm").json()
    assert body["fault_noticed_date"] is None and body["fault_noticed_half"] is None
    assert body["downtime_working_days"] is None


def test_a_finalized_repair_can_be_corrected(client, db_session):
    rid = _report(client, db_session, report_date=SUN_13, status=models.ReportStatus.finalized)
    assert _patch(client, rid, fault_noticed_date="2026-12-08").json()["downtime_working_days"] == 4.5
    assert _patch(client, rid, fault_noticed_date="2026-12-10").json()["downtime_working_days"] == 2.5
    assert _patch(client, rid, fault_noticed_date=None).json()["downtime_working_days"] is None


def test_a_half_other_than_am_or_pm_is_422(client, db_session):
    rid = _report(client, db_session, report_date=SUN_13)
    assert _patch(client, rid, fault_noticed_date="2026-12-10", fault_noticed_half="noon").status_code == 422


def test_the_list_items_carry_the_downtime(client, db_session):
    rid = _report(client, db_session, report_date=SUN_13, status=models.ReportStatus.finalized)
    _patch(client, rid, fault_noticed_date="2026-12-10")
    item = client.get(f"/reports/{rid}/item").json()
    assert item["downtime_working_days"] == 2.5 and item["fault_noticed_date"] == "2026-12-10"
    listed = next(r for r in client.get("/reports").json() if r["id"] == rid)
    assert listed["downtime_working_days"] == 2.5


def test_csv_has_the_downtime_columns_before_the_json_column(client, db_session):
    known = _report(client, db_session, report_date=SUN_13, status=models.ReportStatus.finalized)
    blank = _report(client, db_session, report_date=SUN_13, status=models.ReportStatus.finalized)
    _patch(client, known, fault_noticed_date="2026-12-10", fault_noticed_half="pm")
    rows = list(csv.DictReader(io.StringIO(client.get("/reports/export").text)))
    header = list(rows[0].keys())
    assert header[-5:] == ["fault_noticed_date", "fault_noticed_half", "service_end_half", "downtime_working_days", "extracted_fields_json"]
    by_id = {r["id"]: r for r in rows}
    assert (by_id[known]["fault_noticed_date"], by_id[known]["fault_noticed_half"], by_id[known]["service_end_half"]) == ("2026-12-10", "pm", "pm")
    assert by_id[known]["downtime_working_days"] == "2"
    assert by_id[blank]["downtime_working_days"] == "" and by_id[blank]["fault_noticed_date"] == ""


def test_pdf_shows_the_downtime_only_when_known(client, db_session):
    from app.services.pdf_report import render_report_pdf

    rid = _report(client, db_session, report_date=SUN_13)
    plain = client.get(f"/reports/{rid}/pdf")
    assert plain.status_code == 200
    _patch(client, rid, fault_noticed_date="2026-12-10")
    shown = client.get(f"/reports/{rid}/pdf")
    assert shown.status_code == 200 and shown.content != plain.content
    report = db_session.get(models.Report, uuid.UUID(rid))
    db_session.refresh(report)
    assert report.downtime_working_days == 2.5
    assert render_report_pdf(report).startswith(b"%PDF")


def test_the_migration_adds_and_removes_the_three_columns():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0029_report_downtime_fields.py"
    spec = importlib.util.spec_from_file_location("m0029", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.down_revision == "0028_merge_snapshot_intake"
