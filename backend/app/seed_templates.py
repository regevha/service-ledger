"""Seeds the report_templates rows described in spec §5 (v0.12, plus
installation_upgrade) and three model-specific rows for the Cytek Aurora and
CytoFLEX S.

Field lists are transcribed field-for-field from the spec's tables — see
SL-ARCH-001 §5 for the unit notes and the rationale behind each template's
shape (why repair and, as of v0.12, preventive_maintenance both stay one
shared row, why JSONB over a wide
table, etc). This module only encodes the already-decided shape; run it once
against a fresh database via `python -m app.seed_templates`.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import DEFAULT_INSTRUMENT_TYPE_KEY, ReportTemplate, ReportType

# Checked against four real BD Care EU Work Order Service Reports — two
# LSRFortessa repairs, a FACSAria III repair, and a FACSDiscover S8 repair —
# making this the only template confirmed against a document from every
# model in scope. All four map cleanly with zero schema changes across the
# whole set; see SL-ARCH-001 §5, §12 (v0.12).
REPAIR_FIELDS = [
    {
        "name": "fault_description",
        "type": "text",
        "unit": None,
        "notes": "reported symptom (the form's subject line + description)",
    },
    {
        "name": "root_cause",
        "type": "text",
        "unit": None,
        "notes": "matches the form's own \"Cause\" section; empty when the form does not state it",
        "optional": True,
    },
    {
        "name": "work_performed",
        "type": "text",
        "unit": None,
        "notes": "diagnostic/repair narrative (\"Work Performed / Solution Comments\")",
    },
    {
        "name": "components_replaced",
        "type": "object[]",
        "unit": None,
        "notes": "one entry per part; mirrors the form's \"Parts Used\" table",
        # A list of {name, type} columns, not a {name: type} dict — see
        # ItemSchemaColumn's docstring (schemas.py) for why: this is exactly
        # the column order the object-array table renders, and a dict's key
        # order doesn't survive Postgres's JSONB storage.
        "item_schema": [
            {"name": "part_name", "type": "text"},
            {"name": "part_number", "type": "text"},
            {"name": "qty", "type": "number"},
        ],
    },
    {"name": "labor_hours", "type": "number", "unit": "hours", "notes": "rounded total from the form's \"Labor\" line"},
    {
        "name": "fault_category",
        "type": "enum[]",
        "unit": None,
        "notes": "lab-manager-assigned, not on the source form; any number of the choices (repair reports only)",
        "inferred_by_model": True,
        "accept_level": 0.6,
        "options": ["fluidics", "optics", "electronics", "software"],
    },
]

# v0.12: redesigned from a guessed per-model boolean checklist to this shared,
# repair-shaped template after checking a real LSRFortessa half-year PM
# report. The real form carries no discrete per-check booleans anywhere —
# it's the same free-text "Work Performed" narrative as a repair report, plus
# Parts/Labor/Travel tables, plus one section repair reports don't have:
# a "Calibrated Tools" table of external metrology equipment used during the
# visit. laser_hours_logged, firmware_version_verified, and next_pm_due were
# all dropped — none appear on the real form, and next_pm_due duplicated the
# `reports.next_service_due` real column that already exists across every
# report type (§5). The per-model split was dropped too, on the same
# evidence-over-guess basis repair's per-model split was dropped in v0.9:
# nothing on the real form is model-specific. Checked against two real
# documents so far — an LSRFortessa visit and a FACSDiscover S8 visit, the
# latter's own imaging/optical checks sitting in the same free-text
# narrative rather than as discrete fields. Only a FACSAria III PM report
# remains unchecked — see §12.
PM_FIELDS = [
    {
        "name": "service_description",
        "type": "text",
        "unit": None,
        "notes": "the form's subject + description lines — often just \"Preventive Maintenance\" verbatim",
    },
    {
        "name": "work_performed",
        "type": "text",
        "unit": None,
        "notes": "the maintenance narrative (cleaning, PM-kit exchange, checks performed, CS&T baseline, final inspection outcome)",
    },
    {
        "name": "components_replaced",
        "type": "object[]",
        "unit": None,
        "notes": "one entry per part; mirrors the form's \"Parts Used\" table (PM kits, not fault repairs)",
        "item_schema": [
            {"name": "part_name", "type": "text"},
            {"name": "part_number", "type": "text"},
            {"name": "qty", "type": "number"},
        ],
    },
    {"name": "labor_hours", "type": "number", "unit": "hours", "notes": "rounded total from the form's \"Labor\" line"},
]

# Installation / upgrade visits (BD task code T107, "Install: Options,
# Upgrades, S/W"). Shaped from one real document so far — an S8 software
# upgrade from 6.2 to 6.3 — which, like the PM and repair forms, carries a
# Subject + Description, a free-text "Work Performed" narrative, a Parts Used
# table (empty for a software-only upgrade) and a Labor line, and no discrete
# checklist fields. Hardware option installs are still unchecked against a
# real form; if one needs a field this lacks, add it here. One shared row for
# every model, on the same evidence-over-guess basis as repair and PM.
INSTALL_UPGRADE_FIELDS = [
    {
        "name": "service_description",
        "type": "text",
        "unit": None,
        "notes": "the form's subject + description lines (e.g. \"Software upgrade from 6.2 to 6.3\")",
    },
    {
        "name": "work_performed",
        "type": "text",
        "unit": None,
        "notes": "what was installed or upgraded, and the checks run afterwards",
    },
    {
        "name": "components_replaced",
        "type": "object[]",
        "unit": None,
        "notes": "one entry per part; mirrors the form's \"Parts Used\" table (parts replaced) — often empty for a software upgrade",
        "item_schema": [
            {"name": "part_name", "type": "text"},
            {"name": "part_number", "type": "text"},
            {"name": "qty", "type": "number"},
        ],
    },
    {"name": "labor_hours", "type": "number", "unit": "hours", "notes": "rounded total from the form's \"Labor\" line"},
]


# ---------------------------------------------------------------------------
# Model-specific templates for the two instruments from the Hebrew service
# reports (docs: claude/proposal-hebrew-translation.md). They are shaped from
# the two real forms and only for the report types those forms show, on the
# same evidence-over-guess basis as the rest of this file; any other report
# type for these models falls back to the shared row. Both forms are
# translated and accepted by a person before extraction reads them, so the
# notes below describe the accepted English.
# ---------------------------------------------------------------------------

# Cytek Aurora, sigma diagnostics form (call 2046): a Hebrew form with a service
# description, notes, a parts table (Cytek part numbers start N7-), a customer
# order number, and travel and work numbers with no unit. The QC printout
# pages that follow it are ignored by the scan. The customer found travel
# useless, so no travel field exists here.
_CYTEK_PARTS = {
    "name": "components_replaced",
    "type": "object[]",
    "unit": None,
    "notes": "one entry per row of the form's parts table (Cytek part numbers start N7-); empty when none",
    "item_schema": [
        {"name": "part_name", "type": "text"},
        {"name": "part_number", "type": "text"},
        {"name": "qty", "type": "number"},
    ],
}
_CYTEK_COMMON = [
    {
        "name": "service_description",
        "type": "text",
        "unit": None,
        "notes": "the form's service line (e.g. \"ESP System Upgrade\")",
    },
    {
        "name": "work_performed",
        "type": "text",
        "unit": None,
        "notes": "the actions and notes written on the form; instrument QC printouts are not part of it",
    },
    _CYTEK_PARTS,
    {
        "name": "labor_hours",
        "type": "number",
        "unit": "hours",
        "notes": "the work number on the form; an unmarked number on a work line is hours. Travel is not recorded",
    },
]
CYTEK_AURORA_INSTALL_FIELDS = [dict(f) for f in _CYTEK_COMMON]
CYTEK_AURORA_PM_FIELDS = [dict(f) for f in _CYTEK_COMMON]

# CytoFLEX S, Omega Distribution form (SC99R900001): a one-page repair report with a fault
# description, a free-text repair description, a work table in clock time
# (HH:MM), no parts table, and a customer
# approval block that is often blank. Travel is empty on purpose.
CYTOFLEX_S_REPAIR_FIELDS = [
    {"name": "fault_description", "type": "text", "unit": None, "notes": "the form's fault description and details"},
    {
        "name": "root_cause",
        "type": "text",
        "unit": None,
        "notes": "the cause as the engineer states it in the repair description; empty when none is given",
        "optional": True,
    },
    {"name": "work_performed", "type": "text", "unit": None, "notes": "the repair description (what was found, replaced, and checked)"},
    {
        "name": "components_replaced",
        "type": "object[]",
        "unit": None,
        "notes": "parts named in the repair text (the form has no parts table); empty when none",
        "item_schema": [
            {"name": "part_name", "type": "text"},
            {"name": "part_number", "type": "text"},
            {"name": "qty", "type": "number"},
        ],
    },
    {
        "name": "labor_hours",
        "type": "number",
        "unit": "hours",
        "notes": "the total of the work-hours row, printed as HH:MM (01:25 is 1.5 hours once rounded); travel is not recorded",
    },
    {
        "name": "fault_category",
        "type": "enum[]",
        "unit": None,
        "notes": "lab-manager-assigned, not on the source form; any number of the choices (repair reports only)",
        "inferred_by_model": True,
        "accept_level": 0.6,
        "options": ["fluidics", "optics", "electronics", "software"],
    },
]

# (report_type, model) -> field list. model=None means the NULL-model
# fallback row (§2, §5): applies to every model of the instrument_type unless
# a model-specific row exists for the same report_type. Repair (v0.9) and
# preventive_maintenance (v0.12) both collapsed to a single shared row once
# checked against real documents. There is no calibration type any more: lab
# users asked for it to be removed (the baseline migration).
TEMPLATE_ROWS: list[tuple[ReportType, str | None, list[dict]]] = [
    (ReportType.repair, None, REPAIR_FIELDS),
    (ReportType.preventive_maintenance, None, PM_FIELDS),
    (ReportType.installation_upgrade, None, INSTALL_UPGRADE_FIELDS),
    (ReportType.installation_upgrade, "Cytek Aurora", CYTEK_AURORA_INSTALL_FIELDS),
    (ReportType.preventive_maintenance, "Cytek Aurora", CYTEK_AURORA_PM_FIELDS),
    (ReportType.repair, "CytoFLEX S", CYTOFLEX_S_REPAIR_FIELDS),
]


def seed(db: Session, *, prune_obsolete: bool = False) -> list[ReportTemplate]:
    """Inserts every row in TEMPLATE_ROWS that is missing and returns the rows for
    TEMPLATE_ROWS (inserted or already there). Insert-only: a row that exists is
    never overwritten and no row is ever deleted, so a template someone edited or
    imported (see services/template_transfer.py) survives SEED_ON_STARTUP. A change
    to a field list here reaches a new database only; an existing one is edited in the
    app or imported. `prune_obsolete` is kept for old callers and does nothing."""
    created = []
    for report_type, model, fields in TEMPLATE_ROWS:
        existing = (
            db.query(ReportTemplate)
            .filter(
                ReportTemplate.instrument_type == DEFAULT_INSTRUMENT_TYPE_KEY,
                ReportTemplate.report_type == report_type,
                ReportTemplate.model == model,
            )
            .one_or_none()
        )
        if existing:
            created.append(existing)
            continue
        row = ReportTemplate(
            instrument_type=DEFAULT_INSTRUMENT_TYPE_KEY,
            report_type=report_type,
            model=model,
            field_schema={"fields": fields},
        )
        db.add(row)
        created.append(row)
    db.commit()
    for row in created:
        db.refresh(row)
    return created


if __name__ == "__main__":
    with SessionLocal() as session:
        rows = seed(session)
        print(f"Seeded {len(rows)} report_templates rows:")
        for row in rows:
            print(f"  - {row.report_type.value:26s} model={row.model or '(any)'}")
        # Field aliases are part of the same first-run setup (idempotent).
        from app import seed_field_aliases

        groups = seed_field_aliases.seed(session)
        print(f"Created {len(groups)} field alias groups.")
