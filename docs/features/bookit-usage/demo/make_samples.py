"""Write the invented BookitLab sample export files in this folder (SL-239).

Run from the repository root with a Python that has openpyxl (the backend's requirements):

    python docs/features/bookit-usage/demo/make_samples.py

The headings are the owner's BookitLab export headings (sent 2026-12-31, headings only). Every row is invented:
the instruments and assets match the demo seed (`python -m app.seed_bookit_usage_demo`), and the people, group,
budget, remark and billing columns hold obvious placeholders so an upload shows that they are dropped. No real
name, contact or account appears here. The CSV files are written byte for byte the same on every run.
"""
from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook

HERE = Path(__file__).resolve().parent

# The instrument list export ("Sheet1"), every heading in the owner's order.
INSTRUMENT_HEADINGS = [
    "Name", "Bookitlab Asset ID", "Availability", "Service Group", "Brand barcode number", "Model Number",
    "Asset Category", "Campus", "Building", "Room", "Instrument expert/s", "Contact person/s for Instrument",
    "Open to public", "Web Link", "Warranty End Date", "Image", "Description of instrument", "Not Active",
    "Minimum Reservation Duration (h)", "Maximum reservation duration (h)", "Usage Rate",
    "Minimum Reservation Gap (h)", "Default reservation duration (h)", "Inventory",
    "Send email to admin on each reservation?", "Allow Tutoring Reservations", "Force Tutoring",
    "Allow tutoring only during tutoring hours", "Auto Approve Tutoring (Approved Once)", "Tutoring Factor",
    "Internal ID", "Exclude from pricing list", "Allow unlimited reservation for all users",
    "Allow to terminate ongoing reservations", "Allowed for staff without a warning",
    "Allowed for staff with a warning", "Use Access Control on this instrument", "Is Loanable Instrument",
    "Operation Type", "Charge by reservation time only (Ignore usages)", "Require Reservation",
    "User can't Log Off Remotely", "Early Start Allowed (m)", "Late Time (m)", "Early Leave Time (m)", "Unit Type",
    "Remarks", "Allow users to access this service", "Created Date",
]

# The reservation export ("Sheet2"), every heading in the owner's order ("Booked By" appears twice).
RESERVATION_HEADINGS = [
    "ID", "Instrument Name", "Service Group", "Start Time", "End Time", "Status", "Record Date",
    "Cancelled Before (hh:mm:ss)", "Booked By", "User Group", "Remarks", "Number of Usages", "Last Modified At",
    "Acc.Service", "Duration (H)", "BudgetID", "EquipmentId", "AD Group", "Booked By", "Asset ID", "Service Group ID",
]

# (name, asset ID, brand barcode number, what the upload should suggest)
INSTRUMENTS = [
    ("Invented Usage Unit 1", "TST-A001", "TST-U001", "matches TST-U001 by serial number"),
    ("Usage demo unit 2", "TST-A002", "", "matches TST-U002 by name (no barcode number)"),
    ("Invented Spare Unit", "TST-A003", "TST-U003", "matches TST-U003 by serial number"),
    ("Invented Unmatched Unit", "TST-A099", "TST-X999", "no match"),
]

# (ID, asset, start, end, status, duration as written, usages, note)
RESERVATIONS = [
    ("TST-S001", "TST-A001", "2026-12-01 09:00", "2026-12-01 12:00", "Completed", 3, 1, ""),
    ("TST-S002", "TST-A001", "2026-12-03 13:00", "2026-12-03 17:30", "Completed", 4.5, 2, ""),
    ("TST-S003", "TST-A001", "2026-12-08 08:00", "2026-12-08 10:00", "Approved", 2, None, ""),
    ("TST-S004", "TST-A001", "2026-12-10 10:00", "2026-12-10 14:00", "Cancelled", 4, None, "not counted"),
    ("TST-S005", "TST-A001", "2026-12-15 09:00", "2026-12-15 11:15", "Completed", "2:15", 1, "duration as H:MM"),
    ("TST-S006", "TST-A002", "2026-12-02 09:00", "2026-12-02 13:00", "Completed", 4, 1, ""),
    ("TST-S007", "TST-A002", "2026-12-04 14:00", "2026-12-04 16:00", "No Show", 2, None, "not counted"),
    ("TST-S008", "TST-A002", "2026-12-09 09:00", "2026-12-09 12:00", "Rejected", 3, None, "not counted"),
    ("TST-S009", "TST-A002", "2026-12-16 08:30", "2026-12-16 14:30", "Completed", 6, 3, ""),
    ("TST-S010", "TST-A002", "2026-12-22 10:00", "2026-12-22 12:00", "Waiting for approval", 2, None,
     "status not seen before: the upload lists it"),
    ("TST-S011", "TST-A003", "2026-12-07 09:00", "2026-12-07 10:30", "Completed", 1.5, 1, ""),
    ("TST-S012", "TST-A099", "2026-12-11 09:00", "2026-12-11 12:00", "Completed", 3, 1, "unmatched asset"),
    ("TST-S013", "TST-A099", "2026-12-18 13:00", "2026-12-18 15:00", "Approved", 2, None, "unmatched asset"),
    ("TST-S014", "TST-A001", "2026-12-20 12:00", "2026-12-20 10:00", "Completed", 2, 1,
     "invalid: ends before it starts"),
]

LAST_MODIFIED = "2026-12-30 18:00"
RECORD_DATE = "2026-11-25 10:00"


def _dt(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M")


def _day_first(text: str) -> str:
    return _dt(text).strftime("%d/%m/%Y %H:%M")


def instrument_rows() -> list[list[object]]:
    rows = []
    for n, (name, asset, barcode, _note) in enumerate(INSTRUMENTS, 1):
        values: dict[str, object] = {heading: "" for heading in INSTRUMENT_HEADINGS}
        values.update({
            "Name": name,
            "Bookitlab Asset ID": asset,
            "Availability": "Available",
            "Service Group": "Invented Core Facility",
            "Brand barcode number": barcode,
            "Model Number": "Invented Usage Model",
            "Asset Category": "Invented Category",
            "Campus": "Invented Campus",
            "Building": "Building 1",
            "Room": f"Room {100 + n}",
            "Instrument expert/s": f"Invented Expert {n}",
            "Contact person/s for Instrument": f"Invented Contact {n}",
            "Open to public": "No",
            "Remarks": "invented remark",
            "Created Date": "01/01/2026",
        })
        rows.append([values[h] for h in INSTRUMENT_HEADINGS])
    return rows


def reservation_rows(*, for_xlsx: bool) -> list[list[object]]:
    names = {asset: name for name, asset, _barcode, _note in INSTRUMENTS}
    rows = []
    for n, (rid, asset, start, end, status, duration, usages, _note) in enumerate(RESERVATIONS, 1):
        when = _dt if for_xlsx else _day_first
        row = [
            rid,                                   # ID
            names[asset],                          # Instrument Name
            "Invented Core Facility",              # Service Group
            when(start),                           # Start Time
            when(end),                             # End Time
            status,                                # Status
            when(RECORD_DATE),                     # Record Date
            "48:00:00" if status == "Cancelled" else "",  # Cancelled Before (hh:mm:ss)
            f"Invented Booker {n}",                # Booked By
            "Invented Group A",                    # User Group
            "invented remark",                     # Remarks
            "" if usages is None else usages,      # Number of Usages
            when(LAST_MODIFIED),                   # Last Modified At
            "Invented service",                    # Acc.Service
            duration,                              # Duration (H)
            f"TST-BUDGET-{n}",                     # BudgetID
            f"TST-E{asset[-3:]}",                  # EquipmentId
            "invented-ad-group",                   # AD Group
            f"invented.booker{n}",                 # Booked By (second column)
            asset,                                 # Asset ID
            "TST-G1",                              # Service Group ID
        ]
        rows.append(row)
    return rows


def write_csv(path: Path, headings: list[str], rows: list[list[object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(headings)
        writer.writerows(rows)


def write_xlsx(path: Path) -> None:
    wb = Workbook()
    sheet1 = wb.active
    sheet1.title = "Sheet1"
    sheet1.append(INSTRUMENT_HEADINGS)
    for row in instrument_rows():
        sheet1.append(row)
    sheet2 = wb.create_sheet("Sheet2")
    sheet2.append(RESERVATION_HEADINGS)
    for row in reservation_rows(for_xlsx=True):
        sheet2.append(row)
    for cell in ("D", "E", "G", "M"):
        for c in sheet2[cell][1:]:
            c.number_format = "dd/mm/yyyy hh:mm"
    wb.save(path)


def main() -> None:
    write_csv(HERE / "instrument-list.csv", INSTRUMENT_HEADINGS, instrument_rows())
    write_csv(HERE / "reservations.csv", RESERVATION_HEADINGS, reservation_rows(for_xlsx=False))
    write_xlsx(HERE / "bookitlab-export.xlsx")


if __name__ == "__main__":
    main()
