"""Reading the BookitLab files (SL-237, AC-01, AC-09, R-5): format by content, sheet pick, heading allowlist,
day-first times, durations, row-level reasons. All data is invented and built here; no fixture file is read.

The builders at the top are shared by the other test_bookit_* files."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import openpyxl
import pytest

from app.services import bookit_import as svc
from app.services.domain_errors import InvalidError

# The reservation export's heading row as BookitLab writes it (AC-01), Booked By twice.
RESERVATION_HEADINGS = [
    "ID", "Instrument Name", "Service Group", "Start Time", "End Time", "Status", "Record Date",
    "Cancelled Before (hh:mm:ss)", "Booked By", "User Group", "Remarks", "Number of Usages", "Last Modified At",
    "Acc.Service", "Duration (H)", "BudgetID", "EquipmentId", "AD Group", "Booked By", "Asset ID", "Service Group ID",
]
_RESERVATION_KEYS = [
    "id", "name", "group", "start", "end", "status", "record", "cancelled", "booked_by", "user_group", "remarks",
    "usages", "modified", "acc_service", "duration", "budget", "equipment", "ad_group", "booked_by_2", "asset",
    "group_id",
]
# Values of the dropped columns (AC-09): recognisable, invented, never to be stored, logged or returned.
DROPPED_VALUES = {
    "booked_by": "Invented Booker 7",
    "user_group": "Invented User Group 7",
    "remarks": "Invented Remark 7",
    "acc_service": "Invented Billing 7",
    "budget": "Invented Budget 7",
    "ad_group": "Invented AD Group 7",
    "booked_by_2": "Invented Booker 8",
}
_RESERVATION_DEFAULTS: dict[str, Any] = {
    "id": "TST-R0001",
    "name": "Invented Cytometer A",
    "group": "Invented Core Facility",
    "start": "01/06/2026 09:00",
    "end": "01/06/2026 11:30",
    "status": "Approved",
    "record": "31/05/2026 10:00",
    "cancelled": "",
    "usages": "1",
    "modified": "31/05/2026 10:00",
    "duration": "2.5",
    "equipment": "TST-E01",
    "asset": "TST-A001",
    "group_id": "TST-G01",
    **DROPPED_VALUES,
}

INSTRUMENT_LIST_HEADINGS = [
    "Bookitlab Asset ID", "Name", "Brand barcode number", "Instrument expert/s", "Contact person/s for Instrument",
    "Location",
]
INSTRUMENT_LIST_DROPPED = {"expert": "Invented Expert 7", "contact": "Invented Contact 7", "location": "Invented Room 7"}


def reservation(**values: Any) -> list[Any]:
    """One reservation row in RESERVATION_HEADINGS order; any key of _RESERVATION_KEYS can be overridden."""
    unknown = set(values) - set(_RESERVATION_KEYS)
    assert not unknown, unknown
    merged = {**_RESERVATION_DEFAULTS, **values}
    return [merged.get(key, "") for key in _RESERVATION_KEYS]


def listed(asset: str, name: str, barcode: str | None = None) -> list[Any]:
    """One instrument list row in INSTRUMENT_LIST_HEADINGS order."""
    return [asset, name, barcode, INSTRUMENT_LIST_DROPPED["expert"], INSTRUMENT_LIST_DROPPED["contact"],
            INSTRUMENT_LIST_DROPPED["location"]]


def csv_bytes(headings: list[str], rows: list[list[Any]], delimiter: str = ",", encoding: str = "utf-8") -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=delimiter, lineterminator="\r\n")
    writer.writerow(headings)
    for row in rows:
        writer.writerow(["" if value is None else value for value in row])
    return out.getvalue().encode(encoding)


def xlsx_bytes(*sheets: tuple[str, list[str], list[list[Any]]], blank_rows_above: int = 0) -> bytes:
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    for title, headings, rows in sheets:
        sheet = workbook.create_sheet(title)
        for _ in range(blank_rows_above):
            sheet.append([])
        sheet.append(headings)
        for row in rows:
            sheet.append(row)
    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue()


def read_reservations(body: bytes) -> list[svc.RawRow]:
    return svc.read_table(body, svc.RESERVATION_NEEDED, svc.RESERVATION_KEPT)


# --- Headings ------------------------------------------------------------------------------------------------


def test_every_missing_needed_heading_is_named():
    headings = [h for h in RESERVATION_HEADINGS if h not in ("Asset ID", "Duration (H)", "Last Modified At")]
    with pytest.raises(InvalidError) as error:
        read_reservations(csv_bytes(headings, []))
    message = str(error.value)
    for heading in ("Asset ID", "Duration (H)", "Last Modified At"):
        assert heading in message
    assert "Status" not in message


def test_column_order_heading_case_and_spaces_do_not_matter():
    headings = ["  asset   id ", "DURATION (H)", "status", "end time", "Start  Time", "last modified at",
                "instrument name", "id"]
    body = csv_bytes(headings, [["TST-A009", "1,5", "Approved", "02/06/2026 10:30", "02/06/2026 09:00",
                                 "01/06/2026 08:00", "Invented Unit", "TST-R9"]])
    [(number, cells)] = read_reservations(body)
    assert number == 2
    assert cells["asset_id"] == "TST-A009" and cells["bookit_id"] == "TST-R9" and cells["duration_hours"] == "1,5"


def test_both_booked_by_columns_are_fine_and_only_allowlisted_cells_are_taken():
    [(_, cells)] = read_reservations(csv_bytes(RESERVATION_HEADINGS, [reservation()]))
    assert set(cells) == set(svc.RESERVATION_NEEDED) | set(svc.RESERVATION_KEPT)
    for value in DROPPED_VALUES.values():
        assert value not in cells.values()


def test_a_needed_heading_twice_is_refused_by_name():
    with pytest.raises(InvalidError, match=r"more than once: Status\."):
        read_reservations(csv_bytes(RESERVATION_HEADINGS + ["STATUS"], []))


def test_a_kept_heading_twice_uses_its_first_column():
    body = csv_bytes(RESERVATION_HEADINGS + ["EquipmentId"], [reservation() + ["TST-E99"]])
    [(_, cells)] = read_reservations(body)
    assert cells["equipment_id"] == "TST-E01"


def test_the_heading_row_is_the_first_non_empty_row_within_ten():
    body = b"\r\n,,,\r\n" + csv_bytes(RESERVATION_HEADINGS, [reservation(), [""] * 21, reservation(id="TST-R2")])
    rows = read_reservations(body)
    assert [number for number, _ in rows] == [4, 6]  # the empty data row is left out, not counted


def test_no_heading_row_within_ten_rows():
    with pytest.raises(InvalidError, match="No heading row"):
        read_reservations(b"\r\n" * 10 + csv_bytes(RESERVATION_HEADINGS, []))
    with pytest.raises(InvalidError, match="No heading row"):
        read_reservations(b" \r\n")


def test_more_than_max_rows_is_refused(monkeypatch):
    monkeypatch.setattr(svc, "MAX_ROWS", 3)
    rows = [reservation(id=f"TST-R{n}") for n in range(4)]
    with pytest.raises(InvalidError, match="Split the export"):
        read_reservations(csv_bytes(RESERVATION_HEADINGS, rows))
    assert len(read_reservations(csv_bytes(RESERVATION_HEADINGS, rows[:3]))) == 3


# --- Format by content ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("delimiter", [",", ";", "\t"])
def test_csv_delimiter_is_sniffed_from_the_heading_line(delimiter):
    [(_, cells)] = read_reservations(csv_bytes(RESERVATION_HEADINGS, [reservation()], delimiter=delimiter))
    assert cells["asset_id"] == "TST-A001"


def test_csv_with_a_bom_and_windows_1255_text():
    utf8 = codecs_bom() + csv_bytes(RESERVATION_HEADINGS, [reservation(name="Invented ציטומטר")])
    [(_, cells)] = read_reservations(utf8)
    assert cells["instrument_name"] == "Invented ציטומטר"
    hebrew = csv_bytes(RESERVATION_HEADINGS, [reservation(name="Invented ציטומטר")], encoding="cp1255")
    [(_, cells)] = read_reservations(hebrew)
    assert cells["instrument_name"] == "Invented ציטומטר"


def codecs_bom() -> bytes:
    return b"\xef\xbb\xbf"


@pytest.mark.parametrize(
    "body",
    [
        b"\x00\x01\x02binary\x03",  # control characters
        b"\xff\xfe\x00I\x00D",  # UTF-16: NUL bytes
        b"\x81\x8a\xca\xfe\xff",  # undecodable as UTF-8 and as Windows-1255
        b"PK\x03\x04 not a real zip",
    ],
)
def test_unreadable_files_are_unsupported(body):
    with pytest.raises(svc.UnsupportedFileError, match=r"\.xlsx or \.csv"):
        read_reservations(body)


def test_old_excel_is_refused_with_a_hint():
    with pytest.raises(svc.UnsupportedFileError, match=r"Save the export as \.xlsx or \.csv"):
        read_reservations(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64)


def test_a_zip_that_is_not_a_workbook_is_unsupported():
    out = io.BytesIO()
    import zipfile

    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("hello.txt", "invented")
    with pytest.raises(svc.UnsupportedFileError):
        read_reservations(out.getvalue())


def test_an_empty_file_is_refused():
    with pytest.raises(InvalidError, match="empty"):
        read_reservations(b"")


def test_a_csv_field_over_the_parser_limit_is_a_422_naming_the_row():
    body = csv_bytes(RESERVATION_HEADINGS, [reservation(remarks="x" * 200_000)])
    with pytest.raises(InvalidError, match="row 2") as error:
        read_reservations(body)
    assert "x" * 20 not in str(error.value)


# --- .xlsx ---------------------------------------------------------------------------------------------------


def test_xlsx_date_cells_numeric_ids_and_number_durations():
    row = reservation(
        id=1234.0, asset=5678, start=datetime(2026, 6, 1, 9, 0), end=datetime(2026, 6, 1, 11, 30),
        modified=datetime(2026, 5, 31, 10, 0), record=date(2026, 5, 31), duration=2.5, usages=3,
    )
    [(number, cells)] = read_reservations(xlsx_bytes(("Sheet1", RESERVATION_HEADINGS, [row])))
    assert number == 2
    parsed = svc._reservation(number, cells)
    assert isinstance(parsed, svc._Reservation)
    assert parsed.bookit_id == "1234" and parsed.asset_id == "5678"
    assert parsed.start_at == datetime(2026, 6, 1, 9, 0) and parsed.record_date == datetime(2026, 5, 31)
    assert parsed.duration_hours == Decimal("2.50") and parsed.usage_count == 3


def test_xlsx_heading_row_below_blank_rows_and_sheet_row_numbers():
    body = xlsx_bytes(("Sheet1", RESERVATION_HEADINGS, [reservation(), [None] * 21, reservation(id="TST-R2")]),
                      blank_rows_above=2)
    assert [number for number, _ in read_reservations(body)] == [4, 6]


def test_xlsx_the_first_worksheet_with_every_needed_heading_is_used():
    body = xlsx_bytes(
        ("Sheet1", INSTRUMENT_LIST_HEADINGS, [listed("TST-A001", "Invented Unit", "TST-S1")]),
        ("Sheet2", RESERVATION_HEADINGS, [reservation()]),
    )
    [(_, cells)] = read_reservations(body)
    assert cells["bookit_id"] == "TST-R0001"
    [(_, cells)] = svc.read_table(body, svc.INSTRUMENT_LIST_NEEDED, svc.INSTRUMENT_LIST_KEPT)
    assert cells == {"asset_id": "TST-A001", "name": "Invented Unit", "brand_barcode_number": "TST-S1"}


def test_xlsx_with_no_fitting_worksheet_names_what_the_first_one_misses():
    body = xlsx_bytes(("Sheet1", ["ID", "Status", "Invented"], []), ("Sheet2", INSTRUMENT_LIST_HEADINGS, []))
    with pytest.raises(InvalidError) as error:
        read_reservations(body)
    assert "Asset ID" in str(error.value) and "Start Time" in str(error.value)
    assert "Status" not in str(error.value)


def test_xlsx_with_no_heading_row_at_all():
    workbook = openpyxl.Workbook()
    out = io.BytesIO()
    workbook.save(out)
    with pytest.raises(InvalidError, match="No heading row"):
        read_reservations(out.getvalue())


def test_xlsx_a_needed_heading_twice_is_refused():
    body = xlsx_bytes(("Sheet1", RESERVATION_HEADINGS + ["asset id"], []))
    with pytest.raises(InvalidError, match="more than once: Asset ID"):
        read_reservations(body)


def test_xlsx_too_many_rows(monkeypatch):
    monkeypatch.setattr(svc, "MAX_ROWS", 2)
    body = xlsx_bytes(("Sheet1", RESERVATION_HEADINGS, [reservation(id=f"TST-R{n}") for n in range(3)]))
    with pytest.raises(InvalidError, match="Split the export"):
        read_reservations(body)


def with_padding_member(body: bytes, unpacked_bytes: int, extra_members: int = 0) -> bytes:
    """The workbook plus a highly compressed padding member of one repeated character (and empty members)."""
    import zipfile

    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(body)) as source, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            target.writestr(info, source.read(info))
        target.writestr("xl/invented-padding.xml", "a" * unpacked_bytes)
        for n in range(extra_members):
            target.writestr(f"xl/invented-{n}.xml", "")
    return out.getvalue()


def test_xlsx_that_unpacks_past_the_limit_is_refused_before_openpyxl_opens_it(monkeypatch):
    monkeypatch.setattr(svc, "MAX_XLSX_UNPACKED_BYTES", 1024 * 1024)
    body = with_padding_member(xlsx_bytes(("Sheet1", RESERVATION_HEADINGS, [reservation()])), 2 * 1024 * 1024)
    assert len(body) < 100_000  # highly compressed

    opened: list[object] = []
    monkeypatch.setattr(svc.openpyxl, "load_workbook", lambda *args, **kwargs: opened.append(args))
    with pytest.raises(svc.UnsupportedFileError, match=r"\.xlsx or \.csv") as error:
        read_reservations(body)
    assert opened == []  # refused before openpyxl was asked to open it
    assert "a" * 20 not in str(error.value)


def test_xlsx_whose_non_sheet_parts_unpack_past_their_limit_is_refused(monkeypatch):
    """openpyxl loads every part but the worksheets whole (the shared strings above all), so those parts have their
    own, lower limit, under the total one."""
    monkeypatch.setattr(svc, "MAX_XLSX_NON_SHEET_BYTES", 1024 * 1024)
    body = with_padding_member(xlsx_bytes(("Sheet1", RESERVATION_HEADINGS, [reservation()])), 2 * 1024 * 1024)
    assert 2 * 1024 * 1024 < svc.MAX_XLSX_UNPACKED_BYTES
    opened: list[object] = []
    monkeypatch.setattr(svc.openpyxl, "load_workbook", lambda *args, **kwargs: opened.append(args))
    with pytest.raises(svc.UnsupportedFileError):
        read_reservations(body)
    assert opened == []


def test_a_large_worksheet_does_not_count_toward_the_non_sheet_limit(monkeypatch):
    """Worksheets are streamed, so a sheet bigger than the non-sheet limit is still read."""
    rows = [reservation(id=f"TST-R{n:05d}") for n in range(400)]
    body = xlsx_bytes(("Sheet1", RESERVATION_HEADINGS, rows))
    import zipfile

    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        sheet_size = archive.getinfo("xl/worksheets/sheet1.xml").file_size
        other_size = sum(i.file_size for i in archive.infolist() if i.filename != "xl/worksheets/sheet1.xml")
    monkeypatch.setattr(svc, "MAX_XLSX_NON_SHEET_BYTES", other_size + 1)
    assert sheet_size > other_size + 1
    assert len(read_reservations(body)) == 400


def _rewritten(body: bytes, replace: dict[str, bytes | None] | None = None, add: dict[str, bytes] | None = None) -> bytes:
    """The workbook with some members replaced (None drops one) and some added."""
    import zipfile

    replace = replace or {}
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(body)) as source, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            if info.filename in replace:
                if replace[info.filename] is not None:
                    target.writestr(info.filename, replace[info.filename])
                continue
            target.writestr(info, source.read(info))
        for name, data in (add or {}).items():
            target.writestr(name, data)
    return out.getvalue()


def _content_types(body: bytes) -> str:
    import zipfile

    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        return archive.read("[Content_Types].xml").decode()


def _refused_before_openpyxl(monkeypatch, body: bytes) -> None:
    opened: list[object] = []
    monkeypatch.setattr(svc.openpyxl, "load_workbook", lambda *args, **kwargs: opened.append(args))
    with pytest.raises(svc.UnsupportedFileError):
        read_reservations(body)
    assert opened == []


def test_xlsx_without_a_content_types_list_is_refused(monkeypatch):
    body = _rewritten(xlsx_bytes(("Sheet1", RESERVATION_HEADINGS, [reservation()])), {"[Content_Types].xml": None})
    _refused_before_openpyxl(monkeypatch, body)


def test_xlsx_with_an_oversized_content_types_list_is_refused(monkeypatch):
    body = xlsx_bytes(("Sheet1", RESERVATION_HEADINGS, [reservation()]))
    types = _content_types(body).replace("</Types>", "<!--" + "x" * (svc.MAX_CONTENT_TYPES_BYTES + 1) + "--></Types>")
    _refused_before_openpyxl(monkeypatch, _rewritten(body, {"[Content_Types].xml": types.encode()}))


SHEET_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"


@pytest.mark.parametrize("slash", ["/", ""])
def test_shared_strings_also_declared_as_a_worksheet_still_count(monkeypatch, slash):
    """A second declaration of the shared strings as a worksheet must not take them out of the count (openpyxl still
    finds and loads them whole), with or without the leading slash."""
    monkeypatch.setattr(svc, "MAX_XLSX_NON_SHEET_BYTES", 1024 * 1024)
    body = xlsx_bytes(("Sheet1", RESERVATION_HEADINGS, [reservation()]))
    big = "<sst xmlns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'>" + "<si><t>a</t></si>" * 150_000 + "</sst>"
    types = _content_types(body).replace(
        "</Types>", f'<Override PartName="{slash}xl/sharedStrings.xml" ContentType="{SHEET_TYPE}"/></Types>'
    )
    import zipfile

    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        has_strings = "xl/sharedStrings.xml" in archive.namelist()
    if not has_strings:  # declare the part as shared strings too, as a workbook with text would
        strings_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"
        types = types.replace("</Types>", f'<Override PartName="/xl/sharedStrings.xml" ContentType="{strings_type}"/></Types>')
    replace: dict[str, bytes | None] = {"[Content_Types].xml": types.encode()}
    add: dict[str, bytes] = {}
    (replace if has_strings else add)["xl/sharedStrings.xml"] = big.encode()
    _refused_before_openpyxl(monkeypatch, _rewritten(body, replace, add))


def test_styles_declared_as_a_worksheet_still_count(monkeypatch):
    """openpyxl reads xl/styles.xml by its fixed name and parses it whole, whatever it is declared as."""
    monkeypatch.setattr(svc, "MAX_XLSX_NON_SHEET_BYTES", 1024 * 1024)
    body = xlsx_bytes(("Sheet1", RESERVATION_HEADINGS, [reservation()]))
    types = _content_types(body).replace("</Types>", f'<Override PartName="/xl/styles.xml" ContentType="{SHEET_TYPE}"/></Types>')
    big_styles = b"<styleSheet>" + b"<x/>" * 400_000 + b"</styleSheet>"
    _refused_before_openpyxl(monkeypatch, _rewritten(body, {"[Content_Types].xml": types.encode(), "xl/styles.xml": big_styles}))


def test_a_sheet_named_part_linked_as_a_chartsheet_still_counts(monkeypatch):
    """A part with a worksheet name and type that the workbook links as a chartsheet is loaded whole by openpyxl."""
    monkeypatch.setattr(svc, "MAX_XLSX_NON_SHEET_BYTES", 1024 * 1024)
    body = xlsx_bytes(("Sheet1", RESERVATION_HEADINGS, [reservation()]))
    import zipfile

    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        rels = archive.read("xl/_rels/workbook.xml.rels").decode()
    rels = rels.replace(
        "</Relationships>",
        '<Relationship Id="rIdX" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/chartsheet" '
        'Target="worksheets/sheet9.xml"/></Relationships>',
    )
    types = _content_types(body).replace("</Types>", f'<Override PartName="/xl/worksheets/sheet9.xml" ContentType="{SHEET_TYPE}"/></Types>')
    body = _rewritten(
        body,
        {"[Content_Types].xml": types.encode(), "xl/_rels/workbook.xml.rels": rels.encode()},
        {"xl/worksheets/sheet9.xml": b"<worksheet>" + b"<x/>" * 400_000 + b"</worksheet>"},
    )
    _refused_before_openpyxl(monkeypatch, body)


def test_xlsx_under_the_unpacked_limit_is_read(monkeypatch):
    monkeypatch.setattr(svc, "MAX_XLSX_UNPACKED_BYTES", 1024 * 1024)
    body = with_padding_member(xlsx_bytes(("Sheet1", RESERVATION_HEADINGS, [reservation()])), 100_000)
    assert len(read_reservations(body)) == 1


def test_xlsx_with_too_many_members_is_refused(monkeypatch):
    monkeypatch.setattr(svc, "MAX_XLSX_MEMBERS", 20)
    body = with_padding_member(xlsx_bytes(("Sheet1", RESERVATION_HEADINGS, [reservation()])), 10, extra_members=20)
    with pytest.raises(svc.UnsupportedFileError):
        read_reservations(body)


def test_xlsx_empty_rows_count_toward_the_row_limit(monkeypatch):
    """A cell far down the sheet makes openpyxl yield every empty row above it; those rows count as read."""
    monkeypatch.setattr(svc, "MAX_ROWS", 5)
    monkeypatch.setattr(svc, "XLSX_EMPTY_ROWS_MARGIN", 10)
    workbook = openpyxl.load_workbook(io.BytesIO(xlsx_bytes(("Sheet1", RESERVATION_HEADINGS, [reservation()]))))
    workbook.active.cell(row=100_000, column=30, value="invented")  # outside the allowlisted columns
    out = io.BytesIO()
    workbook.save(out)
    with pytest.raises(InvalidError, match="Split the export"):
        read_reservations(out.getvalue())
    monkeypatch.setattr(svc, "XLSX_EMPTY_ROWS_MARGIN", 100_000)
    assert len(read_reservations(out.getvalue())) == 1  # within the margin the empty rows are only dropped


def test_xlsx_a_broken_sheet_inside_a_readable_zip_is_unsupported(monkeypatch):
    body = xlsx_bytes(("Sheet1", RESERVATION_HEADINGS, [reservation()]))

    def broken(*_args, **_kwargs):
        raise ValueError("invented parser text")

    monkeypatch.setattr(svc, "_xlsx_heading", broken)
    with pytest.raises(svc.UnsupportedFileError) as error:
        read_reservations(body)
    assert "invented parser text" not in str(error.value)


# --- Cell values ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("01/06/2026 09:00", datetime(2026, 6, 1, 9, 0)),
        ("1/6/2026 9:05:30", datetime(2026, 6, 1, 9, 5, 30)),
        ("13.06.2026 18:00", datetime(2026, 6, 13, 18, 0)),
        ("2026-06-01 09:00", datetime(2026, 6, 1, 9, 0)),
        ("2026-06-01T09:00:15", datetime(2026, 6, 1, 9, 0, 15)),
        (datetime(2026, 6, 1, 8, 59, 59, 999_600), datetime(2026, 6, 1, 9, 0)),
        (date(2026, 6, 1), datetime(2026, 6, 1)),
        ("", None),
        (None, None),
    ],
)
def test_times_are_read_day_first(value, expected):
    assert svc.parse_time(value) == expected


@pytest.mark.parametrize(
    "value",
    ["06/13/2026 09:00", "31/02/2026 09:00", "01/06/2026", "2026-06-01", "01-06-2026 09:00", "01/06.2026 09:00",
     "yesterday", 46000.5, time(9, 0)],
)
def test_unreadable_times(value):
    with pytest.raises(svc._Unreadable):
        svc.parse_time(value)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2.5", "2.50"), ("2,25", "2.25"), (" 3 ", "3.00"), ("1:30", "1.50"), ("1:30:36", "1.51"), ("0", "0.00"),
        (3, "3.00"), (2.125, "2.13"), (744, "744.00"), (timedelta(hours=1, minutes=45), "1.75"),
        (time(2, 15), "2.25"),
    ],
)
def test_durations(value, expected):
    assert svc.parse_duration(value) == Decimal(expected)


@pytest.mark.parametrize("value", ["-1", "745", "abc", "", None, True, "1:75", "1.2.3", float("nan"), [1]])
def test_unreadable_durations(value):
    assert svc.parse_duration(value) is None


@pytest.mark.parametrize(
    ("value", "expected"), [("3", 3), (3, 3), (3.0, 3), ("3.5", None), ("", None), (None, None), (True, None),
                            (-1, None), (2**40, None)],
)
def test_number_of_usages(value, expected):
    assert svc.parse_count(value) == expected


def test_ids_from_numeric_cells_lose_the_trailing_zero():
    assert svc.text_value(1234.0) == "1234"
    assert svc.text_value(12.5) == "12.5"
    assert svc.text_value("  TST-A1 ") == "TST-A1"
    assert svc.text_value(None) == ""


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"id": ""}, "missing_value"),
        ({"asset": " "}, "missing_value"),
        ({"name": ""}, "missing_value"),
        ({"status": ""}, "missing_value"),
        ({"asset": "A" * 65}, "missing_value"),
        ({"start": ""}, "unreadable_time"),
        ({"end": "06/13/2026 09:00"}, "unreadable_time"),
        ({"modified": "soon"}, "unreadable_time"),
        ({"record": "31/05/2026"}, "unreadable_time"),
        ({"duration": "two"}, "unreadable_duration"),
        ({"duration": "800"}, "unreadable_duration"),
        ({"end": "01/06/2026 08:00"}, "end_before_start"),
    ],
)
def test_invalid_row_reasons(overrides, reason):
    cells = dict(zip(_RESERVATION_KEYS, reservation(**overrides)))
    mapped = {
        "bookit_id": cells["id"], "asset_id": cells["asset"], "instrument_name": cells["name"],
        "start_at": cells["start"], "end_at": cells["end"], "status": cells["status"],
        "duration_hours": cells["duration"], "last_modified_at": cells["modified"], "record_date": cells["record"],
    }
    assert svc._reservation(2, mapped) == reason


def test_optional_values_blank_long_or_unreadable_are_kept_as_null_or_cut():
    [(number, cells)] = read_reservations(
        csv_bytes(RESERVATION_HEADINGS, [reservation(equipment="E" * 65, group="G" * 300, usages="many",
                                                     cancelled="01:00:00" + "0" * 40, modified="", record="")])
    )
    parsed = svc._reservation(number, cells)
    assert isinstance(parsed, svc._Reservation)
    assert parsed.equipment_id is None and parsed.service_group == "G" * 255 and parsed.usage_count is None
    assert parsed.cancelled_before is not None and len(parsed.cancelled_before) == 32
    assert parsed.last_modified_at is None and parsed.record_date is None


def test_not_counted_set_trims_drops_blanks_and_ignores_case():
    assert svc.not_counted_set([" Cancelled ", "", "NO SHOW", "  "]) == frozenset({"cancelled", "no show"})
