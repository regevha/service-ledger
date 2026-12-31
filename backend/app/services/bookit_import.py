"""BookitLab usage upload (docs/features/bookit-usage/API.md, plan section "BookitLab usage upload"): reading
the reservation export and the instrument list export, storing reservations, suggesting matches, and the
confirmed matches and the unmatched list.

Privacy (AC-09, AC-10, R-3): the reader takes only the allowlisted columns out of each row, by heading. Every
other column (the people, group, budget, remark and billing columns of the export; the people columns of the
instrument list) is never copied out of the row, stored, logged or returned. The uploaded file is parsed in
memory and dropped when the request ends; nothing is written to attachment storage or the jobs table. Log lines
hold the upload kind, the byte size and counts only, and error messages name headings and row numbers, never a
cell value or a parser's own text.

Service functions take the not-counted statuses (BOOKIT_NOT_COUNTED_STATUSES, R-4) as an argument; the router
passes the setting.
"""
from __future__ import annotations

import codecs
import csv
import io
import logging
import posixpath
import re
import uuid
import zipfile
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, cast

import openpyxl  # type: ignore[import-untyped]
from sqlalchemy import (
    ColumnElement,
    Table,
    and_,
    case,
    func,
    literal_column,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import schemas
from app.models import BookitReservation, Instrument
from app.services.domain_errors import (
    ConflictError,
    DomainError,
    InvalidError,
    NotFoundError,
)

logger = logging.getLogger(__name__)

# Limits (plan D-14): a larger body gets 413 (checked by the router's capped route), more data rows 422.
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_ROWS = 50_000
MAX_UPLOAD_LABEL = "10 MB"
# An .xlsx is a zip: refused (415) before openpyxl opens it when its members would unpack to more than this, or
# when it has more members than this (a small, highly compressed body must not unpack to gigabytes).
MAX_XLSX_UNPACKED_BYTES = 200 * 1024 * 1024
MAX_XLSX_MEMBERS = 1000
# openpyxl streams the worksheets in read-only mode but loads every other part whole (the shared strings above all,
# at several times their size in memory), so the parts that are not worksheets may unpack to at most this much
# together. A full export (50 000 rows) is almost all worksheet; the servers have 1 GiB.
MAX_XLSX_NON_SHEET_BYTES = 30 * 1024 * 1024
WORKSHEET_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"
CONTENT_TYPES_PART = "[Content_Types].xml"
MAX_CONTENT_TYPES_BYTES = 1024 * 1024
WORKBOOK_RELS_PART = "xl/_rels/workbook.xml.rels"
# Only a part named like the worksheets Excel writes can be left out of the non-sheet count: a part openpyxl reads
# by its fixed name (styles, theme, workbook, properties, .rels files) never matches.
WORKSHEET_PART_NAME = re.compile(r"xl/worksheets/sheet[0-9]+\.xml")
# An .xlsx sheet yields a row for every row number up to its last row, empty or not, so a few written cells far
# down a sheet can mean millions of empty rows. Every row read counts: past MAX_ROWS plus this margin the file is
# refused with the too-many-rows answer (422).
XLSX_EMPTY_ROWS_MARGIN = 10_000
# The heading row is the first non-empty row within this many rows.
HEADING_SEARCH_ROWS = 10
# The upload answer lists at most this many invalid rows.
MAX_INVALID_ROWS_LISTED = 50
# Duration (H) is at least 0 and at most a month of hours.
MAX_DURATION_HOURS = Decimal(744)
ASSET_ID_MAX_LENGTH = 64
_UPSERT_BATCH = 1000

ACCEPTED_FORMATS = "Upload the BookitLab export as an .xlsx or .csv file."
OLD_EXCEL = "Old Excel (.xls) files are not read. Save the export as .xlsx or .csv."

_ZIP_SIGNATURE = b"PK\x03\x04"
_OLE_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # old Excel (.xls) and other OLE files
# Text with these control characters is a binary file, not a CSV export.
_BINARY_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0e-\x1f]")
_DELIMITERS = (",", ";", "\t")

# Reservation export allowlist (R-2): the key used here, and the heading as written in the export.
RESERVATION_NEEDED: Mapping[str, str] = {
    "bookit_id": "ID",
    "asset_id": "Asset ID",
    "instrument_name": "Instrument Name",
    "start_at": "Start Time",
    "end_at": "End Time",
    "status": "Status",
    "duration_hours": "Duration (H)",
    "last_modified_at": "Last Modified At",
}
RESERVATION_KEPT: Mapping[str, str] = {
    "equipment_id": "EquipmentId",
    "service_group": "Service Group",
    "service_group_id": "Service Group ID",
    "record_date": "Record Date",
    "cancelled_before": "Cancelled Before (hh:mm:ss)",
    "usage_count": "Number of Usages",
}
# Instrument list allowlist (AC-05a, plan D-12). Nothing else is read; people columns never.
INSTRUMENT_LIST_NEEDED: Mapping[str, str] = {"asset_id": "Bookitlab Asset ID", "name": "Name"}
INSTRUMENT_LIST_KEPT: Mapping[str, str] = {"brand_barcode_number": "Brand barcode number"}


class UnsupportedFileError(DomainError):
    """The upload is not an .xlsx or .csv file the reader can open (415)."""


class AssetIdInUseError(ConflictError):
    """The Asset ID is already on another instrument (409, with that instrument's id)."""

    def __init__(self, instrument_id: uuid.UUID):
        super().__init__("This Asset ID is already matched to another instrument. Clear that match first.")
        self.instrument_id = instrument_id


# --- Reading the files ---------------------------------------------------------------------------------------

RawRow = tuple[int, dict[str, Any]]  # (row number in the sheet, allowlisted key -> raw cell value)


def _heading_key(value: Any) -> str:
    """A heading as compared: trimmed, spaces collapsed, ignoring case."""
    if value is None:
        return ""
    return " ".join(str(value).split()).casefold()


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _heading_positions(cells: Sequence[Any]) -> dict[str, list[int]]:
    positions: dict[str, list[int]] = {}
    for index, cell in enumerate(cells):
        key = _heading_key(cell)
        if key:
            positions.setdefault(key, []).append(index)
    return positions


def _missing_headings(positions: Mapping[str, list[int]], needed: Mapping[str, str]) -> list[str]:
    return [heading for heading in needed.values() if _heading_key(heading) not in positions]


def _missing_message(missing: Sequence[str]) -> str:
    return f"The file is missing these needed headings: {', '.join(missing)}."


NO_HEADING_ROW = f"No heading row was found in the first {HEADING_SEARCH_ROWS} rows of the file."
TOO_MANY_ROWS = f"The file has more than {MAX_ROWS:,} data rows. Split the export into smaller files."


def _columns(positions: Mapping[str, list[int]], needed: Mapping[str, str], kept: Mapping[str, str]) -> dict[str, int]:
    """Column index of each allowlisted heading present. A needed heading twice is refused; a kept one uses its
    first column."""
    twice = [heading for heading in needed.values() if len(positions.get(_heading_key(heading), [])) > 1]
    if twice:
        raise InvalidError(f"These needed headings appear more than once: {', '.join(twice)}. Keep one column of each.")
    columns = {key: positions[_heading_key(heading)][0] for key, heading in needed.items()}
    for key, heading in kept.items():
        found = positions.get(_heading_key(heading))
        if found:
            columns[key] = found[0]
    return columns


def _decode(body: bytes) -> str:
    if body.startswith(codecs.BOM_UTF8):
        body = body[len(codecs.BOM_UTF8):]
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        try:
            text = body.decode("cp1255")
        except UnicodeDecodeError:
            raise UnsupportedFileError(ACCEPTED_FORMATS) from None
    if _BINARY_CHARACTERS.search(text):
        raise UnsupportedFileError(ACCEPTED_FORMATS)
    return text


def _sniff_delimiter(text: str) -> str:
    """The delimiter of the heading line: the first line among the first rows with more than delimiters."""
    for line in text.splitlines()[:HEADING_SEARCH_ROWS]:
        if line.strip(" \t,;\"'"):
            counts = {delimiter: line.count(delimiter) for delimiter in _DELIMITERS}
            best = max(_DELIMITERS, key=lambda d: counts[d])
            return best if counts[best] else ","
    return ","


def _take(values: Iterable[RawRow], max_read: int | None = None) -> list[RawRow]:
    """Drops entirely empty rows and stops past MAX_ROWS data rows, or past max_read rows read (empty or not)."""
    rows: list[RawRow] = []
    for read, row in enumerate(values, 1):
        if max_read is not None and read > max_read:
            raise InvalidError(TOO_MANY_ROWS)
        if all(_blank(value) for value in row[1].values()):
            continue
        rows.append(row)
        if len(rows) > MAX_ROWS:
            raise InvalidError(TOO_MANY_ROWS)
    return rows


def _read_csv(body: bytes, needed: Mapping[str, str], kept: Mapping[str, str]) -> list[RawRow]:
    text = _decode(body)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=_sniff_delimiter(text))

    def rows() -> Iterator[RawRow]:
        columns: dict[str, int] | None = None
        number = 0
        while True:
            try:
                record = next(reader)
            except StopIteration:
                break
            except csv.Error:
                raise InvalidError(f"The file could not be read as CSV at row {number + 1}.") from None
            number += 1
            if columns is None:
                if not any(cell.strip() for cell in record):
                    if number >= HEADING_SEARCH_ROWS:
                        break
                    continue
                positions = _heading_positions(record)
                missing = _missing_headings(positions, needed)
                if missing:
                    raise InvalidError(_missing_message(missing))
                columns = _columns(positions, needed, kept)
                continue
            # Only the allowlisted cells are taken out of the record.
            yield number, {key: (record[index] if index < len(record) else None) for key, index in columns.items()}
        if columns is None:
            raise InvalidError(NO_HEADING_ROW)

    return _take(rows())


def _xlsx_heading(sheet: Any) -> tuple[int, Sequence[Any]] | None:
    for number, cells in enumerate(sheet.iter_rows(min_row=1, max_row=HEADING_SEARCH_ROWS, values_only=True), 1):
        if any(not _blank(cell) for cell in cells):
            return number, cells
    return None


def _xlsx_rows(sheet: Any, heading_row: int, columns: Mapping[str, int]) -> Iterator[RawRow]:
    """The data rows below the heading row, with only the allowlisted cells taken out of each row. openpyxl is
    asked for the span of the allowlisted columns only, and each row tuple is dropped as soon as they are taken."""
    first = min(columns.values())
    last = max(columns.values())
    offsets = {key: index - first for key, index in columns.items()}
    cells_by_row = sheet.iter_rows(min_row=heading_row + 1, min_col=first + 1, max_col=last + 1, values_only=True)
    for number, cells in enumerate(cells_by_row, heading_row + 1):
        yield number, {key: (cells[offset] if offset < len(cells) else None) for key, offset in offsets.items()}


def _safe_xml(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> Any:
    """One small XML part, parsed with defusedxml; too large, unreadable or unsafe is refused like a broken zip."""
    from defusedxml import ElementTree as SafeET  # type: ignore[import-untyped]

    if info.file_size > MAX_CONTENT_TYPES_BYTES:
        raise UnsupportedFileError(ACCEPTED_FORMATS)
    try:
        return SafeET.fromstring(archive.read(info))
    except Exception:  # the parser's text is never passed on
        raise UnsupportedFileError(ACCEPTED_FORMATS) from None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _worksheet_parts(archive: zipfile.ZipFile) -> set[str]:
    """The parts openpyxl streams in read-only mode, so they need not count toward MAX_XLSX_NON_SHEET_BYTES. A part
    is left out of the count only when all of these hold (anything else counts, which errs on the safe side):
    - its name is a worksheet name (`xl/worksheets/sheetN.xml`), never one openpyxl reads by a fixed name;
    - [Content_Types].xml declares it, and every declaration of it (names read as openpyxl reads them, with or without
      the leading slash) is the worksheet type, so a part also declared as shared strings still counts;
    - the workbook's links point to it as a worksheet, and no link anywhere points to it as anything else (a
      chartsheet, a drawing...), since openpyxl would load such a part whole."""
    try:
        types_info = archive.getinfo(CONTENT_TYPES_PART)
    except KeyError:
        raise UnsupportedFileError(ACCEPTED_FORMATS) from None
    declared: dict[str, set[str]] = {}
    for element in _safe_xml(archive, types_info):
        if _local(element.tag) == "Override":
            name = (element.get("PartName") or "").lstrip("/")
            declared.setdefault(name, set()).add(element.get("ContentType") or "")
    linked_as: dict[str, set[str]] = {}
    for info in archive.infolist():
        if not info.filename.endswith(".rels"):
            continue
        folder, _, rels_name = info.filename.rpartition("/")
        source_folder = folder[: -len("_rels")].rstrip("/") if folder.endswith("_rels") else folder
        for element in _safe_xml(archive, info):
            if _local(element.tag) != "Relationship" or element.get("TargetMode") == "External":
                continue
            target = element.get("Target") or ""
            path = target.lstrip("/") if target.startswith("/") else posixpath.join(source_folder, target)
            kind = (element.get("Type") or "").rsplit("/", 1)[-1]
            source = "workbook" if info.filename == WORKBOOK_RELS_PART else rels_name
            linked_as.setdefault(posixpath.normpath(path), set()).add(f"{source}:{kind}")
    return {
        name
        for name, types in declared.items()
        if WORKSHEET_PART_NAME.fullmatch(name)
        and types == {WORKSHEET_CONTENT_TYPE}
        and linked_as.get(name) == {"workbook:worksheet"}
    }


def _check_unpacked_size(body: bytes) -> None:
    """Refuses (415) a zip before openpyxl opens it when its members would unpack to more than
    MAX_XLSX_UNPACKED_BYTES, when the parts other than worksheets would unpack to more than MAX_XLSX_NON_SHEET_BYTES
    (openpyxl loads those whole), or when it has more than MAX_XLSX_MEMBERS members. Sizes come from the zip's
    directory; zipfile stops a member at its listed size, so a directory that understates a size cannot unpack more
    than it lists."""
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            members = archive.infolist()
            if len(members) > MAX_XLSX_MEMBERS or sum(member.file_size for member in members) > MAX_XLSX_UNPACKED_BYTES:
                raise UnsupportedFileError(ACCEPTED_FORMATS)
            # Parts that could never be left out already count: refuse before parsing any XML.
            if sum(m.file_size for m in members if not WORKSHEET_PART_NAME.fullmatch(m.filename)) > MAX_XLSX_NON_SHEET_BYTES:
                raise UnsupportedFileError(ACCEPTED_FORMATS)
            sheets = _worksheet_parts(archive)
    except UnsupportedFileError:
        raise
    except Exception:  # not a readable zip: the parser's text is never passed on
        raise UnsupportedFileError(ACCEPTED_FORMATS) from None
    if sum(member.file_size for member in members if member.filename not in sheets) > MAX_XLSX_NON_SHEET_BYTES:
        raise UnsupportedFileError(ACCEPTED_FORMATS)


def _read_xlsx(body: bytes, needed: Mapping[str, str], kept: Mapping[str, str]) -> list[RawRow]:
    _check_unpacked_size(body)
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(body), read_only=True, data_only=True)
    except Exception:  # an unreadable zip or workbook: the parser's text is never passed on
        raise UnsupportedFileError(ACCEPTED_FORMATS) from None
    try:
        first_sheet_missing: list[str] | None = None
        for sheet in workbook.worksheets:
            heading = _xlsx_heading(sheet)
            if heading is None:
                # No heading row: reported as such when it is the first worksheet.
                first_sheet_missing = [] if first_sheet_missing is None else first_sheet_missing
                continue
            positions = _heading_positions(heading[1])
            missing = _missing_headings(positions, needed)
            if not missing:
                rows = _xlsx_rows(sheet, heading[0], _columns(positions, needed, kept))
                return _take(rows, max_read=MAX_ROWS + XLSX_EMPTY_ROWS_MARGIN)
            first_sheet_missing = missing if first_sheet_missing is None else first_sheet_missing
        if not first_sheet_missing:
            raise InvalidError(NO_HEADING_ROW)
        raise InvalidError(_missing_message(first_sheet_missing))
    except DomainError:
        raise
    except Exception:  # a broken sheet inside a readable zip
        raise UnsupportedFileError(ACCEPTED_FORMATS) from None
    finally:
        workbook.close()


def read_table(body: bytes, needed: Mapping[str, str], kept: Mapping[str, str]) -> list[RawRow]:
    """The file's data rows (entirely empty rows left out), each with only the allowlisted cells. Raises
    InvalidError (422: empty file, headings, too many rows) or UnsupportedFileError (415)."""
    if not body:
        raise InvalidError("The uploaded file is empty. Send the export in the form field `file`.")
    if body.startswith(_ZIP_SIGNATURE):
        return _read_xlsx(body, needed, kept)
    if body.startswith(_OLE_SIGNATURE):
        raise UnsupportedFileError(OLD_EXCEL)
    return _read_csv(body, needed, kept)


# --- Cell values ---------------------------------------------------------------------------------------------

_DAY_FIRST = re.compile(
    r"(?P<d>\d{1,2})(?P<sep>[/.])(?P<m>\d{1,2})(?P=sep)(?P<y>\d{4})\s+(?P<H>\d{1,2}):(?P<M>\d{2})(?::(?P<S>\d{2}))?"
)
_ISO = re.compile(r"(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})(?:\s+|T)(?P<H>\d{1,2}):(?P<M>\d{2})(?::(?P<S>\d{2}))?")
_HOURS_MINUTES = re.compile(r"(?P<H>\d+):(?P<M>[0-5]\d)(?::(?P<S>[0-5]\d))?")
_DECIMAL = re.compile(r"-?(?:\d+(?:\.\d*)?|\.\d+)")


class _Unreadable(Exception):
    pass


def text_value(value: Any) -> str:
    """A cell as trimmed text; a whole number from a numeric cell loses its `.0` (`1234.0` -> `1234`)."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def parse_time(value: Any) -> datetime | None:
    """None for a blank cell; a date cell as it is (to the second); text day first. Raises _Unreadable."""
    if _blank(value):
        return None
    if isinstance(value, datetime):
        rounded = value.replace(tzinfo=None) + timedelta(microseconds=500_000)
        return rounded.replace(microsecond=0)
    if isinstance(value, date):
        return datetime.combine(value, time())
    if isinstance(value, str):
        text = value.strip()
        match = _DAY_FIRST.fullmatch(text) or _ISO.fullmatch(text)
        if match:
            try:
                return datetime(
                    int(match["y"]), int(match["m"]), int(match["d"]),
                    int(match["H"]), int(match["M"]), int(match["S"] or 0),
                )
            except ValueError:
                pass
    raise _Unreadable


def parse_duration(value: Any) -> Decimal | None:
    """Hours as a number (a `,` decimal mark is accepted) or H:MM[:SS], 0 to 744, to two places; None when
    blank or unreadable."""
    hours: Decimal
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        hours = Decimal(str(value))
    elif isinstance(value, timedelta):
        hours = Decimal(str(value.total_seconds())) / 3600
    elif isinstance(value, time):
        hours = Decimal(value.hour * 3600 + value.minute * 60 + value.second) / 3600
    elif isinstance(value, str):
        text = value.strip()
        clock = _HOURS_MINUTES.fullmatch(text)
        if clock:
            seconds = int(clock["H"]) * 3600 + int(clock["M"]) * 60 + int(clock["S"] or 0)
            hours = Decimal(seconds) / 3600
        else:
            text = text.replace(",", ".")
            if not _DECIMAL.fullmatch(text):
                return None
            try:
                hours = Decimal(text)
            except InvalidOperation:  # pragma: no cover - the pattern only lets numbers through
                return None
    else:
        return None
    if not hours.is_finite() or hours < 0 or hours > MAX_DURATION_HOURS:
        return None
    return hours.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def parse_count(value: Any) -> int | None:
    """A whole number, else None (blank or unreadable is stored as NULL)."""
    if isinstance(value, bool):
        return None
    number: int | None = None
    if isinstance(value, int):
        number = value
    elif isinstance(value, float) and value.is_integer():
        number = int(value)
    elif isinstance(value, str) and value.strip().isdigit():
        number = int(value.strip())
    if number is None or not 0 <= number <= 2_147_483_647:
        return None
    return number


def _optional_text(value: Any, limit: int, cut: bool) -> str | None:
    """Optional text: None when blank; when longer than its column, cut (names) or dropped (IDs)."""
    text = text_value(value)
    if not text:
        return None
    if len(text) > limit:
        return text[:limit] if cut else None
    return text


# --- Reservation upload --------------------------------------------------------------------------------------


@dataclass
class _Reservation:
    row: int
    bookit_id: str
    asset_id: str
    instrument_name: str
    status: str
    start_at: datetime
    end_at: datetime
    duration_hours: Decimal
    last_modified_at: datetime | None
    record_date: datetime | None
    equipment_id: str | None
    service_group: str | None
    service_group_id: str | None
    cancelled_before: str | None
    usage_count: int | None

    def values(self, instrument_id: uuid.UUID | None) -> dict[str, Any]:
        return {
            "id": uuid.uuid4(),
            "bookit_id": self.bookit_id,
            "asset_id": self.asset_id,
            "instrument_id": instrument_id,
            "equipment_id": self.equipment_id,
            "instrument_name": self.instrument_name,
            "service_group": self.service_group,
            "service_group_id": self.service_group_id,
            "start_at": self.start_at,
            "end_at": self.end_at,
            "record_date": self.record_date,
            "status": self.status,
            "cancelled_before": self.cancelled_before,
            "usage_count": self.usage_count,
            "duration_hours": self.duration_hours,
            "last_modified_at": self.last_modified_at,
        }


def _reservation(number: int, cells: Mapping[str, Any]) -> _Reservation | str:
    """The row as a reservation, or the reason it is invalid."""
    required = {key: text_value(cells.get(key)) for key in ("bookit_id", "asset_id", "instrument_name", "status")}
    # A required ID or status too long for its column cannot be stored: counted as a missing value.
    if any(not value for value in required.values()) or any(
        len(required[key]) > 64 for key in ("bookit_id", "asset_id", "status")
    ):
        return "missing_value"
    try:
        start_at = parse_time(cells.get("start_at"))
        end_at = parse_time(cells.get("end_at"))
        last_modified_at = parse_time(cells.get("last_modified_at"))
        record_date = parse_time(cells.get("record_date"))
    except _Unreadable:
        return "unreadable_time"
    if start_at is None or end_at is None:
        return "unreadable_time"
    duration = parse_duration(cells.get("duration_hours"))
    if duration is None:
        return "unreadable_duration"
    if end_at < start_at:
        return "end_before_start"
    return _Reservation(
        row=number,
        bookit_id=required["bookit_id"],
        asset_id=required["asset_id"],
        instrument_name=required["instrument_name"][:255],
        status=required["status"],
        start_at=start_at,
        end_at=end_at,
        duration_hours=duration,
        last_modified_at=last_modified_at,
        record_date=record_date,
        equipment_id=_optional_text(cells.get("equipment_id"), 64, cut=False),
        service_group=_optional_text(cells.get("service_group"), 255, cut=True),
        service_group_id=_optional_text(cells.get("service_group_id"), 64, cut=False),
        cancelled_before=_optional_text(cells.get("cancelled_before"), 32, cut=True),
        usage_count=parse_count(cells.get("usage_count")),
    )


def _newer(incoming: datetime | None, current: datetime | None) -> bool:
    if incoming is None:
        return False
    return current is None or incoming > current


def not_counted_set(statuses: Collection[str]) -> frozenset[str]:
    return frozenset(status.strip().lower() for status in statuses if status.strip())


def _upsert(db: Session, rows: Sequence[_Reservation], matches: Mapping[str, uuid.UUID]) -> tuple[int, int]:
    """INSERT ... ON CONFLICT (bookit_id) DO UPDATE WHERE the incoming Last Modified At is newer (plan D-7).
    Returns (added, updated); a row neither added nor updated was unchanged."""
    table = cast(Table, BookitReservation.__table__)
    added = updated = 0
    for start in range(0, len(rows), _UPSERT_BATCH):
        batch = rows[start:start + _UPSERT_BATCH]
        insert = pg_insert(table).values([row.values(matches.get(row.asset_id)) for row in batch])
        incoming = insert.excluded
        copied = [column.name for column in table.columns if column.name not in ("id", "bookit_id", "created_at", "updated_at")]
        set_: dict[str, Any] = {name: incoming[name] for name in copied}
        set_["updated_at"] = func.now()  # ON CONFLICT DO UPDATE does not run the column's onupdate
        statement: Any = insert.on_conflict_do_update(
            constraint="uq_bookit_reservations_bookit_id",
            set_=set_,
            where=and_(
                incoming.last_modified_at.is_not(None),
                or_(table.c.last_modified_at.is_(None), incoming.last_modified_at > table.c.last_modified_at),
            ),
        ).returning(literal_column("(xmax = 0)"))
        for (inserted,) in db.execute(statement):
            if inserted:
                added += 1
            else:
                updated += 1
    return added, updated


def upload_reservations(db: Session, body: bytes, not_counted: Collection[str]) -> schemas.ReservationUploadOut:
    """AC-01 to AC-03, AC-05, R-4: read the reservation export and upsert its valid rows in one transaction."""
    raw_rows = read_table(body, RESERVATION_NEEDED, RESERVATION_KEPT)
    not_counted_lower = not_counted_set(not_counted)
    valid: list[_Reservation] = []
    invalid: list[schemas.BookitInvalidRowOut] = []
    for number, cells in raw_rows:
        result = _reservation(number, cells)
        if isinstance(result, str):
            invalid.append(schemas.BookitInvalidRowOut(row=number, reason=result))  # type: ignore[arg-type]
        else:
            valid.append(result)

    # The same ID twice in the file: the newest Last Modified At is used, the others are unchanged.
    chosen: dict[str, _Reservation] = {}
    for reservation in valid:
        current = chosen.get(reservation.bookit_id)
        if current is None or _newer(reservation.last_modified_at, current.last_modified_at):
            chosen[reservation.bookit_id] = reservation
    file_duplicates = len(valid) - len(chosen)

    try:
        matches: dict[str, uuid.UUID] = {
            asset: instrument_id
            for asset, instrument_id in db.execute(
                select(Instrument.bookit_asset_id, Instrument.id).where(Instrument.bookit_asset_id.is_not(None))
            )
            if asset is not None
        }
        seen_before = set(db.scalars(select(func.lower(BookitReservation.status)).distinct()))
        added, updated = _upsert(db, list(chosen.values()), matches)
        db.commit()
    except BaseException:
        db.rollback()
        raise

    statuses: dict[str, list[Any]] = {}  # lower-case status -> [as first written, rows]
    for reservation in valid:
        entry = statuses.setdefault(reservation.status.lower(), [reservation.status, 0])
        entry[1] += 1
    status_values = sorted(
        (
            schemas.BookitStatusValueOut(
                status=written, rows=count, counted=lower not in not_counted_lower, new=lower not in seen_before
            )
            for lower, (written, count) in statuses.items()
        ),
        key=lambda item: (-item.rows, item.status.casefold()),
    )
    unmatched = [reservation for reservation in chosen.values() if reservation.asset_id not in matches]
    skipped_unchanged = file_duplicates + len(chosen) - added - updated
    out = schemas.ReservationUploadOut(
        rows_read=len(raw_rows),
        added=added,
        updated=updated,
        skipped=skipped_unchanged + len(invalid),
        skipped_unchanged=skipped_unchanged,
        skipped_invalid=len(invalid),
        invalid_rows=invalid[:MAX_INVALID_ROWS_LISTED],
        unmatched_rows=len(unmatched),
        unmatched_assets=len({reservation.asset_id for reservation in unmatched}),
        covers_from=min((reservation.start_at for reservation in valid), default=None),
        covers_to=max((reservation.end_at for reservation in valid), default=None),
        status_values=status_values,
    )
    logger.info(
        "bookit_upload kind=reservations size_bytes=%d rows_read=%d added=%d updated=%d skipped_unchanged=%d "
        "skipped_invalid=%d unmatched_rows=%d unmatched_assets=%d",
        len(body), out.rows_read, out.added, out.updated, out.skipped_unchanged, out.skipped_invalid,
        out.unmatched_rows, out.unmatched_assets,
    )
    return out


# --- Instrument list suggestions -----------------------------------------------------------------------------


def _serial_key(value: str) -> str:
    return "".join(value.split()).casefold()


def _name_key(value: str) -> str:
    return " ".join(value.split()).casefold()


@dataclass
class _ListEntry:
    asset_id: str
    bookit_name: str
    brand_barcode_number: str | None
    state: str = "unmatched"
    by: str | None = None
    reason: str | None = "none"
    instrument: Any = None


_STATE_ORDER = {"suggested": 0, "unmatched": 1, "matched": 2}


def instrument_list_suggestions(db: Session, body: bytes) -> schemas.InstrumentListSuggestionsOut:
    """AC-05a: suggest a match for each BookitLab instrument of the instrument list export, by serial number
    first and name second. Stores nothing (plan D-4)."""
    raw_rows = read_table(body, INSTRUMENT_LIST_NEEDED, INSTRUMENT_LIST_KEPT)
    entries: dict[str, _ListEntry] = {}
    skipped_invalid = 0
    for _number, cells in raw_rows:
        asset_id = text_value(cells.get("asset_id"))
        name = text_value(cells.get("name"))
        # An Asset ID too long to be stored could never be confirmed: counted with the blank ones.
        if not asset_id or not name or len(asset_id) > ASSET_ID_MAX_LENGTH:
            skipped_invalid += 1
            continue
        if asset_id not in entries:  # a repeated Asset ID uses its first row
            entries[asset_id] = _ListEntry(asset_id, name, text_value(cells.get("brand_barcode_number")) or None)

    instruments = db.execute(
        select(Instrument.id, Instrument.name, Instrument.serial_number, Instrument.bookit_asset_id)
    ).all()
    db.rollback()  # read only: end the transaction
    matched = {row.bookit_asset_id: row for row in instruments if row.bookit_asset_id is not None}
    by_serial: dict[str, list[Any]] = {}
    by_name: dict[str, list[Any]] = {}
    for row in instruments:
        if row.bookit_asset_id is None:
            by_serial.setdefault(_serial_key(row.serial_number), []).append(row)
            by_name.setdefault(_name_key(row.name), []).append(row)

    claims: dict[uuid.UUID, list[_ListEntry]] = {}
    for entry in entries.values():
        if entry.asset_id in matched:
            entry.state, entry.by, entry.reason, entry.instrument = "matched", None, None, matched[entry.asset_id]
            continue
        serial_hits = by_serial.get(_serial_key(entry.brand_barcode_number), []) if entry.brand_barcode_number else []
        name_hits = by_name.get(_name_key(entry.bookit_name), [])
        if len(serial_hits) == 1:
            entry.state, entry.by, entry.reason, entry.instrument = "suggested", "serial", None, serial_hits[0]
        elif len(name_hits) == 1:
            entry.state, entry.by, entry.reason, entry.instrument = "suggested", "name", None, name_hits[0]
        else:
            entry.reason = "several" if len(serial_hits) > 1 or len(name_hits) > 1 else "none"
            continue
        claims.setdefault(entry.instrument.id, []).append(entry)

    # One instrument suggested for several Asset IDs: a single serial suggestion wins; otherwise none does.
    for claimants in claims.values():
        if len(claimants) < 2:
            continue
        serial = [entry for entry in claimants if entry.by == "serial"]
        keep = serial[0] if len(serial) == 1 else None
        for entry in claimants:
            if entry is not keep:
                entry.state, entry.by, entry.reason, entry.instrument = "unmatched", None, "several", None

    items = sorted(
        entries.values(), key=lambda entry: (_STATE_ORDER[entry.state], entry.bookit_name.casefold(), entry.asset_id)
    )
    counts = {state: sum(1 for entry in items if entry.state == state) for state in _STATE_ORDER}
    out = schemas.InstrumentListSuggestionsOut(
        rows_read=len(raw_rows),
        skipped_invalid=skipped_invalid,
        items=[
            schemas.InstrumentListSuggestionOut(
                asset_id=entry.asset_id,
                bookit_name=entry.bookit_name,
                brand_barcode_number=entry.brand_barcode_number,
                state=entry.state,  # type: ignore[arg-type]
                by=entry.by,  # type: ignore[arg-type]
                reason=entry.reason,  # type: ignore[arg-type]
                instrument=(
                    schemas.SuggestionInstrumentOut(
                        id=entry.instrument.id, name=entry.instrument.name, serial_number=entry.instrument.serial_number
                    )
                    if entry.instrument is not None
                    else None
                ),
            )
            for entry in items
        ],
        counts=schemas.SuggestionCountsOut(**counts),
    )
    logger.info(
        "bookit_upload kind=instrument_list size_bytes=%d rows_read=%d skipped_invalid=%d suggested=%d "
        "unmatched=%d matched=%d",
        len(body), out.rows_read, out.skipped_invalid, counts["suggested"], counts["unmatched"], counts["matched"],
    )
    return out


# --- Matches and the unmatched list --------------------------------------------------------------------------


def _counted(not_counted_lower: frozenset[str]) -> ColumnElement[bool]:
    return func.lower(BookitReservation.status).not_in(sorted(not_counted_lower))


def _counted_hours(not_counted_lower: frozenset[str]) -> Any:
    return func.coalesce(
        func.sum(case((_counted(not_counted_lower), BookitReservation.duration_hours), else_=0)), 0
    )


def _hours(value: Any) -> float:
    return float(round(Decimal(value or 0), 2))


def _match_out(db: Session, instrument: Instrument, not_counted_lower: frozenset[str]) -> schemas.BookitMatchOut:
    count, hours = db.execute(
        select(func.count(BookitReservation.id), _counted_hours(not_counted_lower)).where(
            BookitReservation.instrument_id == instrument.id
        )
    ).one()
    assert instrument.bookit_asset_id is not None
    return schemas.BookitMatchOut(
        instrument_id=instrument.id,
        name=instrument.name,
        serial_number=instrument.serial_number,
        asset_id=instrument.bookit_asset_id,
        reservations=count,
        hours=_hours(hours),
    )


def _holder(db: Session, asset_id: str, instrument_id: uuid.UUID) -> uuid.UUID | None:
    return db.scalar(
        select(Instrument.id).where(Instrument.bookit_asset_id == asset_id, Instrument.id != instrument_id)
    )


def set_match(
    db: Session, instrument_id: uuid.UUID, asset_id: str, not_counted: Collection[str]
) -> schemas.BookitMatchOut:
    """AC-04, AC-05a: a person's confirmation. Stores the Asset ID on the instrument and, in the same transaction,
    points that Asset ID's reservations at it and unmatches those of its previous Asset ID (plan D-6)."""
    not_counted_lower = not_counted_set(not_counted)
    try:
        instrument = db.get(Instrument, instrument_id, with_for_update=True)
        if instrument is None:
            raise NotFoundError("Instrument not found")
        asset_id = asset_id.strip()
        if not 1 <= len(asset_id) <= ASSET_ID_MAX_LENGTH:
            raise InvalidError(f"The Asset ID must be 1 to {ASSET_ID_MAX_LENGTH} characters.")
        if instrument.bookit_asset_id != asset_id:
            holder = _holder(db, asset_id, instrument.id)
            if holder is not None:
                raise AssetIdInUseError(holder)
            instrument.bookit_asset_id = asset_id
            try:
                db.flush()
            except IntegrityError:
                # Another request set the same Asset ID on another instrument just now.
                db.rollback()
                holder = _holder(db, asset_id, instrument_id)
                raise AssetIdInUseError(holder) if holder is not None else ConflictError(
                    "This Asset ID was just matched to another instrument. Try again."
                ) from None
            db.execute(
                update(BookitReservation)
                .where(BookitReservation.instrument_id == instrument.id, BookitReservation.asset_id != asset_id)
                .values(instrument_id=None)
            )
            db.execute(
                update(BookitReservation).where(BookitReservation.asset_id == asset_id).values(instrument_id=instrument.id)
            )
        out = _match_out(db, instrument, not_counted_lower)
        db.commit()
    except BaseException:
        db.rollback()
        raise
    logger.info("bookit_match set instrument_id=%s reservations=%d", instrument_id, out.reservations)
    return out


def clear_match(db: Session, instrument_id: uuid.UUID) -> None:
    """AC-04, AC-05: clears the instrument's Asset ID; its reservations become unmatched and are kept."""
    try:
        instrument = db.get(Instrument, instrument_id, with_for_update=True)
        if instrument is None:
            raise NotFoundError("Instrument not found")
        instrument.bookit_asset_id = None
        db.execute(
            update(BookitReservation).where(BookitReservation.instrument_id == instrument.id).values(instrument_id=None)
        )
        db.commit()
    except BaseException:
        db.rollback()
        raise
    logger.info("bookit_match cleared instrument_id=%s", instrument_id)


def list_matches(db: Session, not_counted: Collection[str]) -> list[schemas.BookitMatchOut]:
    """AC-04: every instrument with an Asset ID, by instrument name."""
    not_counted_lower = not_counted_set(not_counted)
    totals = {
        instrument_id: (count, hours)
        for instrument_id, count, hours in db.execute(
            select(
                BookitReservation.instrument_id, func.count(BookitReservation.id), _counted_hours(not_counted_lower)
            )
            .where(BookitReservation.instrument_id.is_not(None))
            .group_by(BookitReservation.instrument_id)
        )
    }
    instruments = db.scalars(
        select(Instrument).where(Instrument.bookit_asset_id.is_not(None)).order_by(Instrument.name, Instrument.serial_number)
    ).all()
    out = []
    for instrument in instruments:
        count, hours = totals.get(instrument.id, (0, 0))
        out.append(
            schemas.BookitMatchOut(
                instrument_id=instrument.id,
                name=instrument.name,
                serial_number=instrument.serial_number,
                asset_id=instrument.bookit_asset_id or "",
                reservations=count,
                hours=_hours(hours),
            )
        )
    return out


def list_unmatched(db: Session, not_counted: Collection[str]) -> list[schemas.UnmatchedAssetOut]:
    """AC-05: reservations whose Asset ID matches no instrument, one row per Asset ID, most counted hours first."""
    not_counted_lower = not_counted_set(not_counted)
    reservation = BookitReservation
    unmatched = ~select(Instrument.id).where(Instrument.bookit_asset_id == reservation.asset_id).exists()
    # The name on the reservation with the newest Last Modified At, else the latest start.
    names = {
        asset_id: name
        for asset_id, name in db.execute(
            select(reservation.asset_id, reservation.instrument_name)
            .where(unmatched)
            .ext(distinct_on(reservation.asset_id))
            .order_by(reservation.asset_id, reservation.last_modified_at.desc().nulls_last(), reservation.start_at.desc())
        )
    }
    rows = db.execute(
        select(
            reservation.asset_id,
            func.count(reservation.id),
            _counted_hours(not_counted_lower),
            func.min(reservation.start_at),
            func.max(reservation.end_at),
        )
        .where(unmatched)
        .group_by(reservation.asset_id)
    )
    out = [
        schemas.UnmatchedAssetOut(
            asset_id=asset_id,
            instrument_name=names.get(asset_id, ""),
            reservations=count,
            hours=_hours(hours),
            first_start=first_start,
            last_end=last_end,
        )
        for asset_id, count, hours, first_start, last_end in rows
    ]
    out.sort(key=lambda item: (-item.hours, item.asset_id))
    return out
