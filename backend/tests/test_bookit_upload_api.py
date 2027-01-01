"""POST /bookit/reservations/upload (SL-237, AC-01 to AC-03, AC-05, R-4): counts, the AC-02 upsert, status values,
the error order and nothing stored on an error. Invented data only."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models import BookitReservation, Instrument
from app.routers import bookit_usage as router_module
from app.services import bookit_import as svc
from tests.conftest import TestSessionLocal
from tests.test_bookit_import import (
    INSTRUMENT_LIST_HEADINGS,
    RESERVATION_HEADINGS,
    csv_bytes,
    listed,
    reservation,
    with_padding_member,
    xlsx_bytes,
)

URL = "/bookit/reservations/upload"


def upload(client, body: bytes, name: str = "invented.csv"):
    return client.post(URL, files={"file": (name, body, "application/octet-stream")})


def stored() -> dict[str, BookitReservation]:
    with TestSessionLocal() as db:
        return {row.bookit_id: row for row in db.scalars(select(BookitReservation))}


def add_instrument(serial: str, asset_id: str | None = None, name: str | None = None) -> Instrument:
    with TestSessionLocal() as db:
        unit = Instrument(name=name or f"Invented Unit {serial}", model="Invented Model Z", serial_number=serial,
                          bookit_asset_id=asset_id)
        db.add(unit)
        db.commit()
        db.refresh(unit)
        return unit


def test_upload_counts_and_stores_the_kept_columns(client):
    unit = add_instrument("TST-S001", "TST-A001")
    rows = [
        reservation(id="TST-R1"),
        reservation(id="TST-R2", start="02/06/2026 08:00", end="02/06/2026 18:00", duration="10"),
        reservation(id="TST-R3", asset="TST-A099", status="Cancelled", start="03/06/2026 09:00",
                    end="03/06/2026 10:00", duration="1"),
        reservation(id="TST-R4", asset="TST-A099", status="cancelled", start="04/06/2026 09:00",
                    end="04/06/2026 10:00", duration="1"),
        reservation(id="TST-R5", asset="TST-A098", start="05/06/2026 09:00", end="05/06/2026 10:00", duration="1"),
        reservation(id="TST-R6", end="01/01/2026 00:00"),
        [""] * len(RESERVATION_HEADINGS),
    ]
    response = upload(client, csv_bytes(RESERVATION_HEADINGS, rows))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["rows_read"] == 6  # the empty row is not counted
    assert (body["added"], body["updated"], body["skipped"], body["skipped_unchanged"], body["skipped_invalid"]) == (
        5, 0, 1, 0, 1
    )
    assert body["invalid_rows"] == [{"row": 7, "reason": "end_before_start"}]
    assert (body["unmatched_rows"], body["unmatched_assets"]) == (3, 2)
    assert body["covers_from"] == "2026-06-01T09:00:00" and body["covers_to"] == "2026-06-05T10:00:00"
    assert body["status_values"] == [
        {"status": "Approved", "rows": 3, "counted": True, "new": True},
        {"status": "Cancelled", "rows": 2, "counted": False, "new": True},
    ]
    rows_stored = stored()
    first = rows_stored["TST-R1"]
    assert first.instrument_id == unit.id and rows_stored["TST-R3"].instrument_id is None
    assert first.start_at == datetime(2026, 6, 1, 9, 0) and first.duration_hours == Decimal("2.50")
    assert (first.equipment_id, first.service_group, first.service_group_id, first.usage_count) == (
        "TST-E01", "Invented Core Facility", "TST-G01", 1
    )
    assert first.record_date == datetime(2026, 5, 31, 10, 0) and first.last_modified_at == datetime(2026, 5, 31, 10, 0)


def test_reupload_unchanged_newer_and_older(client):
    """AC-02: same ID again updates only when Last Modified At is newer; overlapping exports never double-count."""
    upload(client, csv_bytes(RESERVATION_HEADINGS, [reservation(id="TST-R1"), reservation(id="TST-R2")]))
    before = stored()

    again = upload(client, csv_bytes(RESERVATION_HEADINGS, [reservation(id="TST-R1"), reservation(id="TST-R2")]))
    assert (again.json()["added"], again.json()["updated"], again.json()["skipped_unchanged"]) == (0, 0, 2)

    newer = reservation(id="TST-R1", modified="01/06/2026 12:00", duration="3", status="Completed")
    older = reservation(id="TST-R2", modified="30/05/2026 12:00", duration="9", status="Completed")
    extra = reservation(id="TST-R3")
    response = upload(client, csv_bytes(RESERVATION_HEADINGS, [newer, older, extra]))
    body = response.json()
    assert (body["added"], body["updated"], body["skipped_unchanged"], body["skipped"]) == (1, 1, 1, 1)
    after = stored()
    assert len(after) == 3
    assert after["TST-R1"].duration_hours == Decimal("3.00") and after["TST-R1"].status == "Completed"
    assert after["TST-R1"].updated_at > before["TST-R1"].updated_at
    assert after["TST-R1"].created_at == before["TST-R1"].created_at
    assert after["TST-R2"].duration_hours == Decimal("2.50") and after["TST-R2"].status == "Approved"
    assert after["TST-R2"].updated_at == before["TST-R2"].updated_at


def test_blank_last_modified_never_updates_and_a_stored_blank_is_updated_by_a_dated_row(client):
    upload(client, csv_bytes(RESERVATION_HEADINGS, [reservation(id="TST-R1", modified=""),
                                                    reservation(id="TST-R2")]))
    response = upload(client, csv_bytes(RESERVATION_HEADINGS, [
        reservation(id="TST-R1", modified="01/06/2026 12:00", duration="4"),
        reservation(id="TST-R2", modified="", duration="5"),
    ]))
    assert (response.json()["updated"], response.json()["skipped_unchanged"]) == (1, 1)
    after = stored()
    assert after["TST-R1"].duration_hours == Decimal("4.00")
    assert after["TST-R2"].duration_hours == Decimal("2.50")


def test_the_same_id_twice_in_one_file_uses_the_newest(client):
    rows = [
        reservation(id="TST-R1", modified="01/06/2026 10:00", duration="1"),
        reservation(id="TST-R1", modified="03/06/2026 10:00", duration="3"),
        reservation(id="TST-R1", modified="02/06/2026 10:00", duration="2"),
        reservation(id="TST-R1", modified="", duration="7"),
    ]
    body = upload(client, csv_bytes(RESERVATION_HEADINGS, rows)).json()
    assert (body["rows_read"], body["added"], body["skipped_unchanged"]) == (4, 1, 3)
    assert stored()["TST-R1"].duration_hours == Decimal("3.00")


def test_invalid_rows_are_listed_up_to_fifty_in_sheet_order(client):
    rows = [reservation(id=f"TST-R{n}", duration="x") for n in range(55)] + [reservation(id="TST-OK")]
    body = upload(client, csv_bytes(RESERVATION_HEADINGS, rows)).json()
    assert body["skipped_invalid"] == 55 and body["added"] == 1
    assert len(body["invalid_rows"]) == 50
    assert body["invalid_rows"][0] == {"row": 2, "reason": "unreadable_duration"}
    assert [item["row"] for item in body["invalid_rows"]] == list(range(2, 52))


def test_status_values_new_and_counted_follow_the_setting(client, monkeypatch):
    upload(client, csv_bytes(RESERVATION_HEADINGS, [reservation(id="TST-R1", status="Approved")]))
    body = upload(client, csv_bytes(RESERVATION_HEADINGS, [
        reservation(id="TST-R2", status="APPROVED"),
        reservation(id="TST-R3", status="No Show"),
        reservation(id="TST-R4", status="Invented Pending"),
    ])).json()
    assert body["status_values"] == [
        {"status": "APPROVED", "rows": 1, "counted": True, "new": False},
        {"status": "Invented Pending", "rows": 1, "counted": True, "new": True},
        {"status": "No Show", "rows": 1, "counted": False, "new": True},
    ]
    monkeypatch.setattr(router_module, "_not_counted", lambda: frozenset({"invented pending"}))
    body = upload(client, csv_bytes(RESERVATION_HEADINGS, [reservation(id="TST-R5", status="Invented Pending"),
                                                           reservation(id="TST-R6", status="No Show")])).json()
    assert {item["status"]: item["counted"] for item in body["status_values"]} == {
        "Invented Pending": False, "No Show": True
    }


def test_default_not_counted_statuses_reach_the_service(client):
    assert router_module._not_counted() == frozenset({"cancelled", "canceled", "rejected", "no show", "no-show",
                                                      "noshow"})


def test_xlsx_is_refused_while_excel_uploads_are_off_and_nothing_is_stored(client):
    """The real default (owner, 2027-01-01): an .xlsx gets 415 pointing to .csv, on both upload endpoints."""
    assert svc.XLSX_ACCEPTED is False
    body = xlsx_bytes(("Sheet1", RESERVATION_HEADINGS, [reservation()]))
    response = upload(client, body, "invented.xlsx")
    assert response.status_code == 415 and ".csv" in response.json()["detail"]
    listing = client.post(
        "/bookit/instrument-list/suggestions",
        files={"file": ("invented.xlsx", xlsx_bytes(("Sheet1", INSTRUMENT_LIST_HEADINGS, [listed("TST-A001", "Invented Cytometer A")])), "application/octet-stream")},
    )
    assert listing.status_code == 415
    with TestSessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(BookitReservation)) == 0


def test_xlsx_workbook_with_the_instrument_list_and_the_reservations_on_two_sheets(client, monkeypatch):
    monkeypatch.setattr(svc, "XLSX_ACCEPTED", True)  # the reader, kept for when Excel uploads come back
    body = xlsx_bytes(
        ("Sheet1", INSTRUMENT_LIST_HEADINGS, [listed("TST-A001", "Invented Cytometer A", "TST-S001")]),
        ("Sheet2", RESERVATION_HEADINGS, [reservation(id=1001.0, start=datetime(2026, 6, 1, 9),
                                                      end=datetime(2026, 6, 1, 10), duration=1.0)]),
    )
    response = upload(client, body, "invented.xlsx")
    assert response.status_code == 200, response.text
    assert response.json()["added"] == 1 and "1001" in stored()
    suggestions = client.post("/bookit/instrument-list/suggestions",
                              files={"file": ("invented.xlsx", body, "application/octet-stream")})
    assert suggestions.status_code == 200 and suggestions.json()["rows_read"] == 1


def test_an_upload_of_only_invalid_rows_has_no_covered_period(client):
    body = upload(client, csv_bytes(RESERVATION_HEADINGS, [reservation(status="")])).json()
    assert (body["covers_from"], body["covers_to"], body["status_values"], body["added"]) == (None, None, [], 0)


def test_large_upload_is_stored_in_batches(client, monkeypatch):
    monkeypatch.setattr(svc, "_UPSERT_BATCH", 7)
    rows = [reservation(id=f"TST-R{n:03d}") for n in range(30)]
    assert upload(client, csv_bytes(RESERVATION_HEADINGS, rows)).json()["added"] == 30
    assert len(stored()) == 30


# --- Errors, in order: 413, 422, 415, 422, 422; nothing stored -----------------------------------------------


def _nothing_stored():
    with TestSessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(BookitReservation)) == 0


@pytest.mark.parametrize("url", [URL, "/bookit/instrument-list/suggestions"])
def test_413_comes_first_even_without_a_file_field(client, monkeypatch, url):
    monkeypatch.setattr(svc, "MAX_UPLOAD_BYTES", 100)
    response = client.post(url, data={"other": "x" * 200})
    assert response.status_code == 413 and "10 MB" in response.json()["detail"]
    response = client.post(url, files={"file": ("a.csv", b"," * 200, "text/csv")})
    assert response.status_code == 413
    _nothing_stored()


def test_413_for_a_chunked_body_without_a_declared_length(client, monkeypatch):
    monkeypatch.setattr(svc, "MAX_UPLOAD_BYTES", 100)

    def chunks():
        for _ in range(10):
            yield b"x" * 50

    response = client.post(URL, content=chunks(), headers={"content-type": "multipart/form-data; boundary=b"})
    assert response.status_code == 413
    _nothing_stored()


def test_422_without_a_file_field_or_with_an_empty_file(client):
    response = client.post(URL, data={"other": "x"})
    assert response.status_code == 422 and "`file`" in response.json()["detail"]
    response = upload(client, b"")
    assert response.status_code == 422 and "empty" in response.json()["detail"]
    _nothing_stored()


@pytest.mark.parametrize(
    "body", [b"\x00\x01binary", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64, b"PK\x03\x04broken"]
)
def test_415_for_a_file_that_is_not_xlsx_or_csv(client, body):
    response = upload(client, body)
    assert response.status_code == 415 and ".csv" in response.json()["detail"]
    _nothing_stored()


def test_415_for_an_xlsx_that_unpacks_past_the_limit(client, monkeypatch):
    monkeypatch.setattr(svc, "XLSX_ACCEPTED", True)
    monkeypatch.setattr(svc, "MAX_XLSX_UNPACKED_BYTES", 1024 * 1024)
    body = with_padding_member(xlsx_bytes(("Sheet1", RESERVATION_HEADINGS, [reservation()])), 2 * 1024 * 1024)
    response = upload(client, body, "invented.xlsx")
    assert response.status_code == 415 and ".csv" in response.json()["detail"]
    _nothing_stored()


def test_415_comes_before_the_heading_check_and_the_heading_check_before_the_row_limit(client, monkeypatch):
    monkeypatch.setattr(svc, "MAX_ROWS", 1)
    response = upload(client, csv_bytes(["ID", "Invented"], [["1", "2"], ["3", "4"]]))
    assert response.status_code == 422 and "Asset ID" in response.json()["detail"]
    response = upload(client, csv_bytes(RESERVATION_HEADINGS, [reservation(id="TST-R1"), reservation(id="TST-R2")]))
    assert response.status_code == 422 and "Split the export" in response.json()["detail"]
    _nothing_stored()


def test_a_database_error_stores_nothing(client, monkeypatch):
    real = svc._upsert

    def fail_after_first_batch(db, rows, matches):
        real(db, rows[:1], matches)
        raise RuntimeError("invented failure")

    monkeypatch.setattr(svc, "_upsert", fail_after_first_batch)
    with pytest.raises(RuntimeError):
        upload(client, csv_bytes(RESERVATION_HEADINGS, [reservation(id="TST-R1"), reservation(id="TST-R2")]))
    _nothing_stored()


def test_the_write_endpoints_are_listed_as_editor_only():
    assert router_module.EDITOR_ONLY_PATHS == {
        ("POST", "/bookit/reservations/upload"),
        ("POST", "/bookit/instrument-list/suggestions"),
        ("PUT", "/bookit/matches/{instrument_id}"),
        ("DELETE", "/bookit/matches/{instrument_id}"),
    }
    from app.main import app

    paths = app.openapi()["paths"]
    for method, path in router_module.EDITOR_ONLY_PATHS:
        assert method.lower() in paths[path]
