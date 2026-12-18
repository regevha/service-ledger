"""Seeds about 80 finalized reports over the last ten weeks, each with a first reading and some corrections, so the
Admin "Reading accuracy" page has something to show in a demo: a rising weekly line toward the 99% goal, the
fields that miss most, and a few Hebrew reports whose translation said "laser direction" for laser alignment.

Synthetic presentation data, not from real documents. Not run at startup (the test databases assert on report
counts); run it by hand against a development database:

    python -m app.seed_accuracy_demo

Idempotent: keyed on the file name of the placeholder attachment every report of this seed gets (a value it already
writes), so a second run does nothing. It writes no technician name. The instruments that get its reports get an
invented lab manager where none is set (`seed_demo_reports.give_demo_lab_managers`).
"""
from __future__ import annotations

import random
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import (
    Attachment,
    ExtractionJob,
    ExtractionJobKind,
    ExtractionJobStatus,
    Instrument,
    Report,
    ReportStatus,
    ReportType,
    Translation,
    TranslationStatus,
)
from app.seed_demo_reports import give_demo_lab_managers
from app.seed_trend_demo import _make_placeholder_pdf
from app.services.templates import resolve_template

settings = get_settings()

# The attachment file name every report of this seed gets; finding one means the seed already ran.
PLACEHOLDER_NAME = "accuracy_demo.pdf"
WEEKS = 10
PER_WEEK = 8

FAULTS = ["Clog in the sample line", "Laser power low on the blue laser", "Fluidics pressure alarm", "Noisy signal on the violet detectors", "Sort stream unstable"]
CAUSES = ["Worn pinch valve", "Air in the sheath filter", "Dirty flow cell", "Loose fibre connector", "Aged laser module"]
WORK = [
    "Cleaned the flow cell and replaced the sheath filter; ran CST, passed.",
    "Laser alignment checked and adjusted; ran QC beads, all detectors in range.",
    "Replaced the pinch valve and ran a fluidics startup; no alarms.",
    "Recalibrated the fluidics pressure and checked for leaks.",
]
# A read value and what a person approved instead, per field: the kind of mistakes the page should show.
MISREADS = {
    "labor_hours": lambda v: (v + 0.5, v),
    "fault_description": lambda v: (v + " S/N R1000000042", v),
    "root_cause": lambda v: ("Dirty", v),
    "work_performed": lambda v: (v.replace("Laser alignment", "Laser direction"), v),
    "service_description": lambda v: ("PM", v),
}


def _value(field: dict, rng: random.Random):
    name, kind = field["name"], field["type"]
    if name == "labor_hours":
        return rng.choice([1.0, 1.5, 2.0, 2.5, 3.0, 4.0])
    if name == "fault_description":
        return rng.choice(FAULTS)
    if name == "root_cause":
        return rng.choice(CAUSES)
    if name in ("work_performed", "service_description"):
        return rng.choice(WORK)
    if kind == "number":
        return round(rng.uniform(1, 50), 1)
    if kind == "enum" and field.get("options"):
        return rng.choice(field["options"])
    if kind == "text":
        return "As per checklist"
    return None


def seed(db: Session) -> int:
    if db.query(Attachment.id).filter(Attachment.original_filename == PLACEHOLDER_NAME).first():
        return 0
    instruments = db.query(Instrument).order_by(Instrument.name).all()
    if not instruments:
        return 0
    rng = random.Random(7)
    today = date.today()
    made = 0
    used: list[Instrument] = []
    for week in range(WEEKS):
        # Earlier weeks miss more: from about 1 field in 4 down to about 1 in 100.
        miss_rate = 0.25 * (1 - week / (WEEKS - 1)) ** 1.5 + 0.01
        monday = today - timedelta(days=today.weekday()) - timedelta(weeks=WEEKS - 1 - week)
        for i in range(PER_WEEK):
            instrument = instruments[(week * PER_WEEK + i) % len(instruments)]
            report_type = ReportType.repair if i % 2 == 0 else ReportType.preventive_maintenance
            template = resolve_template(db, instrument_type=instrument.instrument_type, report_type=report_type.value, model=instrument.model)
            if template is None:
                continue
            original: dict = {}
            kept: dict = {}
            confidences: dict = {}
            hebrew = i == 3 and week % 2 == 1
            for field in template.field_schema.get("fields", []):
                value = _value(field, rng)
                if value is None:
                    continue
                read = value
                if field["name"] == "work_performed" and hebrew:
                    value = WORK[1]
                    read = value.replace("Laser alignment", "Laser direction") if week < 7 else value
                elif field["name"] in MISREADS and rng.random() < miss_rate:
                    read, value = MISREADS[field["name"]](value)
                original[field["name"]] = read
                kept[field["name"]] = value
                # A miss is usually, not always, less sure than a hit, so the confidence bands show a real gap.
                confidences[field["name"]] = round(rng.uniform(0.45, 0.9) if read != value and rng.random() < 0.7 else rng.uniform(0.8, 0.99), 2)
            finalized = datetime.combine(min(monday + timedelta(days=i % 5), today), time(10 + i), tzinfo=timezone.utc)
            report = Report(
                instrument_id=instrument.id,
                template_id=template.id,
                status=ReportStatus.finalized,
                original_fields=original,
                extracted_fields=kept,
                report_date=finalized.date() - timedelta(days=1),
                created_at=finalized - timedelta(hours=2),
                finalized_at=finalized,
            )
            db.add(report)
            db.flush()
            folder = settings.attachment_storage_path / str(report.id)
            folder.mkdir(parents=True, exist_ok=True)
            pdf = folder / PLACEHOLDER_NAME
            pdf.write_bytes(_make_placeholder_pdf(["Demo seed data - reading accuracy", "", "Synthetic report, see backend/app/seed_accuracy_demo.py."]))
            attachment = Attachment(report_id=report.id, file_path=str(pdf), original_filename=pdf.name, file_type="application/pdf", page_count=1)
            db.add(attachment)
            db.flush()
            db.add(
                ExtractionJob(
                    attachment_id=attachment.id,
                    kind=ExtractionJobKind.extract,
                    status=ExtractionJobStatus.succeeded,
                    field_confidences=confidences,
                    # Two invented prompt versions: the later one is the "improved" prompt.
                    params={"prompt_hash": "demoprompt-a" if week < 5 else "demoprompt-b", "model": "demo-model"},
                    started_at=finalized - timedelta(hours=2),
                    completed_at=finalized - timedelta(hours=2),
                )
            )
            if hebrew:
                model_text = f"Service report (demo translation)\nWork: {original.get('work_performed', WORK[1])}\nEngineer signature: signed."
                db.add(
                    Translation(
                        attachment_id=attachment.id,
                        status=TranslationStatus.accepted,
                        source_language="he",
                        hebrew_share=0.8,
                        model_text=model_text,
                        accepted_text=model_text.replace("Laser direction", "Laser alignment"),
                        reader="stub",
                        accepted_at=finalized,
                    )
                )
            used.append(instrument)
            made += 1
    give_demo_lab_managers(used)
    db.commit()
    return made


if __name__ == "__main__":
    with SessionLocal() as session:
        print(f"Seeded {seed(session)} finalized demo reports with first readings and corrections.")
