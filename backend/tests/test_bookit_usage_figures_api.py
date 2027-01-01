"""The usage figures endpoints (SL-238, AC-06 to AC-08): GET /instruments/{id}/usage,
GET /instrument-models/{id}/usage-reliability and GET /reports/{id}/booked-hours, fed by a real reservation upload.
Invented data only; fixed dates."""
from __future__ import annotations

import uuid
from datetime import date

import pytest

from app.routers import bookit_usage as router_module
from tests.test_bookit_import import (
    DROPPED_VALUES,
    RESERVATION_HEADINGS,
    csv_bytes,
    reservation,
)
from tests.test_bookit_usage_figures import add_report, add_unit

FIGURE_PATHS = (
    "/instruments/{instrument_id}/usage",
    "/instrument-models/{model_id}/usage-reliability",
    "/reports/{report_id}/booked-hours",
)


def _upload(client, rows):
    response = client.post(
        "/bookit/reservations/upload",
        files={"file": ("invented.csv", csv_bytes(RESERVATION_HEADINGS, rows), "application/octet-stream")},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture()
def fleet(client, db_session):
    """One matched unit with uploaded reservations in March and April 2026 and three finalized repairs; a second
    unit of the same model without usage."""
    unit = add_unit(db_session, "TST-P001", "TST-PA1", name="Invented Usage Unit P1")
    spare = add_unit(db_session, "TST-P002", name="Invented Usage Unit P2")
    _upload(client, [
        reservation(id="TST-PR1", asset="TST-PA1", start="02/03/2026 08:00", end="02/03/2026 16:00", duration="8"),
        reservation(id="TST-PR2", asset="TST-PA1", start="03/03/2026 09:00", end="03/03/2026 11:00", duration="2",
                    status="Completed"),
        reservation(id="TST-PR3", asset="TST-PA1", start="03/03/2026 13:00", end="03/03/2026 14:00", duration="1",
                    status="Cancelled"),
        reservation(id="TST-PR4", asset="TST-PA1", start="14/04/2026 09:00", end="14/04/2026 21:00", duration="12"),
    ])
    # Window of the first repair: Mon 2 March 12:00 to Wed 4 March 12:00.
    repair = add_report(db_session, unit, date(2026, 3, 4), fault=date(2026, 3, 2), fault_half="pm", end_half="am")
    add_report(db_session, unit, date(2026, 3, 20), fault=date(2026, 3, 19))
    add_report(db_session, unit, date(2026, 4, 14))
    db_session.refresh(unit)
    return {"unit": unit, "spare": spare, "repair": repair, "model_id": unit.model_id}


def _get(client, url):
    response = client.get(url)
    assert response.status_code == 200, response.text
    for value in DROPPED_VALUES.values():  # AC-09: nothing of the dropped columns is ever returned
        assert value not in response.text
    return response.json()


def test_hours_per_month_for_an_instrument(client, fleet):
    body = _get(client, f"/instruments/{fleet['unit'].id}/usage")
    assert body == {
        "instrument_id": str(fleet["unit"].id),
        "asset_id": "TST-PA1",
        "has_usage": True,
        "covers_from": "2026-03-02",
        "covers_to": "2026-04-14",
        "total_hours": 22.0,
        "months": [
            # Downtime: Mon 2 pm to Wed 4 am (2 days), Thu 19 to Fri 20 March (Thursday and Friday morning: 1.5).
            {"month": "2026-03", "hours": 10.0, "reservations": 2, "repairs": 2, "downtime_days": 3.5},
            {"month": "2026-04", "hours": 12.0, "reservations": 1, "repairs": 1, "downtime_days": 0.0},
        ],
    }


def test_an_instrument_without_usage(client, fleet):
    body = _get(client, f"/instruments/{fleet['spare'].id}/usage")
    assert (body["asset_id"], body["has_usage"], body["covers_from"], body["months"]) == (None, False, None, [])


def test_repairs_per_100_hours_for_the_model(client, fleet):
    body = _get(client, f"/instrument-models/{fleet['model_id']}/usage-reliability")
    assert body == {
        "model_id": str(fleet["model_id"]),
        "instruments": 2,
        "instruments_with_usage": 1,
        "instruments_without_usage": [
            {"id": str(fleet["spare"].id), "name": "Invented Usage Unit P2", "serial_number": "TST-P002"}
        ],
        "covers_from": "2026-03-02",
        "covers_to": "2026-04-14",
        "hours": 22.0,
        "repairs": 3,
        "repairs_per_100_hours": 13.64,
        "withheld": None,
        "min_repairs": 3,
    }


def test_booked_hours_in_a_repairs_downtime(client, fleet):
    body = _get(client, f"/reports/{fleet['repair'].id}/booked-hours")
    assert body == {
        "report_id": str(fleet["repair"].id),
        "known": True,
        "reason": None,
        "window_from": "2026-03-02T12:00:00",
        "window_to": "2026-03-04T12:00:00",
        "booked_hours": 6.0,  # 4 of the 8 hours on 2 March, and 2 on 3 March
        "booked_reservations": 2,
        "not_counted_hours": 1.0,
        "partly_covered": False,
    }


def test_booked_hours_unknown_for_a_report_without_downtime(client, fleet, db_session):
    report = add_report(db_session, fleet["unit"], date(2026, 3, 25))
    body = _get(client, f"/reports/{report.id}/booked-hours")
    assert (body["known"], body["reason"], body["window_from"], body["booked_hours"]) == (
        False, "not_a_repair_or_no_downtime", None, None
    )


def test_the_not_counted_setting_reaches_the_figures(client, fleet, monkeypatch):
    monkeypatch.setattr(router_module, "_not_counted", lambda: frozenset({"completed"}))
    usage = _get(client, f"/instruments/{fleet['unit'].id}/usage")
    assert usage["total_hours"] == 21.0  # the Completed 2 hours drop out, the Cancelled hour now counts
    booked = _get(client, f"/reports/{fleet['repair'].id}/booked-hours")
    assert (booked["booked_hours"], booked["not_counted_hours"]) == (5.0, 2.0)


@pytest.mark.parametrize("path", FIGURE_PATHS)
def test_unknown_ids_are_404_and_bad_ids_422(client, path):
    name = path.split("{")[1].split("}")[0]
    assert client.get(path.replace("{" + name + "}", str(uuid.uuid4()))).status_code == 404
    assert client.get(path.replace("{" + name + "}", "not-a-uuid")).status_code == 422


def test_the_figures_only_read_so_they_are_not_editor_only():
    assert not {("GET", path) for path in FIGURE_PATHS} & router_module.EDITOR_ONLY_PATHS
    assert all(method != "GET" for method, _path in router_module.EDITOR_ONLY_PATHS)
