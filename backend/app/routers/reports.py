from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
import uuid
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models, schemas
from app.db import get_db
from app.services import downtime, report_filters, report_search
from app.services.duplicates import find_saved_duplicates
from app.services.pdf_report import render_report_pdf
from app.services.report_deletion import count_in_flight_jobs, remove_report_files
from app.services.report_views import lab_manager, list_item

router = APIRouter(tags=["reports"])

_CSV_FORMULA_PREFIX = re.compile(r"[\s\x00-\x1f\x7f\ufeff]*[=+@-]|[\t\r\n]")


def _csv_cell(value: object) -> object:
    """Protect text at the cell boundary, independent of its source column."""
    if isinstance(value, str) and _CSV_FORMULA_PREFIX.match(unicodedata.normalize("NFKC", value)):
        return "'" + value
    return value


def _search_text_param(q: str | None) -> str | None:
    """The free-text query, trimmed; None when blank. Too short or too long is
    a 422 with a message the screen can show."""
    try:
        return report_filters.normalized_search_text(q)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


def _check_field_condition(number_field: str | None, number_op: str | None, number_value: float | None) -> None:
    """A field condition is all three parts or none; anything else is a 422 with a message the screen can show."""
    problem = report_filters.field_condition_error(number_field, number_op, number_value)
    if problem:
        raise HTTPException(422, problem)


def _filtered_reports_query(
    db: Session,
    *,
    instrument_id: uuid.UUID | None,
    model_id: uuid.UUID | None = None,
    place_id: uuid.UUID | None,
    report_type: models.ReportType | None,
    date_from: date | None,
    date_to: date | None,
    status: models.ReportStatus | None,
    technician: str | None,
    q: str | None = None,
    number_field: str | None = None,
    number_op: str | None = None,
    number_value: float | None = None,
):
    """The filter chain search_reports and export_reports both apply —
    pulled out so export_reports' own docstring promise ("exporting always
    matches what's on screen") is enforced by construction instead of by
    remembering to edit both call sites identically. `technician` is a
    case-insensitive partial match (ILIKE) on the instrument's lab manager,
    not equality like the other filters — see search_reports' docstring."""
    return report_filters.apply_report_filters(
        db.query(models.Report),
        instrument_id=instrument_id,
        model_id=model_id,
        place_id=place_id,
        report_type=report_type,
        date_from=date_from,
        date_to=date_to,
        status=status,
        technician=technician,
        q=q,
        number_field=number_field,
        number_op=number_op,
        number_value=number_value,
    )


@router.post("/reports", response_model=schemas.ReportOut, status_code=201)
def create_report(payload: schemas.ReportCreate, db: Session = Depends(get_db)):
    """§9: start a bare draft — no instrument or template yet. Document-first
    intake (§4) resolves both after classification."""
    report = models.Report(**payload.model_dump())
    db.add(report)
    db.commit()
    db.refresh(report)
    return _report_out(db, report)


MAX_PAGE_SIZE = 500


def photo_counts(db: Session, report_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """How many photos each of these reports has (docs/features/report-photos, AC-10): one grouped count for the
    whole page, never one query per row. A report with none is left out (read it as 0)."""
    if not report_ids:
        return {}
    rows = db.execute(
        select(models.ReportPhoto.report_id, func.count())
        .where(models.ReportPhoto.report_id.in_(report_ids))
        .group_by(models.ReportPhoto.report_id)
    ).all()
    return {report_id: count for report_id, count in rows}


def _list_items(db: Session, reports: list[models.Report]) -> list[schemas.ReportListItemOut]:
    """The list rows for a page of reports, with their photo counts."""
    counts = photo_counts(db, [r.id for r in reports])
    items = []
    for r in reports:
        item = list_item(r)
        item.photo_count = counts.get(r.id, 0)
        items.append(item)
    return items


def _report_out(db: Session, report: models.Report) -> schemas.ReportOut:
    """ReportOut for one report, with its photo count (AC-10) and its instrument's lab manager."""
    out = schemas.ReportOut.model_validate(report)
    out.technician_name = lab_manager(report)
    out.photo_count = photo_counts(db, [report.id]).get(report.id, 0)
    return out


def _page(query, limit: int | None, offset: int):
    """Apply limit/offset. The caller orders the query first, with a unique tiebreaker so pages never overlap."""
    if offset:
        query = query.offset(offset)
    return query.limit(limit) if limit else query


@router.get("/reports", response_model=list[schemas.ReportListItemOut])
def search_reports(
    *,
    instrument_id: uuid.UUID | None = None,
    model_id: uuid.UUID | None = None,
    place_id: uuid.UUID | None = None,
    report_type: models.ReportType | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    status: models.ReportStatus | None = None,
    technician: str | None = None,
    q: str | None = None,
    number_field: str | None = Query(None, description="With number_op and number_value: only reports whose number in this field passes (finalized only)"),
    number_op: str | None = Query(None, description="gt, gte, lt, lte or eq"),
    number_value: float | None = Query(None, description="The number to compare with"),
    limit: int | None = Query(None, ge=1, le=MAX_PAGE_SIZE, description="Page size. Leave out for every matching report"),
    offset: int = Query(0, ge=0, description="How many matching reports to skip (with limit)"),
    response: Response,
    db: Session = Depends(get_db),
):
    """§7/§9: filtered search — the browse/list view, not a single report's
    detail (that's GET /reports/{id}, still the raw ReportOut shape the
    review flow round-trips against). Returns the denormalized
    ReportListItemOut shape so a list screen can render instrument/report
    type without a lookup per row, the same relationships export_reports
    already reads.

    `technician` is a case-insensitive partial match (ILIKE), not equality
    like the other filters — unlike instrument/report type/status, which
    come from a fixed dropdown, the lab manager is free text typed on the
    instrument (`instruments.lab_manager`), so "smith" should find "Jane
    Smith" without the caller needing the exact stored casing/spelling. A
    report with no instrument never matches.

    `q` is free-text search (services/report_search.py): word-based, all words
    required, "quoted phrases" and -excluded words understood. It covers
    finalized reports only, so with a status filter other than finalized the
    answer is empty. Results are ranked best match first, and each row carries
    a short excerpt around the match.

    `limit` and `offset` page the answer; the header `X-Total-Count` always carries how many
    reports match in all, so a screen can show "40 of 1,203". Without `limit` every match is
    returned, as before."""
    q = _search_text_param(q)
    _check_field_condition(number_field, number_op, number_value)
    query = _filtered_reports_query(
        db,
        instrument_id=instrument_id,
        model_id=model_id,
        place_id=place_id,
        report_type=report_type,
        date_from=date_from,
        date_to=date_to,
        status=status,
        technician=technician,
        q=q,
        number_field=number_field,
        number_op=number_op,
        number_value=number_value,
    )
    response.headers["X-Total-Count"] = str(query.order_by(None).count())
    if q:
        _match, rank = report_search.match_expressions(q)
        ranked = query.order_by(rank.desc(), models.Report.created_at.desc(), models.Report.id)
        reports = _page(ranked, limit, offset).all()
        items = _list_items(db, reports)
        for r, item in zip(reports, items):
            found = report_search.build_excerpt(report_search.report_segments(r), q)
            if found:
                item.snippet = [schemas.SnippetPiece(**piece) for piece in found[0]]
                item.matched_field = found[1]
        return items
    reports = _page(query.order_by(models.Report.created_at.desc(), models.Report.id), limit, offset).all()
    return _list_items(db, reports)


@router.post("/reports/parse-search", response_model=schemas.ReportSearchParseOut)
def parse_report_search(payload: schemas.ReportSearchParseIn, db: Session = Depends(get_db)):
    """A request in plain words ("repairs of the FACSAria III last month") turned into the Reports
    filters. Nothing is searched here: the screen applies the filters, shows what was understood,
    and the person can change any of it."""
    from app.services.report_query_model import parse as parse_search  # noqa: PLC0415
    from app.services.report_query_parse import Known  # noqa: PLC0415

    known = Known(
        models=[(str(m.id), m.name) for m in db.query(models.InstrumentModel).all()],
        places=[(str(p.id), p.name) for p in db.query(models.Place).all()],
        instruments=[(str(i.id), i.model, i.serial_number) for i in db.query(models.Instrument).all()],
        fields=report_filters.numeric_field_names(db),
    )
    parsed = parse_search(payload.text, known, date.today(), db)
    target = "instruments" if "repairs_op" in parsed.filters else "reports"
    return {"filters": parsed.filters, "understood": parsed.understood, "source": parsed.source, "notes": parsed.notes, "target": target}


@router.get("/reports/export")
def export_reports(
    instrument_id: uuid.UUID | None = None,
    model_id: uuid.UUID | None = None,
    place_id: uuid.UUID | None = None,
    report_type: models.ReportType | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    status: models.ReportStatus | None = None,
    technician: str | None = None,
    q: str | None = None,
    number_field: str | None = Query(None, description="As on GET /reports"),
    number_op: str | None = Query(None, description="As on GET /reports"),
    number_value: float | None = Query(None, description="As on GET /reports"),
    db: Session = Depends(get_db),
):
    """§7/§9: bulk CSV export of a filtered view — the same filter set as
    search_reports above, so exporting always matches what's on screen in the
    reports list/search (technician included, same ILIKE partial match — see
    that function's docstring). extracted_fields is flattened to a JSON
    string column rather than one column per possible field — the whole
    point of JSONB (§5) is that the field set varies by template, so a fixed
    CSV schema would defeat it."""
    _check_field_condition(number_field, number_op, number_value)
    query = _filtered_reports_query(
        db,
        instrument_id=instrument_id,
        model_id=model_id,
        place_id=place_id,
        report_type=report_type,
        date_from=date_from,
        date_to=date_to,
        status=status,
        technician=technician,
        q=_search_text_param(q),
        number_field=number_field,
        number_op=number_op,
        number_value=number_value,
    )
    reports = query.order_by(*models.report_chronological_order()).all()

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "id",
            "status",
            "instrument_model",
            "instrument_serial",
            "report_type",
            "technician_name",
            "report_date",
            "finalized_at",
            "fault_noticed_date",
            "fault_noticed_half",
            "service_end_half",
            "downtime_working_days",
            "extracted_fields_json",
        ]
    )
    for report in reports:
        row = (
            report.id,
            report.status.value,
            report.instrument.model if report.instrument else "",
            report.instrument.serial_number if report.instrument else "",
            report.applied_template.report_type.value if report.applied_template else "",
            lab_manager(report) or "",
            report.report_date.isoformat() if report.report_date else "",
            report.finalized_at.isoformat() if report.finalized_at else "",
            report.fault_noticed_date.isoformat() if report.fault_noticed_date else "",
            report.fault_noticed_half or "",
            report.service_end_half or "",
            "" if report.downtime_working_days is None else f"{report.downtime_working_days:g}",
            # Template fields share one JSON object cell, so their values are
            # encoded inside the object and cannot start a spreadsheet formula.
            json.dumps(report.extracted_fields or {}, default=str),
        )
        writer.writerow(map(_csv_cell, row))
    buffer.seek(0)
    return StreamingResponse(
        buffer,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=reports_export.csv"},
    )


@router.get("/reports/{report_id}", response_model=schemas.ReportOut)
def get_report(report_id: uuid.UUID, db: Session = Depends(get_db)):
    report = db.get(models.Report, report_id)
    if not report:
        raise HTTPException(404, "Report not found")
    return _report_out(db, report)


@router.get("/reports/{report_id}/item", response_model=schemas.ReportListItemOut)
def get_report_item(report_id: uuid.UUID, db: Session = Depends(get_db)):
    """One report as a list row (the shape GET /reports returns), for a screen that has a report's
    address and needs the row without loading the whole list to find it."""
    report = db.get(models.Report, report_id)
    if not report:
        raise HTTPException(404, "Report not found")
    return _list_items(db, [report])[0]


@router.get("/reports/{report_id}/duplicates", response_model=list[schemas.DuplicateReportOut])
def get_report_duplicates(report_id: uuid.UUID, db: Session = Depends(get_db)):
    """Other saved reports that probably record the same visit as this one:
    the same scan (identical bytes), or the same work-order number on the same
    instrument — two reports for one instrument with one work order don't
    make sense. Checked every time, so the indicator on a report's screen
    stays right after reports are added, edited or deleted. Empty list when
    there are none."""
    report = db.get(models.Report, report_id)
    if not report:
        raise HTTPException(404, "Report not found")
    found = find_saved_duplicates(db, report)
    items = _list_items(db, [other for other, _reason, _work_order in found])
    return [
        schemas.DuplicateReportOut(
            **item.model_dump(),
            reason=reason,
            work_order_number=work_order,
        )
        for item, (_other, reason, work_order) in zip(items, found)
    ]


@router.get("/reports/{report_id}/pdf")
def get_report_pdf(report_id: uuid.UUID, db: Session = Depends(get_db)):
    """§7/§11: a formatted single-report PDF for sharing outside the system —
    the "PDF report generation" line in the Phase 2 roadmap, shipped early
    the same way the structured template/instrument editors were (§7's own
    "shipped ahead of plan" note). Mirrors the review screen's field_schema
    walk (see services/pdf_report.py's docstring) rather than a separate
    layout, so the PDF never shows something the technician didn't actually
    see and finalize on screen.

    Requires a resolved template — same 409 precondition extract_attachment
    already enforces, since there's no field_schema to render otherwise."""
    report = db.get(models.Report, report_id)
    if not report:
        raise HTTPException(404, "Report not found")
    if not report.template_id:
        raise HTTPException(
            409, "Report has no resolved instrument/template yet — classify the attachment and confirm a template first (§4)."
        )

    pdf_bytes = render_report_pdf(report)
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=report_{report_id}.pdf"},
    )


@router.patch("/reports/{report_id}/template", response_model=schemas.ReportOut)
def confirm_template(report_id: uuid.UUID, payload: schemas.TemplateConfirmation, db: Session = Depends(get_db)):
    """§9: confirm or override the classified instrument/template. An
    override (or the manual fallback pick, when classify was uncertain)
    invalidates any extraction already run — §4/§6: values extracted under
    the wrong template aren't corrections to make, they're noise to discard."""
    report = db.get(models.Report, report_id)
    if not report:
        raise HTTPException(404, "Report not found")
    if report.status == models.ReportStatus.finalized:
        # Without this, a stray or mistaken re-confirm on an already-
        # finalized report silently forced status back to "classified"
        # while leaving finalized_at set — GET /reports/{id} and the PDF
        # export would then show a non-finalized status next to a
        # "Finalized: ..." timestamp, an inconsistent state nothing else in
        # the pipeline produces. Overriding a finalized report's
        # instrument/template is exactly the "another technician's already-
        # finalized report" case §10 flags as needing an audit trail this
        # MVP doesn't have yet, so it's rejected outright instead.
        raise HTTPException(409, "Cannot change instrument/template on a finalized report.")
    instrument = db.get(models.Instrument, payload.instrument_id)
    template = db.get(models.ReportTemplate, payload.template_id)
    if not instrument or not template:
        raise HTTPException(422, "instrument_id or template_id does not exist")

    template_changed = report.template_id != payload.template_id
    report.instrument_id = payload.instrument_id
    report.template_id = payload.template_id
    report.status = models.ReportStatus.classified
    if template_changed:
        # Discard any prior extraction — it ran (or would run) against the
        # wrong schema.
        report.extracted_fields = {}
        if template.report_type != models.ReportType.repair:
            # The fault date and halves belong to repair reports only.
            report.fault_noticed_date = None
            report.fault_noticed_half = None
            report.service_end_half = None
    try:
        db.commit()
    except IntegrityError:
        # The other side of delete_report_template's race (routers/
        # report_templates.py): the template existed at db.get() above but
        # was deleted before this commit, so the FK rejects the write.
        db.rollback()
        raise HTTPException(409, "That template was just deleted — pick another and try again.") from None
    db.refresh(report)
    return _report_out(db, report)


_DOWNTIME_KEYS = ("fault_noticed_date", "fault_noticed_half", "service_end_half")


def _downtime_changes(report: models.Report, data: dict) -> dict:
    """The fault date and halves to store for this update, and the keys to leave out of it.

    They apply to repair reports only; on any other type they are dropped (ignored). A null fault date
    clears all three; a date without halves stores the defaults; a fault date after the service date, or
    a start and end on one day that run backwards, is a 422 and nothing is saved. The service date
    counts as it will be after this update, so moving it before the fault date is refused too."""
    given = [key for key in _DOWNTIME_KEYS if key in data]
    template = report.applied_template
    if template is None or template.report_type != models.ReportType.repair:
        for key in given:
            data.pop(key)
        return {}
    touches_service_date = "report_date" in data
    if not given and not touches_service_date:
        return {}
    start = data.pop("fault_noticed_date") if "fault_noticed_date" in data else report.fault_noticed_date
    start_half = data.pop("fault_noticed_half") if "fault_noticed_half" in data else report.fault_noticed_half
    end_half = data.pop("service_end_half") if "service_end_half" in data else report.service_end_half
    if start is None:
        start_half = end_half = None
    else:
        start_half = start_half or downtime.DEFAULT_START_HALF
        end_half = end_half or downtime.DEFAULT_END_HALF
    end = data["report_date"] if touches_service_date else report.report_date
    problem = downtime.order_problem(start, start_half, end, end_half)
    if problem:
        raise HTTPException(422, problem)
    return {"fault_noticed_date": start, "fault_noticed_half": start_half, "service_end_half": end_half}


@router.patch("/reports/{report_id}/fields", response_model=schemas.ReportOut)
def update_report_fields(report_id: uuid.UUID, payload: schemas.ReportFieldsUpdate, db: Session = Depends(get_db)):
    """§9/§6: apply corrections directly to the report's fields — overwrites
    in place, no audit log in MVP (§10). Refused on a finalized report: the
    user decided on 2026-12-14 (issue #504) that a finalized report is locked
    on the server, and Edit reopens it first (POST /reports/{id}/reopen). The
    check comes right after the 404, before anything is validated or changed."""
    report = db.get(models.Report, report_id)
    if not report:
        raise HTTPException(404, "Report not found")
    if report.status == models.ReportStatus.finalized:
        raise HTTPException(409, "This report is finalized. Press Edit to reopen it before changing it.")

    data = payload.model_dump(exclude_unset=True)
    # Checked before anything changes, so a refused request leaves the report as it was.
    data.update(_downtime_changes(report, data))
    if "extracted_fields" in data:
        incoming = data.pop("extracted_fields")
        if incoming is None:
            # extracted_fields is a merge overlay (below) onto a NOT NULL
            # column (§5's Report.extracted_fields) — an explicit null has no
            # sensible merge semantics (it isn't "clear all fields", it's
            # "no value"). This used to fall through the old `is not None`
            # guard and reach the generic setattr loop below, writing NULL
            # straight onto the row: db.commit() would persist it before
            # FastAPI ever validated the response, so the 500 this endpoint
            # raised left the report permanently unreadable (every later GET
            # 500s the same way, since ReportOut requires a dict here).
            # Reject it up front instead.
            raise HTTPException(
                422, "extracted_fields cannot be null — omit the field to leave it unchanged, or send {} to no-op."
            )
        report.extracted_fields = {**(report.extracted_fields or {}), **incoming}
    for key, value in data.items():
        setattr(report, key, value)

    if report.status in (models.ReportStatus.extracted, models.ReportStatus.in_review):
        report.status = models.ReportStatus.in_review

    db.commit()
    db.refresh(report)
    return _report_out(db, report)


@router.post("/reports/{report_id}/finalize", response_model=schemas.ReportOut)
def finalize_report(report_id: uuid.UUID, db: Session = Depends(get_db)):
    """§9: mark a report finalized. §5: a report is meant to reach this from
    extracted/in_review — finalizing a bare draft would just freeze an empty
    record, so that's rejected rather than silently allowed. Finalizing a
    report that already is finalized returns it unchanged."""
    report = db.get(models.Report, report_id)
    if not report:
        raise HTTPException(404, "Report not found")
    if report.status == models.ReportStatus.finalized:
        # Finalizing twice (a retry after the reply was lost, a double click) is not an error and
        # changes nothing: the report keeps the time it was first finalized.
        return _report_out(db, report)
    if report.status not in (models.ReportStatus.extracted, models.ReportStatus.in_review):
        raise HTTPException(409, f"Cannot finalize a report in status '{report.status.value}'")
    report.status = models.ReportStatus.finalized
    report.finalized_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(report)
    return _report_out(db, report)


@router.post("/reports/{report_id}/reopen", response_model=schemas.ReportOut)
def reopen_report(report_id: uuid.UUID, db: Session = Depends(get_db)):
    """Move a finalized report back to in_review so it can be changed again.

    The user decided on 2026-12-14 (issue #504) that a finalized report is
    locked on the server: PATCH /reports/{id}/fields, the template, classify
    and extract refuse it (the report-photos endpoints will too, per
    docs/features/report-photos/API.md). The Edit button reopens it
    first. Reopening clears finalized_at, so the report drops out of the
    finalized service history until it is finalized again, and finalizing it
    again records a new time. Reopening a report that is already in_review
    (a retry after the reply was lost, a double click) returns it unchanged;
    any other status is a 409, since only a finalized report is locked."""
    report = db.get(models.Report, report_id)
    if not report:
        raise HTTPException(404, "Report not found")
    if report.status == models.ReportStatus.in_review:
        return _report_out(db, report)
    if report.status != models.ReportStatus.finalized:
        raise HTTPException(409, "Only a finalized report can be reopened.")
    report.status = models.ReportStatus.in_review
    report.finalized_at = None
    db.commit()
    db.refresh(report)
    return _report_out(db, report)


@router.delete("/reports/{report_id}", status_code=204)
def delete_report(report_id: uuid.UUID, force: bool = False, db: Session = Depends(get_db)):
    """Permanently delete a report, its attachments, their extraction jobs and
    the stored scan files. There is no undo and no audit trail (§10).

    - A finalized report is the service history, so it is only deleted with
      `?force=true`; without it the answer is 409.
    - A report whose scan is still queued or being read (pending, classifying
      or extracting job) is also 409: the worker would be writing to rows that
      are about to disappear. Try again once the job finishes.
    """
    report = db.get(models.Report, report_id)
    if not report:
        raise HTTPException(404, "Report not found")
    if report.status == models.ReportStatus.finalized and not force:
        raise HTTPException(
            409, "This report is finalized. Deleting it removes it from the service history; confirm to delete it anyway."
        )
    if count_in_flight_jobs(db, [a.id for a in report.attachments]):
        raise HTTPException(409, "This report's scan is still being read. Try again in a moment.")
    file_paths = [a.file_path for a in report.attachments]
    db.delete(report)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "The report changed while it was being deleted — try again.") from None
    remove_report_files(report_id, file_paths)
