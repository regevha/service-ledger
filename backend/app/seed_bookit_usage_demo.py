"""Seeds invented BookitLab usage data so the usage figures (docs/features/bookit-usage/) have something to show
in a demo:

- one model "Invented Usage Model" by "Invented Maker" and three instruments: TST-U001 (BookitLab asset TST-A001),
  TST-U002 (asset TST-A002) and TST-U003 (no asset ID, so it shows "no usage data");
- 24 reservations on each of TST-A001 and TST-A002, four a month from June to November 2026, with the statuses
  Completed, Approved, Cancelled and No Show, and three on TST-A099, an asset no instrument is matched to;
- five finalized repairs with fault and service dates: four on TST-U001 and TST-U002 inside the covered months
  (so repairs per 100 hours shows for the model), one of them on TST-U001 with a downtime that overlaps bookings,
  and one on TST-U003, which has no usage.

**Not wired into `app.main`'s lifespan and not run by any deploy script**, for the same reason as the other demo
seeds: that lifespan also backs the test-suite databases, which assert on exact counts. Run it by hand against your
own dev database, after `seed_templates` (it uses the generic repair template; without it, it adds nothing):

    python -m app.seed_bookit_usage_demo

Invented data only: no lab manager, technician, issuer or distributor, and on the reservations no person, group,
budget or remark (the table has no column for them; the service group is left empty). The dates are fixed; times
are wall-clock times without a time zone, as BookitLab exports them.

Idempotent: an instrument is found by its serial number, a reservation by its BookitLab ID, and a report by its
instrument, its report date and the placeholder file name its attachment gets, so a second run adds nothing. An
instrument found without an asset ID gets this seed's one; an asset ID already set is left as it is.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import (
    DEFAULT_INSTRUMENT_TYPE_KEY,
    Attachment,
    BookitReservation,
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

MODEL = "Invented Usage Model"
MAKER = "Invented Maker"
# The attachment file name every report of this seed gets; with the instrument and the date it finds the report again.
PLACEHOLDER_NAME = "bookit_usage_seed_placeholder.pdf"

# serial number -> (instrument name, BookitLab asset ID or None)
INSTRUMENTS: dict[str, tuple[str, str | None]] = {
    "TST-U001": ("Usage demo unit 1", "TST-A001"),
    "TST-U002": ("Usage demo unit 2", "TST-A002"),
    "TST-U003": ("Usage demo unit 3", None),
}
UNMATCHED_ASSET = "TST-A099"

MONTHS = (6, 7, 8, 9, 10, 11)  # 2026
DAYS = (3, 10, 17, 24)
# The status of each asset's reservations in order (eight long, so three rounds over 24 reservations):
# 12 Completed, 6 Approved, 3 Cancelled, 3 No Show per asset.
STATUS_CYCLE = ("Completed", "Approved", "Completed", "Cancelled", "Completed", "Approved", "No Show", "Completed")


@dataclass(frozen=True)
class DemoReservation:
    bookit_id: str
    asset_id: str
    instrument_name: str
    start_at: datetime
    hours: Decimal
    status: str

    @property
    def end_at(self) -> datetime:
        return self.start_at + timedelta(hours=float(self.hours))


def _reservations() -> list[DemoReservation]:
    rows: list[DemoReservation] = []
    for n, (asset_id, unit_name) in enumerate((("TST-A001", "Invented Usage Unit 1"), ("TST-A002", "Invented Usage Unit 2")), 1):
        i = 0
        for month in MONTHS:
            for day in DAYS:
                rows.append(
                    DemoReservation(
                        bookit_id=f"TST-B{n}{i + 1:03d}",
                        asset_id=asset_id,
                        instrument_name=unit_name,
                        start_at=datetime(2026, month, day, 9, 0),
                        hours=Decimal(2 + i % 3) + (Decimal("0.5") if n == 2 else Decimal(0)),
                        status=STATUS_CYCLE[i % len(STATUS_CYCLE)],
                    )
                )
                i += 1
    for i, (start, status) in enumerate(
        ((datetime(2026, 7, 6, 13, 0), "Completed"), (datetime(2026, 8, 20, 10, 0), "Completed"),
         (datetime(2026, 9, 14, 8, 30), "Cancelled")),
        1,
    ):
        rows.append(DemoReservation(f"TST-B9{i:03d}", UNMATCHED_ASSET, "Invented Unmatched Unit", start, Decimal(3), status))
    return rows


RESERVATIONS = _reservations()


@dataclass(frozen=True)
class DemoRepair:
    serial_number: str
    fault_noticed_date: date
    report_date: date  # the service date
    category: str


REPAIRS = (
    # Downtime 8 to 12 August overlaps TST-A001's booking on 10 August.
    DemoRepair("TST-U001", date(2026, 8, 8), date(2026, 8, 12), "fluidics"),
    DemoRepair("TST-U001", date(2026, 10, 14), date(2026, 10, 16), "optics"),
    DemoRepair("TST-U002", date(2026, 7, 7), date(2026, 7, 9), "electronics"),
    DemoRepair("TST-U002", date(2026, 11, 2), date(2026, 11, 5), "fluidics"),
    # TST-U003 has no usage data.
    DemoRepair("TST-U003", date(2026, 9, 1), date(2026, 9, 2), "electronics"),
)


def find_instrument(db: Session, serial_number: str) -> Instrument | None:
    return db.scalars(select(Instrument).where(Instrument.serial_number == serial_number)).first()


def find_reservation(db: Session, bookit_id: str) -> BookitReservation | None:
    return db.scalars(select(BookitReservation).where(BookitReservation.bookit_id == bookit_id)).first()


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


def _add_report(db: Session, instrument: Instrument, template_id, repair: DemoRepair, now: datetime) -> Report:
    report = Report(
        instrument_id=instrument.id,
        template_id=template_id,
        status=ReportStatus.finalized,
        extracted_fields={
            "fault_description": "Invented fault (demo data)",
            "work_performed": "Invented repair narrative (demo data)",
            "components_replaced": [],
            "fault_category": [repair.category],
        },
        report_date=repair.report_date,
        fault_noticed_date=repair.fault_noticed_date,
        finalized_at=now,
    )
    db.add(report)
    db.flush()

    pdf_bytes = _make_placeholder_pdf(
        [
            "Demo seed data - BookitLab usage",
            "",
            f"Placeholder for a {repair.report_date.isoformat()} repair report on {instrument.serial_number}.",
            "Invented values, generated to show the usage figures in a demo. See",
            "backend/app/seed_bookit_usage_demo.py for the exact values and why.",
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


def _reservation_row(item: DemoReservation, instrument_id) -> BookitReservation:
    booked_on = item.start_at - timedelta(days=7)
    return BookitReservation(
        bookit_id=item.bookit_id,
        asset_id=item.asset_id,
        instrument_id=instrument_id,
        equipment_id=f"TST-E{item.asset_id[-3:]}",
        instrument_name=item.instrument_name,
        start_at=item.start_at,
        end_at=item.end_at,
        record_date=booked_on,
        status=item.status,
        cancelled_before="24:00:00" if item.status == "Cancelled" else None,
        usage_count=1 if item.status in ("Completed", "Approved") else 0,
        duration_hours=item.hours,
        last_modified_at=booked_on,
    )


def seed(db: Session) -> tuple[list[BookitReservation], list[Report]]:
    template = resolve_template(db, instrument_type=DEFAULT_INSTRUMENT_TYPE_KEY, report_type="repair", model=MODEL)
    if template is None:
        # seed_templates hasn't run yet.
        return [], []

    now = datetime.now(timezone.utc)
    units: dict[str, Instrument] = {}
    for serial_number, (name, asset_id) in INSTRUMENTS.items():
        instrument = find_instrument(db, serial_number)
        if instrument is None:
            # The model record is made from the model text on flush (instrument_models._link_instruments).
            instrument = Instrument(
                name=name,
                instrument_type=DEFAULT_INSTRUMENT_TYPE_KEY,
                model=MODEL,
                manufacturer=MAKER,
                serial_number=serial_number,
                bookit_asset_id=asset_id,
            )
            db.add(instrument)
        elif instrument.bookit_asset_id is None and asset_id is not None:
            instrument.bookit_asset_id = asset_id
        db.flush()
        units[serial_number] = instrument

    # The reservations' instrument_id follows the current matches (plan D-6).
    matched = {u.bookit_asset_id: u.id for u in db.scalars(select(Instrument).where(Instrument.bookit_asset_id.is_not(None)))}
    reservations = [
        find_reservation(db, item.bookit_id) or _reservation_row(item, matched.get(item.asset_id)) for item in RESERVATIONS
    ]
    db.add_all(reservations)
    db.flush()

    reports = []
    for repair in REPAIRS:
        instrument = units[repair.serial_number]
        existing = find_repair_report(db, instrument, repair.report_date)
        reports.append(existing or _add_report(db, instrument, template.id, repair, now))

    db.commit()
    for row in (*reservations, *reports):
        db.refresh(row)
    return reservations, reports


if __name__ == "__main__":
    with SessionLocal() as session:
        reservations, reports = seed(session)
        print(f"Seeded/found {len(reservations)} BookitLab reservations and {len(reports)} repair reports on {MODEL}.")
