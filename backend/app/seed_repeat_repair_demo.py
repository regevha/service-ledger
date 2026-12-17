"""Seeds four invented instruments with finalized repair reports so the repeat repair flag
(docs/features/repeat-repair-flag/) has each of its states to show in a demo:

- TST-R001: a fluidics repair, then another fluidics repair 50 days later (a repeat by fault category);
- TST-R002: a repair replacing an invented part, then a repair with another fault category and the same
  part (a repeat by part only); the later one has a fault noticed date a week before its report date;
- TST-R003: two repairs with the same fault category 532 days apart (outside the default 365-day window);
- TST-R004: a repair with no fault category and no parts, then an optics repair 30 days later
  (could not compare: the earlier repair had nothing to compare).

**Not wired into `app.main`'s lifespan and not run by any deploy script**, for the same reason as the
other demo seeds: that lifespan also backs the test-suite databases, which assert on exact counts. Run it
by hand against your own dev database, after `seed_templates` (it uses the generic repair template; without
it, it adds nothing):

    python -m app.seed_repeat_repair_demo

Invented data only (plan D-2, AC-22): one model "Invented Repeat Model" by "Invented Maker", serial numbers
TST-R001 to TST-R004, an invented part, and no lab manager, technician, issuer, vendor, contract or price.
Fault categories are the repair template's own choices, as stored. No migration and no new table: the rows
go into the existing instruments, reports, attachments and extraction jobs tables.

The report dates are fixed; `finalized_at` is the time of the run, so Home's repeat repair card (the last 30
days by finalized time) lists the two repeats for 30 days after seeding.

Idempotent: an instrument is found by its serial number, and a report by its instrument, its report date
and the placeholder file name its attachment gets (as `seed_trend_demo` does), so a second run adds nothing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import (
    DEFAULT_INSTRUMENT_TYPE_KEY,
    Attachment,
    ExtractionJob,
    ExtractionJobKind,
    ExtractionJobStatus,
    Instrument,
    Report,
    ReportStatus,
)
from app.seed_trend_demo import _make_placeholder_pdf
from app.services.templates import resolve_template

settings = get_settings()

MODEL = "Invented Repeat Model"
MAKER = "Invented Maker"
# The attachment file name every report of this seed gets; with the instrument and the date it finds the report again.
PLACEHOLDER_NAME = "repeat_repair_seed_placeholder.pdf"

# An invented part (name and number), replaced on both TST-R002 repairs.
PART = {"part_name": "Invented Sheath Valve", "part_number": "INV-SV-0001", "qty": 1}


@dataclass(frozen=True)
class DemoRepair:
    report_date: date
    categories: list[str] = field(default_factory=list)
    parts: list[dict] = field(default_factory=list)
    fault_noticed_date: date | None = None


# serial number -> (instrument name, repairs oldest first)
INSTRUMENTS: dict[str, tuple[str, list[DemoRepair]]] = {
    # A repeat by fault category: 50 days apart.
    "TST-R001": (
        "Repeat demo unit 1",
        [DemoRepair(date(2026, 8, 3), ["fluidics"]), DemoRepair(date(2026, 9, 22), ["fluidics"])],
    ),
    # A repeat by part only: the categories differ, the part is the same; the later fault was noticed first.
    "TST-R002": (
        "Repeat demo unit 2",
        [
            DemoRepair(date(2026, 6, 15), ["electronics"], [PART]),
            DemoRepair(date(2026, 10, 12), ["fluidics"], [PART], fault_noticed_date=date(2026, 10, 5)),
        ],
    ),
    # The same category 532 days apart: outside the default 365-day window, so no repeat.
    "TST-R003": (
        "Repeat demo unit 3",
        [DemoRepair(date(2024, 11, 4), ["electronics"]), DemoRepair(date(2026, 4, 20), ["electronics"])],
    ),
    # Could not compare: the earlier repair has no fault category and no parts.
    "TST-R004": (
        "Repeat demo unit 4",
        [DemoRepair(date(2026, 10, 26)), DemoRepair(date(2026, 11, 25), ["optics"])],
    ),
}


def find_instrument(db: Session, serial_number: str) -> Instrument | None:
    return db.scalars(select(Instrument).where(Instrument.serial_number == serial_number)).first()


def find_repair_report(db: Session, instrument: Instrument, report_date: date) -> Report | None:
    """The report this seed made on `instrument` for `report_date`, if any."""
    return db.scalars(
        select(Report)
        .join(Attachment, Attachment.report_id == Report.id)
        .where(
            Report.instrument_id == instrument.id,
            Report.report_date == report_date,
            Attachment.original_filename == PLACEHOLDER_NAME,
        )
        .order_by(Report.created_at, Report.id)
    ).first()


def _fields(repair: DemoRepair) -> dict:
    fields: dict = {
        "fault_description": "Invented fault (demo data)",
        "work_performed": "Invented repair narrative (demo data)",
        "components_replaced": [dict(p) for p in repair.parts],
    }
    if repair.categories:
        fields["fault_category"] = list(repair.categories)
    return fields


def _add_report(db: Session, instrument: Instrument, template_id, repair: DemoRepair, now: datetime) -> Report:
    report = Report(
        instrument_id=instrument.id,
        template_id=template_id,
        status=ReportStatus.finalized,
        extracted_fields=_fields(repair),
        report_date=repair.report_date,
        fault_noticed_date=repair.fault_noticed_date,
        finalized_at=now,
    )
    db.add(report)
    db.flush()

    pdf_bytes = _make_placeholder_pdf(
        [
            "Demo seed data - repeat repair flag",
            "",
            f"Placeholder for a {repair.report_date.isoformat()} repair report on {instrument.serial_number}.",
            "Invented values, generated to show the repeat repair flag in a demo. See",
            "backend/app/seed_repeat_repair_demo.py for the exact values and why.",
        ]
    )
    attachment_dir = settings.attachment_storage_path / str(report.id)
    attachment_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = attachment_dir / PLACEHOLDER_NAME
    pdf_path.write_bytes(pdf_bytes)

    attachment = Attachment(
        report_id=report.id,
        file_path=str(pdf_path),
        original_filename=pdf_path.name,
        file_type="application/pdf",
        page_count=1,
    )
    db.add(attachment)
    db.flush()

    db.add(
        ExtractionJob(
            attachment_id=attachment.id,
            kind=ExtractionJobKind.classify,
            status=ExtractionJobStatus.succeeded,
            classification={
                "instrument": {"value": MODEL, "confidence": 0.97},
                "report_type": {"value": "repair", "confidence": 0.95},
            },
            started_at=now,
            completed_at=now,
        )
    )
    db.add(
        ExtractionJob(
            attachment_id=attachment.id,
            kind=ExtractionJobKind.extract,
            status=ExtractionJobStatus.succeeded,
            field_confidences={name: 0.9 for name in report.extracted_fields},
            started_at=now,
            completed_at=now,
        )
    )
    return report


def seed(db: Session) -> list[Report]:
    template = resolve_template(db, instrument_type=DEFAULT_INSTRUMENT_TYPE_KEY, report_type="repair", model=MODEL)
    if template is None:
        # seed_templates hasn't run yet.
        return []

    now = datetime.now(timezone.utc)
    rows: list[Report] = []
    for serial_number, (name, repairs) in INSTRUMENTS.items():
        instrument = find_instrument(db, serial_number)
        if instrument is None:
            # The model record is made from the model text on flush (instrument_models._link_instruments).
            instrument = Instrument(
                name=name,
                instrument_type=DEFAULT_INSTRUMENT_TYPE_KEY,
                model=MODEL,
                manufacturer=MAKER,
                serial_number=serial_number,
            )
            db.add(instrument)
            db.flush()
        for repair in repairs:
            existing = find_repair_report(db, instrument, repair.report_date)
            rows.append(existing or _add_report(db, instrument, template.id, repair, now))

    db.commit()
    for row in rows:
        db.refresh(row)
    return rows


if __name__ == "__main__":
    with SessionLocal() as session:
        rows = seed(session)
        print(f"Seeded/found {len(rows)} repair reports on {MODEL}:")
        for row in rows:
            print(f"  - {row.report_date}")
