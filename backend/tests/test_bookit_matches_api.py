"""Instrument list suggestions, confirming and clearing matches, the matches list and the unmatched list (SL-237,
AC-04, AC-05, AC-05a). Invented data only."""
from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import func, select

from app.models import BookitReservation, Instrument
from tests.conftest import TestSessionLocal
from tests.test_bookit_import import (
    INSTRUMENT_LIST_HEADINGS,
    RESERVATION_HEADINGS,
    csv_bytes,
    listed,
    reservation,
)
from tests.test_bookit_upload_api import add_instrument, stored, upload

SUGGEST = "/bookit/instrument-list/suggestions"


def suggest(client, rows, headings=INSTRUMENT_LIST_HEADINGS):
    response = client.post(SUGGEST, files={"file": ("list.csv", csv_bytes(headings, rows), "text/csv")})
    assert response.status_code == 200, response.text
    return response.json()


def by_asset(body):
    return {item["asset_id"]: item for item in body["items"]}


def asset_ids() -> dict[str, str | None]:
    with TestSessionLocal() as db:
        return dict(db.execute(select(Instrument.serial_number, Instrument.bookit_asset_id)).all())


# --- Suggestions ---------------------------------------------------------------------------------------------


def test_suggestions_by_serial_by_name_several_none_and_matched(client):
    serial = add_instrument("TST-S001", name="Invented Sorter")
    named = add_instrument("TST-S002", name="Invented  Cytometer Room 3")
    add_instrument("TST-S003", name="Invented Twin")
    add_instrument("TST-S004", name="invented twin")
    done = add_instrument("TST-S005", "TST-A005", name="Invented Done")
    before = asset_ids()
    body = suggest(client, [
        listed("TST-A001", "Another BookitLab Name", " tst-s 001 "),
        listed("TST-A002", "invented cytometer room 3", "TST-NOPE"),
        listed("TST-A003", "Invented Twin"),
        listed("TST-A004", "Invented Nothing Like It", ""),
        listed("TST-A005", "Invented Done"),
        listed("TST-A001", "A Repeat Of A001", "TST-S002"),
        listed("", "Invented No Asset"),
        listed("TST-A009", ""),
    ])
    assert (body["rows_read"], body["skipped_invalid"]) == (8, 2)
    assert body["counts"] == {"suggested": 2, "unmatched": 2, "matched": 1}
    items = by_asset(body)
    assert items["TST-A001"] == {
        "asset_id": "TST-A001", "bookit_name": "Another BookitLab Name", "brand_barcode_number": "tst-s 001",
        "state": "suggested", "by": "serial", "reason": None,
        "instrument": {"id": str(serial.id), "name": "Invented Sorter", "serial_number": "TST-S001"},
    }
    assert (items["TST-A002"]["state"], items["TST-A002"]["by"], items["TST-A002"]["instrument"]["id"]) == (
        "suggested", "name", str(named.id)
    )
    assert (items["TST-A003"]["state"], items["TST-A003"]["reason"], items["TST-A003"]["instrument"]) == (
        "unmatched", "several", None
    )
    assert (items["TST-A004"]["reason"], items["TST-A004"]["brand_barcode_number"]) == ("none", None)
    assert (items["TST-A005"]["state"], items["TST-A005"]["instrument"]["id"], items["TST-A005"]["by"]) == (
        "matched", str(done.id), None
    )
    # Order: suggested, unmatched, matched; by BookitLab name within each.
    assert [item["asset_id"] for item in body["items"]] == ["TST-A001", "TST-A002", "TST-A004", "TST-A003", "TST-A005"]
    # Nothing is stored (AC-05a, plan D-4).
    assert asset_ids() == before
    with TestSessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(BookitReservation)) == 0


def test_serial_suggestion_wins_over_a_name_suggestion_for_the_same_instrument(client):
    unit = add_instrument("TST-S010", name="Invented Shared Name")
    body = by_asset(suggest(client, [
        listed("TST-A010", "Invented Shared Name"),
        listed("TST-A011", "Other Name", "TST-S010"),
    ]))
    assert (body["TST-A011"]["state"], body["TST-A011"]["by"], body["TST-A011"]["instrument"]["id"]) == (
        "suggested", "serial", str(unit.id)
    )
    assert (body["TST-A010"]["state"], body["TST-A010"]["reason"], body["TST-A010"]["instrument"]) == (
        "unmatched", "several", None
    )


def test_two_suggestions_of_the_same_kind_for_one_instrument_both_become_several(client):
    add_instrument("TST-S020", name="Invented Popular")
    add_instrument("TST-S021", name="Invented Other")
    body = suggest(client, [
        listed("TST-A020", "Name One", "TST-S020"),
        listed("TST-A021", "Name Two", "tst-s020"),
        listed("TST-A022", "Invented Other"),
        listed("TST-A023", "INVENTED OTHER"),
    ])
    assert body["counts"] == {"suggested": 0, "unmatched": 4, "matched": 0}
    assert {item["reason"] for item in body["items"]} == {"several"}


def test_an_instrument_already_matched_is_not_suggested_again(client):
    add_instrument("TST-S030", "TST-A030", name="Invented Taken")
    body = by_asset(suggest(client, [listed("TST-A031", "Invented Taken", "TST-S030")]))
    assert (body["TST-A031"]["state"], body["TST-A031"]["reason"]) == ("unmatched", "none")


def test_the_instrument_list_without_a_barcode_column_and_with_an_over_long_asset_id(client):
    unit = add_instrument("TST-S040", name="Invented Only Name")
    body = suggest(client, [["TST-A040", "Invented Only Name"], ["A" * 65, "Invented Long"]],
                   headings=["bookitlab asset id", "NAME"])
    assert body["skipped_invalid"] == 1
    assert body["items"][0]["instrument"]["id"] == str(unit.id) and body["items"][0]["brand_barcode_number"] is None


def test_suggestions_errors(client):
    response = client.post(SUGGEST, files={"file": ("list.csv", csv_bytes(["Name", "Invented"], []), "text/csv")})
    assert response.status_code == 422 and "Bookitlab Asset ID" in response.json()["detail"]
    response = client.post(SUGGEST, files={"file": ("list.xls", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "x")})
    assert response.status_code == 415
    assert client.post(SUGGEST, data={"x": "y"}).status_code == 422


# --- Confirm, change and clear -------------------------------------------------------------------------------


def test_confirm_moves_the_reservations_and_counts_hours(client):
    """AC-05: unmatched reservations are kept and count once the match is set."""
    unit = add_instrument("TST-S050")
    upload(client, csv_bytes(RESERVATION_HEADINGS, [
        reservation(id="TST-R1", asset="TST-A050", duration="2"),
        reservation(id="TST-R2", asset="TST-A050", duration="1.25"),
        reservation(id="TST-R3", asset="TST-A050", duration="5", status="Rejected"),
        reservation(id="TST-R4", asset="TST-A051", duration="1"),
    ]))
    unmatched = client.get("/bookit/unmatched").json()
    assert [item["asset_id"] for item in unmatched] == ["TST-A050", "TST-A051"]

    response = client.put(f"/bookit/matches/{unit.id}", json={"asset_id": "  TST-A050 "})
    assert response.status_code == 200, response.text
    assert response.json() == {
        "instrument_id": str(unit.id), "name": unit.name, "serial_number": "TST-S050", "asset_id": "TST-A050",
        "reservations": 3, "hours": 3.25,
    }
    assert {row.bookit_id: row.instrument_id for row in stored().values()} == {
        "TST-R1": unit.id, "TST-R2": unit.id, "TST-R3": unit.id, "TST-R4": None
    }
    assert [item["asset_id"] for item in client.get("/bookit/unmatched").json()] == ["TST-A051"]

    # Changing the match: the previous Asset ID's reservations become unmatched again.
    response = client.put(f"/bookit/matches/{unit.id}", json={"asset_id": "TST-A051"})
    assert (response.json()["reservations"], response.json()["hours"]) == (1, 1.0)
    assert {row.bookit_id: row.instrument_id for row in stored().values()} == {
        "TST-R1": None, "TST-R2": None, "TST-R3": None, "TST-R4": unit.id
    }

    # A later upload sets the instrument from the current match.
    upload(client, csv_bytes(RESERVATION_HEADINGS, [reservation(id="TST-R5", asset="TST-A051")]))
    assert stored()["TST-R5"].instrument_id == unit.id


def test_setting_the_same_asset_id_again_is_a_no_op(client):
    unit = add_instrument("TST-S060", "TST-A060")
    response = client.put(f"/bookit/matches/{unit.id}", json={"asset_id": "TST-A060"})
    assert response.status_code == 200 and response.json()["reservations"] == 0
    assert asset_ids()["TST-S060"] == "TST-A060"


def test_confirm_errors_in_order(client):
    unit = add_instrument("TST-S070")
    other = add_instrument("TST-S071", "TST-A071")
    unknown = uuid.uuid4()
    assert client.put(f"/bookit/matches/{unknown}", json={"asset_id": ""}).status_code == 404
    assert client.put(f"/bookit/matches/{unit.id}", json={"asset_id": "   "}).status_code == 422
    response = client.put(f"/bookit/matches/{unit.id}", json={"asset_id": "A" * 65})
    assert response.status_code == 422 and "64" in response.json()["detail"]
    response = client.put(f"/bookit/matches/{unit.id}", json={"asset_id": "TST-A071"})
    assert response.status_code == 409
    assert response.json()["instrument_id"] == str(other.id) and "Clear that match first" in response.json()["detail"]
    assert asset_ids()["TST-S070"] is None


def test_a_race_on_the_unique_asset_id_is_a_409(client, monkeypatch):
    from app.services import bookit_import as svc

    unit = add_instrument("TST-S080")
    other = add_instrument("TST-S081", "TST-A081")
    calls = iter([None, other.id])
    monkeypatch.setattr(svc, "_holder", lambda *_args: next(calls))
    response = client.put(f"/bookit/matches/{unit.id}", json={"asset_id": "TST-A081"})
    assert response.status_code == 409 and response.json()["instrument_id"] == str(other.id)

    calls = iter([None, None])
    response = client.put(f"/bookit/matches/{unit.id}", json={"asset_id": "TST-A081"})
    assert response.status_code == 409 and "Try again" in response.json()["detail"]
    assert asset_ids()["TST-S080"] is None


def test_clear_keeps_the_reservations_unmatched(client):
    unit = add_instrument("TST-S090", "TST-A090")
    upload(client, csv_bytes(RESERVATION_HEADINGS, [reservation(id="TST-R1", asset="TST-A090")]))
    assert stored()["TST-R1"].instrument_id == unit.id
    assert client.delete(f"/bookit/matches/{unit.id}").status_code == 204
    assert asset_ids()["TST-S090"] is None
    assert stored()["TST-R1"].instrument_id is None
    assert client.delete(f"/bookit/matches/{unit.id}").status_code == 204  # also when it had none
    assert client.delete(f"/bookit/matches/{uuid.uuid4()}").status_code == 404
    assert client.get("/bookit/unmatched").json()[0]["asset_id"] == "TST-A090"


# --- Lists ---------------------------------------------------------------------------------------------------


def test_matches_list_by_instrument_name_with_counted_hours(client):
    zeta = add_instrument("TST-S100", "TST-A100", name="Invented Zeta")
    alpha = add_instrument("TST-S101", "TST-A101", name="Invented Alpha")
    add_instrument("TST-S102", name="Invented Not Matched")
    upload(client, csv_bytes(RESERVATION_HEADINGS, [
        reservation(id="TST-R1", asset="TST-A100", duration="4"),
        reservation(id="TST-R2", asset="TST-A100", duration="3", status="CANCELLED"),
    ]))
    body = client.get("/bookit/matches").json()
    assert [item["instrument_id"] for item in body] == [str(alpha.id), str(zeta.id)]
    assert (body[0]["reservations"], body[0]["hours"]) == (0, 0.0)
    assert (body[1]["reservations"], body[1]["hours"], body[1]["asset_id"]) == (2, 4.0, "TST-A100")


def test_unmatched_list_names_most_hours_first_and_the_newest_name(client):
    upload(client, csv_bytes(RESERVATION_HEADINGS, [
        reservation(id="TST-R1", asset="TST-A200", name="Invented Old Name", modified="01/05/2026 10:00",
                    start="01/06/2026 09:00", end="01/06/2026 10:00", duration="1"),
        reservation(id="TST-R2", asset="TST-A200", name="Invented New Name", modified="02/05/2026 10:00",
                    start="03/06/2026 09:00", end="03/06/2026 12:00", duration="3"),
        reservation(id="TST-R3", asset="TST-A200", name="Invented Blank Date", modified="",
                    start="09/06/2026 09:00", end="09/06/2026 10:00", duration="9", status="No-Show"),
        reservation(id="TST-R4", asset="TST-A201", name="Invented Busy", duration="20"),
        reservation(id="TST-R5", asset="TST-A202", name="Invented Undated A", modified="",
                    start="01/06/2026 09:00", end="01/06/2026 10:00", duration="1"),
        reservation(id="TST-R6", asset="TST-A202", name="Invented Undated B", modified="",
                    start="02/06/2026 09:00", end="02/06/2026 10:00", duration="1"),
    ]))
    add_instrument("TST-S299", "TST-A299")
    body = client.get("/bookit/unmatched").json()
    assert [item["asset_id"] for item in body] == ["TST-A201", "TST-A200", "TST-A202"]
    assert body[1] == {
        "asset_id": "TST-A200", "instrument_name": "Invented New Name", "reservations": 3, "hours": 4.0,
        "first_start": "2026-06-01T09:00:00", "last_end": "2026-06-09T10:00:00",
    }
    assert body[2]["instrument_name"] == "Invented Undated B"
    assert Decimal(str(body[0]["hours"])) == Decimal("20")
