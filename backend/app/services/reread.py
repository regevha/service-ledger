"""Re-read a report's stored scan without touching the report (issue #643).

A re-read is two ordinary jobs on the report's attachment: a translate job with `reread: true` and an
extract job with `preview: true`. The preview reading stays on its job (`extraction_jobs.params`);
`apply_preview` is the only thing that writes it into the report, and only the fields the person chose.
The contract is `docs/features/reread-compare/API.md`.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.services import downtime
from app.services.domain_errors import ConflictError, InvalidError, NotFoundError
from app.services.job_limits import find_unfinished_job

REPORT_DATE_KEY = "report_date"
NOT_IN_REVIEW = "A re-read works only on a report in review."
ALREADY_READING = "This document is already being read. Wait for it to finish."
FINALIZED_LOCKED = "This report is finalized. Press Edit to reopen it before changing it."
_IN_REVIEW = (models.ReportStatus.extracted, models.ReportStatus.in_review)


def require_in_review(report: models.Report) -> None:
    """A re-read, or applying one, is allowed only on a report waiting for review."""
    if report.status not in _IN_REVIEW:
        raise ConflictError(NOT_IN_REVIEW)


def require_no_read_in_flight(db: Session, attachment_id: uuid.UUID, kinds: tuple[models.ExtractionJobKind, ...]) -> None:
    """Refuse a re-read step while a job of one of `kinds` is unfinished on the attachment."""
    for kind in kinds:
        if find_unfinished_job(db, attachment_id, kind) is not None:
            raise ConflictError(ALREADY_READING)


def is_preview_job(job: models.ExtractionJob) -> bool:
    return job.kind == models.ExtractionJobKind.extract and bool((job.params or {}).get("preview"))


def not_a_preview_filter():
    """SQL condition: the extract job is not a preview (the reading that became `original_fields`)."""
    return func.coalesce(models.ExtractionJob.params["preview"].astext, "false") != "true"


def _merged_boxes(report: models.Report, job: models.ExtractionJob, chosen: list[str], preview: dict) -> dict | None:
    boxes = preview.get("field_boxes") or {}
    picked = {name: boxes[name] for name in chosen if name in boxes}
    if not picked:
        return report.field_boxes
    current = report.field_boxes
    if current and current.get("attachment_id") != str(job.attachment_id):
        return current  # boxes of another document stay as they are
    merged = {**((current or {}).get("boxes") or {}), **picked}
    return {"attachment_id": str(job.attachment_id), "boxes": merged}


def apply_preview(db: Session, job_id: uuid.UUID, fields: list[str]) -> models.Report:
    """Write the chosen fields of a finished preview reading into its report. Errors in the order of
    the contract; the report is locked while it changes, the job while it is marked applied."""
    job = db.get(models.ExtractionJob, job_id, with_for_update=True)
    if job is None:
        raise NotFoundError("Job not found")
    params = job.params or {}
    result = params.get("preview_result")
    if not is_preview_job(job) or job.status != models.ExtractionJobStatus.succeeded or not isinstance(result, dict):
        raise ConflictError("This is not a finished re-read.")
    if params.get("applied_at"):
        raise ConflictError("This re-read was already applied.")
    report = db.get(models.Report, job.attachment.report_id, with_for_update=True)
    if report is None:
        raise NotFoundError("Job not found")
    if report.status == models.ReportStatus.finalized:
        raise ConflictError(FINALIZED_LOCKED)
    require_in_review(report)
    if str(report.template_id) != str(params.get("template_id")):
        raise ConflictError("The report's template changed since this re-read. Start the re-read again.")

    if not fields:
        raise InvalidError("Choose at least one field to take from the re-read.")
    if len(set(fields)) != len(fields):
        raise InvalidError("A field is listed twice: " + next(f for f in fields if fields.count(f) > 1))
    read = result.get("fields") or {}
    for name in fields:
        if name == REPORT_DATE_KEY:
            if not result.get("report_date"):
                raise InvalidError("The re-read found no service date (report_date).")
        elif name not in read:
            raise InvalidError(f"The re-read has no field named {name}.")

    if REPORT_DATE_KEY in fields:
        template = report.applied_template
        if template is not None and template.report_type == models.ReportType.repair:
            problem = downtime.order_problem(
                report.fault_noticed_date,
                report.fault_noticed_half or downtime.DEFAULT_START_HALF,
                date.fromisoformat(result["report_date"]),
                report.service_end_half or downtime.DEFAULT_END_HALF,
            )
            if problem:
                raise InvalidError(problem)

    chosen = [name for name in fields if name != REPORT_DATE_KEY]
    report.extracted_fields = {**(report.extracted_fields or {}), **{name: read[name] for name in chosen}}
    if REPORT_DATE_KEY in fields:
        report.report_date = date.fromisoformat(result["report_date"])
    report.field_boxes = _merged_boxes(report, job, chosen, result)
    job.params = {**params, "applied_at": datetime.now(timezone.utc).isoformat()}
    db.commit()
    db.refresh(report)
    return report
