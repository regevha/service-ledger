"""Repeat repair flag: the four endpoints (routers/repeat_repairs.py), their shapes, errors, privacy (AC-22)
and that nothing is queued or sent to Claude (AC-24). The engine's rules are in test_repeat_repairs.py.

Invented models, makers, names and TST- serial numbers only.
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from app import models
from app.config import get_settings

MODEL = "Invented Model 400"
LAB_MANAGER = "Dana Inventedperson"
TECHNICIAN = "Robin Madeupname"
ISSUER = "Invented Service Co"
DISTRIBUTOR = "Invented Distribution"


def _setup(client, db):
    """One unit with a repeat repair (the later one finalized now), with a person, issuer and distributor
    on the data. Returns (model id, instrument id, earlier report id, later report id)."""
    r = client.post(
        "/instruments",
        json={
            "name": "Unit Invented",
            "model": MODEL,
            "serial_number": "TST-0401",
            "manufacturer": "Invented Maker",
            "distributor": DISTRIBUTOR,
            "lab_manager": LAB_MANAGER,
        },
    )
    assert r.status_code == 201, r.text
    unit = uuid.UUID(r.json()["id"])
    t = client.post(
        "/report-templates",
        json={"instrument_type": "flow_cytometer", "report_type": "repair", "model": MODEL, "fields": [{"name": "summary", "type": "text"}]},
    )
    assert t.status_code == 201, t.text
    template = uuid.UUID(t.json()["id"])
    today = date.today()
    ids = []
    for when, finalized in ((today - timedelta(days=79), today - timedelta(days=78)), (today, today)):
        report = models.Report(
            instrument_id=unit,
            template_id=template,
            status=models.ReportStatus.finalized,
            report_date=when,
            technician_name=TECHNICIAN,
            issuer=ISSUER,
            extracted_fields={
                "fault_category": ["Fluidics"],
                "components_replaced": [{"part_name": "Flow cell", "part_number": "TST-PN-1", "qty": 1, "unit_price": 4321.75}],
                "technician": TECHNICIAN,
                "contract_number": "TST-CONTRACT-9",
            },
            finalized_at=datetime.combine(finalized, datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=1),
        )
        db.add(report)
        db.commit()
        ids.append(report.id)
    model_id = db.query(models.InstrumentModel).filter_by(name=MODEL).one().id
    return model_id, unit, ids[0], ids[1]


def _ok(client, url):
    r = client.get(url)
    assert r.status_code == 200, r.text
    return r.json()


MATCHED = [
    {"kind": "fault_category", "fault_category": "Fluidics", "part_name": None, "part_number": None, "label": "Fluidics"},
    {"kind": "part", "fault_category": None, "part_name": "Flow cell", "part_number": "TST-PN-1", "label": "Flow cell (TST-PN-1)"},
]


def test_instrument_endpoint_shape(client, db_session):
    _, unit, earlier, later = _setup(client, db_session)
    out = _ok(client, f"/instruments/{unit}/repeat-repairs")
    assert set(out) == {"window_days", "repairs", "repairs_checked", "not_checked", "repeats", "could_not_compare"}
    assert (out["window_days"], out["repairs"], out["repairs_checked"]) == (365, 2, 2)
    assert out["not_checked"] == {"without_date": 0, "nothing_to_compare": 0}
    today = date.today()
    assert out["repeats"] == [
        {
            "earlier_report_id": str(earlier),
            "earlier_date": (today - timedelta(days=79)).isoformat(),
            "later_report_id": str(later),
            "later_date": today.isoformat(),
            "later_start_date": today.isoformat(),
            "later_start_from": "report_date",
            "days_between": 79,
            "matched": MATCHED,
        }
    ]
    assert out["could_not_compare"] == []


def test_report_endpoint_shape(client, db_session):
    _, _, earlier, later = _setup(client, db_session)
    out = _ok(client, f"/reports/{later}/repeat-repair")
    assert out == {
        "window_days": 365,
        "checked": True,
        "not_checked_reason": None,
        "repeat_of": {"report_id": str(earlier), "report_date": (date.today() - timedelta(days=79)).isoformat(), "days_between": 79, "matched": MATCHED},
        "followed_by": [],
    }
    first = _ok(client, f"/reports/{earlier}/repeat-repair")
    assert first["repeat_of"] is None and [f["report_id"] for f in first["followed_by"]] == [str(later)]


def test_report_endpoint_answers_for_a_draft(client, db_session):
    _setup(client, db_session)
    draft = models.Report(status=models.ReportStatus.draft, extracted_fields={})
    db_session.add(draft)
    db_session.commit()
    out = _ok(client, f"/reports/{draft.id}/repeat-repair")
    assert (out["checked"], out["not_checked_reason"], out["repeat_of"], out["followed_by"]) == (False, "not_a_finalized_repair", None, [])


def test_model_endpoint_shape(client, db_session):
    model_id, unit, _, _ = _setup(client, db_session)
    out = _ok(client, f"/instrument-models/{model_id}/repeat-repairs")
    assert out == {
        "window_days": 365,
        "min_repairs": 3,
        "repairs": 2,
        "repairs_checked": 2,
        "repeat_count": 1,
        "enough_data": False,
        "share": None,
        "not_checked": {"without_date": 0, "nothing_to_compare": 0},
        "could_not_compare": 0,
        "units": [{"instrument_id": str(unit), "name": "Unit Invented", "serial_number": "TST-0401", "repeat_count": 1}],
    }


def test_home_endpoint_shape_and_all(client, db_session):
    _, unit, earlier, later = _setup(client, db_session)
    out = _ok(client, "/home/repeat-repairs")
    assert (out["window_days"], out["days"], out["total"], out["more"]) == (365, 30, 1, 0)
    [item] = out["items"]
    assert set(item) == {
        "instrument_id", "model", "serial_number", "later_report_id", "later_date", "later_finalized_at",
        "earlier_report_id", "earlier_date", "days_between", "matched",
    }
    assert (item["instrument_id"], item["model"], item["serial_number"]) == (str(unit), MODEL, "TST-0401")
    assert (item["later_report_id"], item["earlier_report_id"], item["days_between"]) == (str(later), str(earlier), 79)
    assert item["matched"] == MATCHED
    assert _ok(client, "/home/repeat-repairs?all=true")["items"] == out["items"]


def test_home_endpoint_empty(client):
    assert _ok(client, "/home/repeat-repairs") == {"window_days": 365, "days": 30, "total": 0, "more": 0, "items": []}


def test_unknown_ids_are_404(client):
    missing = uuid.uuid4()
    for url, detail in (
        (f"/instruments/{missing}/repeat-repairs", "Instrument not found"),
        (f"/reports/{missing}/repeat-repair", "Report not found"),
        (f"/instrument-models/{missing}/repeat-repairs", "Model not found"),
    ):
        r = client.get(url)
        assert r.status_code == 404, url
        assert r.json()["detail"] == detail


def test_the_window_comes_from_the_setting(client, db_session, monkeypatch: pytest.MonkeyPatch):
    _, unit, _, _ = _setup(client, db_session)
    # Patch the cached settings object, never clear the cache: modules that kept get_settings() at import
    # (the attachments router) would then keep the old object while later tests patch the new one.
    monkeypatch.setattr(get_settings(), "repeat_repair_window_days", 30)
    out = _ok(client, f"/instruments/{unit}/repeat-repairs")
    assert out["window_days"] == 30 and out["repeats"] == []


def test_no_person_vendor_issuer_contract_or_price_in_any_response(client, db_session):
    """AC-22: the data holds a lab manager, a technician, an issuer, a distributor, a contract number and
    a price; none of them appears in any of the four bodies."""
    model_id, unit, earlier, later = _setup(client, db_session)
    bodies = [
        client.get(f"/instruments/{unit}/repeat-repairs").text,
        client.get(f"/reports/{later}/repeat-repair").text,
        client.get(f"/reports/{earlier}/repeat-repair").text,
        client.get(f"/instrument-models/{model_id}/repeat-repairs").text,
        client.get("/home/repeat-repairs").text,
    ]
    assert all(json.loads(b) for b in bodies)
    for body in bodies:
        for secret in (LAB_MANAGER, TECHNICIAN, ISSUER, DISTRIBUTOR, "Invented Maker", "TST-CONTRACT-9", "4321.75", "technician", "issuer", "lab_manager", "price", "contract"):
            assert secret not in body, (secret, body)


def test_no_job_is_queued_and_claude_is_never_called(client, db_session, monkeypatch: pytest.MonkeyPatch):
    """AC-24: the endpoints read only; no extraction job row is added and the Claude client is not used."""
    model_id, unit, earlier, later = _setup(client, db_session)

    def _no_claude(*_args, **_kwargs):
        raise AssertionError("Claude must not be called")

    monkeypatch.setattr("app.services.claude_client.call_claude_tool", _no_claude)
    monkeypatch.setattr("app.services.claude_client.get_client", _no_claude)
    before = db_session.query(models.ExtractionJob).count()
    for url in (
        f"/instruments/{unit}/repeat-repairs",
        f"/reports/{later}/repeat-repair",
        f"/instrument-models/{model_id}/repeat-repairs",
        "/home/repeat-repairs",
        "/home/repeat-repairs?all=true",
    ):
        _ok(client, url)
    db_session.expire_all()
    assert db_session.query(models.ExtractionJob).count() == before
