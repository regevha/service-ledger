"""SL-139: monthly combined downtime on the model reliability response."""
from __future__ import annotations

import uuid
from datetime import date

from app import models


def _unit(client, serial, model):
    r = client.post("/instruments", json={"name": f"Unit {serial}", "model": model, "serial_number": serial, "manufacturer": "BD"})
    assert r.status_code == 201, r.text
    return uuid.UUID(r.json()["id"])


def _template(client, model, report_type="repair"):
    r = client.post(
        "/report-templates",
        json={"instrument_type": "flow_cytometer", "report_type": report_type, "model": model, "fields": [{"name": "summary", "type": "text"}]},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _repair(db, unit, template, service, fault=None, *, fault_half=None, end_half=None, status=models.ReportStatus.finalized, report_type="repair"):
    snapshot = {
        "instrument_type": template["instrument_type"],
        "report_type": report_type,
        "model": template["model"],
        "field_schema": template["field_schema"],
    }
    db.add(
        models.Report(
            instrument_id=unit,
            template_id=uuid.UUID(template["id"]),
            template_snapshot=snapshot,
            status=status,
            report_date=service,
            fault_noticed_date=fault,
            fault_noticed_half=fault_half,
            service_end_half=end_half,
        )
    )
    db.commit()


def _get(client, name):
    mid = next(m for m in client.get("/instrument-models").json() if m["name"] == name)["id"]
    r = client.get(f"/instrument-models/{mid}/reliability")
    assert r.status_code == 200, r.text
    return r.json()


def _months(out):
    return [(m["month"], m["working_days"]) for m in out["downtime_months"]]


def test_empty_case(client):
    _unit(client, "E1", "Quill Empty")
    _template(client, "Quill Empty")
    out = _get(client, "Quill Empty")
    assert out["downtime_months"] == [] and out["repairs_with_downtime"] == 0 and out["repair_count"] == 0


def test_two_units_sum_per_month_with_zero_months_kept(client, db_session):
    a, b = _unit(client, "T1", "Quill Two"), _unit(client, "T2", "Quill Two")
    t = _template(client, "Quill Two")
    # Sun 6 to Mon 7 Dec: 2 days (4 slots).
    _repair(db_session, a, t, date(2026, 12, 7), date(2026, 12, 6))
    # Tue 9 Dec am to Tue 9 Dec pm on the other unit: 1 day. Same month adds up.
    _repair(db_session, b, t, date(2026, 12, 9), date(2026, 12, 9))
    # Two months later: Sun 28 Feb 2027 to Sun 28 Feb: 1 day.
    _repair(db_session, b, t, date(2027, 2, 28), date(2027, 2, 28))
    out = _get(client, "Quill Two")
    assert _months(out) == [("2026-12", 3.0), ("2027-01", 0.0), ("2027-02", 1.0)]
    assert out["repairs_with_downtime"] == 3 and out["repair_count"] == 3


def test_repair_spanning_a_month_end_splits_by_slot_date(client, db_session):
    a = _unit(client, "S1", "Quill Span")
    t = _template(client, "Quill Span")
    # Wed 30 Dec am to Sun 3 Jan pm: Dec has Wed and Thu (2 days); Jan has Fri 1st (am) and Sun 3rd (1.5).
    _repair(db_session, a, t, date(2027, 1, 3), date(2026, 12, 30))
    out = _get(client, "Quill Span")
    assert _months(out) == [("2026-12", 2.0), ("2027-01", 1.5)]


def test_overlapping_repairs_on_one_unit_count_once_but_two_units_both_count(client, db_session):
    a, b = _unit(client, "O1", "Quill Over"), _unit(client, "O2", "Quill Over")
    t = _template(client, "Quill Over")
    _repair(db_session, a, t, date(2026, 12, 9), date(2026, 12, 6))  # Sun 6 to Wed 9: 4 days
    _repair(db_session, a, t, date(2026, 12, 10), date(2026, 12, 8))  # Tue 8 to Thu 10: overlaps Tue, Wed
    _repair(db_session, b, t, date(2026, 12, 7), date(2026, 12, 7))  # 1 day on another unit
    out = _get(client, "Quill Over")
    assert _months(out) == [("2026-12", 6.0)]  # unit a: Sun..Thu once = 5 days; unit b: 1 day
    assert out["repairs_with_downtime"] == 3


def test_repair_without_fault_date_is_not_counted_as_zero(client, db_session):
    a = _unit(client, "N1", "Quill None")
    t = _template(client, "Quill None")
    _repair(db_session, a, t, date(2026, 12, 7), date(2026, 12, 7))
    _repair(db_session, a, t, date(2026, 12, 9), None)
    out = _get(client, "Quill None")
    assert out["repair_count"] == 2 and out["repairs_with_downtime"] == 1
    assert _months(out) == [("2026-12", 1.0)]


def test_draft_and_non_repair_are_ignored(client, db_session):
    a = _unit(client, "D1", "Quill Skip")
    t = _template(client, "Quill Skip")
    maint = _template(client, "Quill Skip", "preventive_maintenance")
    _repair(db_session, a, t, date(2026, 12, 7), date(2026, 12, 7), status=models.ReportStatus.in_review)
    _repair(db_session, a, maint, date(2026, 12, 7), date(2026, 12, 7), report_type="preventive_maintenance")
    out = _get(client, "Quill Skip")
    assert out["downtime_months"] == [] and out["repairs_with_downtime"] == 0 and out["repair_count"] == 0


def test_a_span_over_ten_years_is_unknown_and_left_out(client, db_session):
    a = _unit(client, "A1", "Quill Typo")
    t = _template(client, "Quill Typo")
    _repair(db_session, a, t, date(2026, 12, 9), date(26, 12, 9))  # mistyped year
    _repair(db_session, a, t, date(2026, 12, 9), date(2026, 12, 6))  # a real one: Sun 6 to Wed 9 = 4 days
    out = _get(client, "Quill Typo")
    assert out["repair_count"] == 2 and out["repairs_with_downtime"] == 1
    assert [m["month"] for m in out["downtime_months"]] == ["2026-12"]
    assert out["downtime_months"][0]["working_days"] == 4
