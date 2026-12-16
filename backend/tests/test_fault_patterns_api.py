"""Fleet fault patterns over HTTP: GET /instrument-models/{id}/fault-patterns and GET /home/fault-patterns.

The endpoints use the server's date, so the reports here are dated relative to `date.today()`. Invented
models, makers, institutions and serial numbers only (AC-22).
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta

from app import models


def ago(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


def _unit(client, serial, model, institution=None):
    body = {"name": f"Unit {serial}", "model": model, "serial_number": serial, "manufacturer": "Invented Maker"}
    if institution:
        body["institution"] = institution
    r = client.post("/instruments", json=body)
    assert r.status_code == 201, r.text
    return uuid.UUID(r.json()["id"])


def _template(client, model):
    r = client.post(
        "/report-templates",
        json={"instrument_type": "flow_cytometer", "report_type": "repair", "model": model, "fields": [{"name": "summary", "type": "text"}]},
    )
    assert r.status_code == 201, r.text
    return uuid.UUID(r.json()["id"])


def _report(db, unit, template, days, fields, status=models.ReportStatus.finalized):
    day = date.today() - timedelta(days=days) if days is not None else None
    report = models.Report(instrument_id=unit, template_id=template, status=status, report_date=day, extracted_fields=fields)
    db.add(report)
    db.commit()
    return report.id


def _model_id(client, name):
    return next(m for m in client.get("/instrument-models").json() if m["name"] == name)["id"]


def _get(client, model_id):
    r = client.get(f"/instrument-models/{model_id}/fault-patterns")
    assert r.status_code == 200, r.text
    return r.json()


def test_unknown_model_is_404(client):
    r = client.get(f"/instrument-models/{uuid.uuid4()}/fault-patterns")
    assert r.status_code == 404 and r.json()["detail"] == "Model not found"


def test_model_with_no_pattern_names_the_window(client):
    r = client.post("/instrument-models", json={"name": "Invented Model Empty"})
    assert r.status_code == 201
    out = _get(client, r.json()["id"])
    today = date.today()
    assert out == {
        "min_units": 2,
        "window_days": 90,
        "new_days": 14,
        "today": today.isoformat(),
        "lookback_from": (today - timedelta(days=180)).isoformat(),
        "repairs_considered": 0,
        "left_out": {"without_date": 0, "after_today": 0, "without_fault_category": 0, "without_parts_table": 0},
        "patterns": [],
    }


def test_model_patterns_response(client, db_session):
    a = _unit(client, "TST-A001", "Invented Model 100", "Invented University")
    b = _unit(client, "TST-A002", "Invented Model 100", "Other Invented Institute")
    t = _template(client, "Invented Model 100")
    first = _report(db_session, a, t, 40, {"fault_category": ["Laser"], "components_replaced": [{"part_name": "Pump seal", "part_number": "P-100", "qty": 1}]})
    second = _report(db_session, b, t, 10, {"fault_category": ["Laser"], "components_replaced": [{"part_name": "Pump seal", "part_number": "P-100", "qty": 2}]})
    _report(db_session, b, t, None, {"fault_category": ["Laser"]})
    out = _get(client, _model_id(client, "Invented Model 100"))
    assert out["repairs_considered"] == 2
    assert out["left_out"] == {"without_date": 1, "after_today": 0, "without_fault_category": 0, "without_parts_table": 0}
    laser, seal = out["patterns"]  # same newest date and units: the category first
    assert laser == {
        "key": "category:Laser",
        "kind": "fault_category",
        "fault_category": "Laser",
        "part_name": None,
        "part_number": None,
        "label": "Laser",
        "unit_count": 2,
        "repair_count": 2,
        "first_date": ago(40),
        "newest_date": ago(10),
        "new": True,
        "units": [
            {
                "instrument_id": str(a),
                "name": "Unit TST-A001",
                "serial_number": "TST-A001",
                "institution_id": laser["institutions"][0]["institution_id"],
                "institution": "Invented University",
                "repairs": [{"report_id": str(first), "report_date": ago(40)}],
            },
            {
                "instrument_id": str(b),
                "name": "Unit TST-A002",
                "serial_number": "TST-A002",
                "institution_id": laser["institutions"][1]["institution_id"],
                "institution": "Other Invented Institute",
                "repairs": [{"report_id": str(second), "report_date": ago(10)}],
            },
        ],
        "institutions": [
            {"institution_id": laser["institutions"][0]["institution_id"], "name": "Invented University", "unit_count": 1},
            {"institution_id": laser["institutions"][1]["institution_id"], "name": "Other Invented Institute", "unit_count": 1},
        ],
    }
    assert all(g["institution_id"] for g in laser["institutions"])
    assert (seal["key"], seal["kind"], seal["part_name"], seal["part_number"], seal["label"]) == (
        "part-number:p-100", "part", "Pump seal", "P-100", "Pump seal (P-100)"
    )


def test_unfinalizing_and_moving_show_on_the_next_request(client, db_session):
    a = _unit(client, "TST-A011", "Invented Model 110")
    b = _unit(client, "TST-A012", "Invented Model 110")
    t = _template(client, "Invented Model 110")
    _report(db_session, a, t, 30, {"fault_category": ["Optics"]})
    second = _report(db_session, b, t, 20, {"fault_category": ["Optics"]})
    model_id = _model_id(client, "Invented Model 110")
    assert len(_get(client, model_id)["patterns"]) == 1
    db_session.get(models.Report, second).status = models.ReportStatus.in_review
    db_session.commit()
    assert _get(client, model_id)["patterns"] == []
    db_session.get(models.Report, second).status = models.ReportStatus.finalized
    db_session.commit()
    assert len(_get(client, model_id)["patterns"]) == 1
    assert client.patch(f"/instruments/{b}", json={"model": "Invented Model 111"}).status_code == 200
    assert _get(client, model_id)["patterns"] == []


def test_home_empty(client):
    r = client.get("/home/fault-patterns")
    assert r.status_code == 200
    assert r.json() == {"min_units": 2, "window_days": 90, "new_days": 14, "total": 0, "more": 0, "items": []}


def test_home_lists_patterns_with_the_model(client, db_session):
    for n, newest in ((1, 15), (2, 3)):
        model = f"Invented Model H{n}"
        a, b = _unit(client, f"TST-H{n}1", model), _unit(client, f"TST-H{n}2", model)
        t = _template(client, model)
        _report(db_session, a, t, 30, {"components_replaced": [{"part_name": "Pump seal", "part_number": None, "qty": 1}]})
        _report(db_session, b, t, newest, {"components_replaced": [{"part_name": "pump  seal", "part_number": None, "qty": 1}]})
    out = client.get("/home/fault-patterns").json()
    assert (out["total"], out["more"]) == (2, 0)
    assert out["items"][0] == {
        "model_id": _model_id(client, "Invented Model H2"),
        "model_name": "Invented Model H2",
        "key": "part-name:pumpseal",
        "kind": "part",
        "label": "pump  seal",
        "unit_count": 2,
        "repair_count": 2,
        "newest_date": ago(3),
        "new": True,
    }
    assert (out["items"][1]["model_name"], out["items"][1]["new"]) == ("Invented Model H1", False)
