"""Privacy of the BookitLab uploads (SL-237, AC-09, AC-10, R-3): the dropped columns, filled with invented,
recognisable values, are not stored in any column of bookit_reservations or instruments, not returned and not
logged; the reservation model has no column for them; no file is kept in attachment storage."""
from __future__ import annotations

import logging
from pathlib import Path

import pytest
from sqlalchemy import inspect, text

from app.config import get_settings
from app.models import BookitReservation
from app.services import bookit_import
from tests.conftest import TestSessionLocal
from tests.test_bookit_import import (
    DROPPED_VALUES,
    INSTRUMENT_LIST_DROPPED,
    INSTRUMENT_LIST_HEADINGS,
    RESERVATION_HEADINGS,
    csv_bytes,
    listed,
    reservation,
    xlsx_bytes,
)
from tests.test_bookit_upload_api import add_instrument

FORBIDDEN = list(DROPPED_VALUES.values()) + list(INSTRUMENT_LIST_DROPPED.values())


def storage_files() -> set[Path]:
    folder = get_settings().attachment_storage_path
    return {path for path in folder.rglob("*") if path.is_file()} if folder.exists() else set()


def table_text(table: str) -> str:
    """Every column of every row, as one text, so no column is missed."""
    with TestSessionLocal() as db:
        return "\n".join(db.scalars(text(f"SELECT row_to_json(t)::text FROM {table} t")))


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_dropped_columns_are_never_stored_returned_or_logged(client, caplog, kind, monkeypatch, tmp_path):
    # Its own storage folder: the default one is shared by every test worker, so another file's uploads would show.
    monkeypatch.setattr(get_settings(), "attachment_storage_dir", str(tmp_path / "attachments"))
    # Excel uploads are off for now; the reader is still checked so it is safe when they come back.
    monkeypatch.setattr(bookit_import, "XLSX_ACCEPTED", True)
    caplog.set_level(logging.DEBUG)
    unit = add_instrument("TST-S001", name="Invented Cytometer A")
    rows = [reservation(id="TST-R1", asset="TST-A001"), reservation(id="TST-R2", asset="TST-A002", status="")]
    instrument_rows = [listed("TST-A001", "Invented Cytometer A", "TST-S001"), listed("TST-A003", "Invented Other")]
    if kind == "csv":
        reservations_file = csv_bytes(RESERVATION_HEADINGS, rows)
        list_file = csv_bytes(INSTRUMENT_LIST_HEADINGS, instrument_rows)
    else:
        reservations_file = xlsx_bytes(("Sheet2", RESERVATION_HEADINGS, rows))
        list_file = xlsx_bytes(("Sheet1", INSTRUMENT_LIST_HEADINGS, instrument_rows))
    before = storage_files()

    responses = [
        client.post("/bookit/instrument-list/suggestions", files={"file": ("list", list_file, "text/csv")}),
        client.put(f"/bookit/matches/{unit.id}", json={"asset_id": "TST-A001"}),
        client.post("/bookit/reservations/upload", files={"file": ("export", reservations_file, "text/csv")}),
        client.get("/bookit/matches"),
        client.get("/bookit/unmatched"),
    ]
    assert [response.status_code for response in responses] == [200] * 5
    assert responses[2].json()["added"] == 1 and responses[2].json()["skipped_invalid"] == 1

    stored_text = table_text("bookit_reservations") + table_text("instruments")
    assert "TST-R1" in stored_text and "Invented Core Facility" in stored_text  # kept columns are there
    logged = caplog.text + "\n".join(record.getMessage() for record in caplog.records)
    for value in FORBIDDEN:
        assert value not in stored_text
        for response in responses:
            assert value not in response.text
        assert value not in logged
    assert storage_files() == before


def test_an_error_message_never_quotes_a_cell_value(client):
    body = csv_bytes(RESERVATION_HEADINGS + ["Status"], [reservation() + ["Invented Booker 9"]])
    response = client.post("/bookit/reservations/upload", files={"file": ("export", body, "text/csv")})
    assert response.status_code == 422 and "Invented" not in response.text


def test_the_reservation_model_has_no_column_for_the_dropped_data():
    columns = {column.key.replace("_", "").lower() for column in inspect(BookitReservation).columns}
    for dropped in ("bookedby", "usergroup", "adgroup", "budgetid", "budget", "remarks", "accservice", "expert",
                    "contact"):
        assert not any(dropped in column for column in columns), dropped
