"""The vendor summary of one fault pattern for one institute (docs/features/fleet-fault-patterns/API.md,
"Vendor summary"; plan decisions D-4, D-9 to D-11).

One builder (`build_summary`) makes the preview; the PDF (`render_summary_pdf`) and the CSV rows
(`summary_csv_rows`) are drawn from what it returns and nothing else, so the preview shows exactly what the
files hold (AC-16). Everything is built in memory on each request: nothing is stored and nothing is sent
to Claude (AC-19).

Only stored, approved values of the pattern's finalized repairs are read (AC-21): the report date, the
fault categories, the parts table, the fault description and the root cause, the instrument's serial
number, the model record's name and maker, and the institute's name. Never the instrument's name, a report
id, a link, a person field (lab manager, technician, issuer), email source data, work-order or contract
numbers, prices, labor hours or documents (AC-18).

Free text (each fault category, part name, fault description, root cause, and the pattern label) goes
through `privacy.scrub_text` again, then the serial numbers of the pattern's units at other institutes and
those institutes' names are removed from it, so only their count (`units_elsewhere`) says anything about
them (AC-23, R-10).
"""
from __future__ import annotations

import math
import re
import uuid
from datetime import date
from io import BytesIO

from reportlab.lib import colors  # type: ignore[import-untyped]  # no stubs; as in pdf_report.py, which the baseline counts
from reportlab.lib.pagesizes import LETTER  # type: ignore[import-untyped]  # no stubs; as in pdf_report.py, which the baseline counts
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet  # type: ignore[import-untyped]  # no stubs; as in pdf_report.py, which the baseline counts
from reportlab.lib.units import inch  # type: ignore[import-untyped]  # no stubs; as in pdf_report.py, which the baseline counts
from reportlab.platypus import (  # type: ignore[import-untyped]  # no stubs; as in pdf_report.py, which the baseline counts
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models, schemas
from app.services.domain_errors import ConflictError, InvalidError, NotFoundError
from app.services.fault_patterns import (
    CATEGORY,
    MIN_UNITS,
    WINDOW_DAYS,
    active_pattern,
    institution_of,
)
from app.services.pdf_report import _safe
from app.services.privacy import scrub_text

TITLE = "Fault pattern summary"
NO_INSTITUTE = "No institute recorded"
LEFT_OUT_NOTE = (
    "Left out on purpose: people's names and contact details, email sender details, contract and work-order "
    "numbers, prices, report documents and page images, and links into the app."
)
NONE_GROUP = "none"  # the `institution` value for the units with no institute recorded

NO_PATTERN_KEY = "Say which fault pattern."
BAD_INSTITUTION = 'institution must be an institute id or "none".'
NO_ACTIVE_PATTERN = "No active fault pattern matches this. It may have ended or changed; reload the patterns."
PICK_INSTITUTION = "Pick the institute for the summary: this pattern has units at more than one."
NOT_AT_INSTITUTION = "None of this pattern's units are at that institute."

CSV_HEADER = [
    "model",
    "manufacturer",
    "pattern",
    "institute",
    "serial_number",
    "report_date",
    "fault_category",
    "parts",
    "fault_description",
    "root_cause",
]

_EM_DASH = "—"
_UNSET = object()  # `institution` left out (as opposed to the "none" group)


def _tidy(text: str) -> str:
    """The same tidying `scrub_text` ends with, after words were removed."""
    out = re.sub(r"[ \t]{2,}", " ", text)
    return re.sub(r"\s+/\s*$", "", out).lstrip(" ,;.-–").rstrip(" ,;-–").strip()


class _Cleaner:
    """Scrubs free text again and removes the given words (other institutes' serial numbers and names),
    whole value, case ignored, and the listed reports' own people as whole words: the technician's and lab
    manager's names whole (case ignored) and each part of 3 or more letters as written, an email sender's
    label and address whole (case ignored).
    A value that ends up empty is None."""

    def __init__(self, hidden: set[str], people: set[str] | None = None, phrases: set[str] | None = None):
        words = sorted({w.strip() for w in hidden if w and w.strip()}, key=len, reverse=True)
        self._pattern = re.compile("|".join(re.escape(w) for w in words), re.IGNORECASE) if words else None
        # A person's whole name, an email sender's label and address: whole words, case ignored. A single part
        # of a name (3 or more letters): only as written in the name, so "Black" goes but "black" in "Display
        # black" stays, and a label like "Service desk" does not take the plain words out of every row.
        whole = {p.strip() for p in phrases or set() if p and p.strip()}
        parts: set[str] = set()
        for person in people or set():
            person = person.strip()
            if not person:
                continue
            whole.add(person)
            parts |= {part for part in re.split(r"[\s,.;]+", person) if len(part) >= 3}
        self._people = [
            re.compile(r"(?<!\w)(?:" + "|".join(re.escape(n) for n in sorted(group, key=len, reverse=True)) + r")(?!\w)", flags)
            for group, flags in ((whole, re.IGNORECASE), (parts - whole, 0))
            if group
        ]

    def __call__(self, value: object) -> str | None:
        if isinstance(value, bool) or value is None:
            return None
        if not isinstance(value, (str, int, float)):
            return None
        out = scrub_text(str(value))
        if self._pattern is not None:
            out = _tidy(self._pattern.sub("", out))
        for pattern in self._people:
            out = _tidy(pattern.sub("", out))
        return out.strip() or None


def _qty(value: object) -> int | float | None:
    """A parts row's quantity as a number, or None when it is not one."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None
        if not math.isfinite(number):
            return None
        return int(number) if number.is_integer() else number
    return None


def _part_number(value: object) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    return text or None


def _parts(fields: dict, clean: _Cleaner) -> list[schemas.FaultPatternSummaryPartOut]:
    """Every parts row of the report that holds something; rows that are not objects are skipped."""
    table = fields.get("components_replaced")
    rows = []
    for entry in table if isinstance(table, list) else []:
        if not isinstance(entry, dict):
            continue
        part = schemas.FaultPatternSummaryPartOut(
            part_name=clean(entry.get("part_name")),
            part_number=_part_number(entry.get("part_number")),
            qty=_qty(entry.get("qty")),
        )
        if part.part_name is not None or part.part_number is not None or part.qty is not None:
            rows.append(part)
    return rows


def _institution_param(institution: str | None) -> object:
    """_UNSET when left out, None for the "none" group, else the institute's id."""
    if institution is None:
        return _UNSET
    if institution == NONE_GROUP:
        return None
    try:
        return uuid.UUID(institution)
    except ValueError:
        raise InvalidError(BAD_INSTITUTION) from None


def build_summary(
    db: Session, model_id: uuid.UUID, pattern_key: str, institution: str | None, today: date
) -> schemas.FaultPatternSummaryOut:
    """The summary of the model's active pattern `pattern_key` for one institute group. Errors are checked
    in the contract's order."""
    if not pattern_key.strip():
        raise InvalidError(NO_PATTERN_KEY)
    model = db.get(models.InstrumentModel, model_id)
    if model is None:
        raise NotFoundError("Model not found")
    wanted = _institution_param(institution)
    pattern = active_pattern(db, model_id, pattern_key, today)
    if pattern is None:
        raise NotFoundError(NO_ACTIVE_PATTERN)

    # Each affected unit's institute group: (id or None, name or None).
    group_of: dict[uuid.UUID | None, tuple[uuid.UUID | None, str | None]] = {}
    for repair in pattern.repairs:
        instrument = repair.report.instrument
        assert instrument is not None  # the repairs query joins the instrument
        if instrument.id not in group_of:
            place = institution_of(instrument)
            group_of[instrument.id] = (place.id, place.name) if place is not None else (None, None)
    groups = {gid: name for gid, name in group_of.values()}
    if wanted is _UNSET:
        if len(groups) > 1:
            raise InvalidError(PICK_INSTITUTION)
        chosen: uuid.UUID | None = next(iter(groups))
    else:
        assert wanted is None or isinstance(wanted, uuid.UUID)
        if wanted not in groups:
            raise ConflictError(NOT_AT_INSTITUTION)
        chosen = wanted

    listed = [r for r in pattern.repairs if group_of[r.report.instrument_id][0] == chosen]
    elsewhere = {r.report.instrument_id for r in pattern.repairs} - {r.report.instrument_id for r in listed}
    hidden = {name for gid, name in groups.items() if gid != chosen and name}
    hidden |= {r.report.instrument.serial_number for r in pattern.repairs if r.report.instrument_id in elsewhere and r.report.instrument}
    # The listed reports' own people (AC-18): written without a role label they slip past scrub_text.
    people: set[str] = set()
    senders: set[str] = set()
    listed_ids = [r.report.id for r in listed]
    for repair in listed:
        manager = repair.report.instrument.lab_manager if repair.report.instrument else None
        people |= {v for v in (repair.report.technician_name, manager) if v}
    if listed_ids:
        for label, address in db.execute(
            select(models.ReportSource.sender_label, models.ReportSource.sender_address).where(
                models.ReportSource.report_id.in_(listed_ids)
            )
        ):
            senders |= {v for v in (label, address) if v}
    clean = _Cleaner(hidden, people, senders)

    rows = []
    for repair in listed:
        fields = repair.report.extracted_fields or {}
        instrument = repair.report.instrument
        assert instrument is not None
        rows.append(
            schemas.FaultPatternSummaryRowOut(
                serial_number=instrument.serial_number,
                report_date=repair.day,
                fault_categories=[c for c in (clean(v) for v in repair.categories) if c is not None],
                parts=_parts(fields, clean),
                fault_description=clean(fields.get("fault_description")),
                root_cause=clean(fields.get("root_cause")),
            )
        )
    rows.sort(key=lambda row: (row.report_date, row.serial_number))  # stable: same day and unit keep their order

    what = "fault category" if pattern.kind == CATEGORY else "part"
    return schemas.FaultPatternSummaryOut(
        title=TITLE,
        model_name=model.name,
        manufacturer=model.manufacturer,
        pattern_kind=pattern.kind,
        pattern_label=clean(pattern.label) or "",
        rule=f"The same {what} on {MIN_UNITS} or more units of this model within {WINDOW_DAYS} days.",
        institution=groups[chosen],
        first_date=rows[0].report_date,
        newest_date=rows[-1].report_date,
        units_listed=len({r.report.instrument_id for r in listed}),
        repairs_listed=len(rows),
        units_elsewhere=len(elsewhere),
        made_on=today,
        rows=rows,
        left_out_note=LEFT_OUT_NOTE,
    )


def _number(value: int | float) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


def part_text(part: schemas.FaultPatternSummaryPartOut) -> str:
    """`<name> (<number>) x<qty>`, leaving out what the row does not hold."""
    text = part.part_name or ""
    if part.part_number:
        text = f"{text} ({part.part_number})" if text else f"({part.part_number})"
    if part.qty is not None:
        text = f"{text} x{_number(part.qty)}" if text else f"x{_number(part.qty)}"
    return text


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def elsewhere_line(count: int) -> str:
    """The PDF's line for the affected units at other institutes (AC-23): a count, nothing else."""
    return f"{_count(count, 'more unit')} elsewhere"


def summary_csv_rows(summary: schemas.FaultPatternSummaryOut) -> list[list[str]]:
    """The header and one row per summary row, same order (R-8). The caller passes each cell through the
    reports export's formula guard. The "more units elsewhere" line and the left-out note are not rows."""
    out = [list(CSV_HEADER)]
    for row in summary.rows:
        out.append(
            [
                summary.model_name,
                summary.manufacturer or "",
                summary.pattern_label,
                summary.institution or NO_INSTITUTE,
                row.serial_number,
                row.report_date.isoformat(),
                "; ".join(row.fault_categories),
                "; ".join(part_text(p) for p in row.parts),
                row.fault_description or "",
                row.root_cause or "",
            ]
        )
    return out


def render_summary_pdf(summary: schemas.FaultPatternSummaryOut) -> bytes:
    """One pattern per file, built like the report PDF (services/pdf_report.py: page size, margins, styles,
    `_safe` escaping and fonts). A long table continues on the next page with its header repeated."""
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=LETTER,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
        title=TITLE,  # no model, institute or id in the file's metadata
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("SLTitle", parent=styles["Title"], fontSize=18, alignment=0, spaceAfter=2)
    subtitle_style = ParagraphStyle("SLSubtitle", parent=styles["Normal"], fontSize=12, textColor=colors.HexColor("#555555"))
    label_style = ParagraphStyle("SLFieldLabel", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#666666"))
    value_style = ParagraphStyle("SLFieldValue", parent=styles["Normal"], fontSize=11, leading=14)
    note_style = ParagraphStyle("SLNote", parent=styles["Normal"], fontSize=8, textColor=colors.HexColor("#999999"), spaceAfter=10)
    table_cell_style = ParagraphStyle("SLTableCell", parent=styles["Normal"], fontSize=8, leading=10)
    table_head_style = ParagraphStyle("SLTableHead", parent=table_cell_style, textColor=colors.white)

    def text(value: str | None) -> str:
        return _safe(value) if value else _EM_DASH

    story: list = [
        Paragraph(_safe(summary.title), title_style),
        Paragraph(f"Made on {summary.made_on.isoformat()}", subtitle_style),
        Spacer(1, 10),
        HRFlowable(width="100%", thickness=0.75, color=colors.HexColor("#dddddd")),
        Spacer(1, 10),
    ]
    first, newest = summary.first_date.isoformat(), summary.newest_date.isoformat()
    meta_rows = [
        ("Model", text(summary.model_name)),
        ("Maker", text(summary.manufacturer)),
        ("Fault category" if summary.pattern_kind == CATEGORY else "Part", text(summary.pattern_label)),
        ("Rule", text(summary.rule)),
        ("Institute", text(summary.institution or NO_INSTITUTE)),
        ("Dates", f"{first} to {newest}" if first != newest else first),
        ("Listed", f"{_count(summary.repairs_listed, 'repair')} on {_count(summary.units_listed, 'unit')}"),
    ]
    meta_table = Table(
        [[Paragraph(f"<b>{k}</b>", label_style), Paragraph(v, value_style)] for k, v in meta_rows],
        colWidths=[1.4 * inch, 5.6 * inch],
    )
    meta_table.setStyle(
        TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 2), ("TOPPADDING", (0, 0), (-1, -1), 2)])
    )
    story += [meta_table, Spacer(1, 12)]

    heads = ["Serial number", "Report date", "Fault category", "Parts", "Fault description", "Root cause"]
    table_data = [[Paragraph(f"<b>{h}</b>", table_head_style) for h in heads]]
    for row in summary.rows:
        cells = [
            row.serial_number,
            row.report_date.isoformat(),
            ", ".join(row.fault_categories),
            "\n".join(part_text(p) for p in row.parts),
            row.fault_description,
            row.root_cause,
        ]
        table_data.append([Paragraph(text(c), table_cell_style) for c in cells])
    rows_table = Table(
        table_data,
        colWidths=[w * inch for w in (0.95, 0.8, 0.95, 1.4, 1.45, 1.45)],
        repeatRows=1,
    )
    rows_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#4a5568")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#dddddd")),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story += [rows_table, Spacer(1, 10)]
    if summary.units_elsewhere > 0:
        story.append(Paragraph(elsewhere_line(summary.units_elsewhere), value_style))
        story.append(Spacer(1, 10))
    story.append(Paragraph(_safe(summary.left_out_note), note_style))
    doc.build(story)
    return buffer.getvalue()
