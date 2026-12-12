"""Admin operations for the internal email intake demo and the draft resume state."""
from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app import email_poller, models, schemas
from app.config import get_settings
from app.db import get_db
from app.job_trigger import notify_job_queued
from app.schemas.reports import ReportSourceOut
from app.services import email_intake as intake
from app.services.duplicates import find_read_copy
from app.services.intake_health import get_polling_settings, save_polling_settings
from app.services.pdf_sandbox import render_page
from app.services.text_reader import extract_text
from app.services.translation import translation_gate

router = APIRouter(tags=["email intake"])
logger = logging.getLogger(__name__)

_DOMAIN = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+")
_LOCAL = re.compile(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+")
_FILE_REASON = {
    "no_text": "This file has no readable text layer.",
    "unsure": "A person needs to check whether this is a service report.",
}


def _enabled() -> bool:
    settings = get_settings()
    return settings.email_intake_enabled and (settings.email_mailbox == "folder" or settings.imap_intake_allowed)


def _require_enabled() -> None:
    if not _enabled():
        raise HTTPException(404, "Email intake is off.")


def _clean_sender_label(value: str) -> str:
    value = value.strip()
    if not 1 <= len(value) <= 60 or "@" in value or not value.isprintable():
        raise ValueError("Use a team or role label of 1 to 60 characters.")
    return value


SenderLabel = Annotated[str, AfterValidator(_clean_sender_label)]


class AllowedSenderChange(BaseModel):
    label: SenderLabel | None = None
    send_receipts: StrictBool | None = None


class AllowedSenderCreate(BaseModel):
    kind: Literal["address"] = "address"
    value: str
    label: SenderLabel
    send_receipts: StrictBool = True


class AllowedSenderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: Literal["address"]
    value: str
    label: str
    send_receipts: bool
    receipts_opted_out: bool = False
    created_at: datetime


class EmailCheckOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    checked_at: datetime
    succeeded_at: datetime | None
    error_code: str | None


class EmailIntakeStatusOut(BaseModel):
    enabled: bool
    mailbox_setup: Literal["off", "required", "configured"]
    mailbox: Literal["folder", "imap", "gmail"]
    sender: Literal["folder", "smtp", "gmail"]
    intake_address: str | None
    max_pdfs_per_message: int
    max_pdf_megabytes: int
    poll_interval_seconds: float
    automatic_enabled: bool
    automatic_status: Literal["off", "never_run", "healthy", "failing", "stale"]
    automatic_check: EmailCheckOut | None
    manual_check: EmailCheckOut | None
    receipt_check: EmailCheckOut | None
    receipt_links_enabled: bool


class AutomaticPollingChange(BaseModel):
    enabled: StrictBool
    interval_minutes: int = Field(strict=True, ge=1, le=60)


class EmailLogRow(BaseModel):
    id: uuid.UUID
    received_at: datetime
    outcome: models.IntakeMessageOutcome
    reason: str | None
    file_count: int
    files_loaded: int
    files_held: int
    files_refused: int
    files_skipped: int
    sender_address: str | None
    sender_label: str | None
    reply_status: models.IntakeReplyStatus


class EmailLogPage(BaseModel):
    items: list[EmailLogRow]
    total: int


class HeldFileOut(BaseModel):
    id: uuid.UUID
    received_at: datetime
    sender_address: str | None
    sender_label: str | None
    original_filename: str | None
    position: int
    reason: str
    page_count: int | None
    size_bytes: int


class ReleaseOut(BaseModel):
    report_id: uuid.UUID
    read_state: models.IntakeReadState


class HeldReleaseRequest(BaseModel):
    preview_key: uuid.UUID


class IntakeStateOut(BaseModel):
    report_id: uuid.UUID
    status: models.ReportStatus
    attachment_id: uuid.UUID | None
    translation_status: str | None
    translation_required: bool
    latest_jobs: dict[models.ExtractionJobKind, schemas.ExtractionJobOut | None]
    source: ReportSourceOut | None


@router.get("/email-intake/status", response_model=EmailIntakeStatusOut)
def email_status(db: Session = Depends(get_db)):
    settings = get_settings()
    enabled = _enabled()
    polling_enabled, interval = get_polling_settings(db, settings.email_poll_interval_seconds) if enabled else (
        False, settings.email_poll_interval_seconds,
    )
    checks = {row.activity: row for row in db.scalars(select(models.IntakeConnectionHealth))} if enabled else {}
    automatic = checks.get("automatic")
    stale_before = datetime.now(timezone.utc) - timedelta(seconds=max(120, interval * 3))
    automatic_status: Literal["off", "never_run", "healthy", "failing", "stale"]
    if not polling_enabled:
        automatic_status = "off"
    elif automatic is None:
        automatic_status = "never_run"
    elif automatic.error_code:
        automatic_status = "failing"
    elif automatic.checked_at < stale_before:
        automatic_status = "stale"
    else:
        automatic_status = "healthy"
    mailbox_setup: Literal["off", "required", "configured"] = "off"
    if settings.email_intake_enabled:
        mailbox_setup = "required" if email_poller.mailbox_setup_error(settings) else "configured"
    return EmailIntakeStatusOut(
        enabled=enabled,
        mailbox_setup=mailbox_setup,
        mailbox=settings.email_mailbox,
        sender=settings.email_sender,
        intake_address=(settings.email_intake_address or None) if enabled else None,
        max_pdfs_per_message=settings.email_max_pdfs_per_message,
        max_pdf_megabytes=settings.max_pdf_upload_bytes // (1024 * 1024),
        poll_interval_seconds=interval,
        automatic_enabled=polling_enabled,
        automatic_status=automatic_status,
        automatic_check=EmailCheckOut.model_validate(automatic) if automatic else None,
        manual_check=EmailCheckOut.model_validate(checks["manual"]) if "manual" in checks else None,
        receipt_check=EmailCheckOut.model_validate(checks["receipt"]) if "receipt" in checks else None,
        receipt_links_enabled=enabled and intake.receipt_report_base(settings) is not None,
    )


@router.put("/email-intake/automatic-polling", response_model=EmailIntakeStatusOut, dependencies=[Depends(_require_enabled)])
def change_automatic_polling(body: AutomaticPollingChange, db: Session = Depends(get_db)):
    save_polling_settings(db, body.enabled, body.interval_minutes)
    return email_status(db)


class EmailPollResult(BaseModel):
    handled: int


@router.post("/email-intake/poll", response_model=EmailPollResult, dependencies=[Depends(_require_enabled)])
def poll_email(request: Request):
    # Require a non-simple browser request since a poll can move mail and send replies.
    content_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(415, "Use application/json to check the mailbox.")
    try:
        return EmailPollResult(handled=email_poller.poll_once(report_busy=True))
    except email_poller.PollInProgress:
        raise HTTPException(409, "The mailbox is already being checked.") from None
    except email_poller.IncompletePoll:
        raise HTTPException(502, "Some mail could not be processed. Check the email log and try again.") from None
    except RuntimeError as exc:
        logger.warning("Manual email check failed (%s).", type(exc).__name__)
        raise HTTPException(503, "Could not check the mailbox. Check the setup and try again.") from None


@router.get("/email-intake/allowed-senders", response_model=list[AllowedSenderOut], dependencies=[Depends(_require_enabled)])
def list_allowed_senders(db: Session = Depends(get_db)):
    entry = models.IntakeAllowEntry
    opt_out = models.IntakeNotificationOptOut
    rows = db.execute(select(entry, opt_out.address.is_not(None)).outerjoin(opt_out, opt_out.address == entry.value)
                      .where(entry.kind == models.IntakeAllowKind.address).order_by(entry.value))
    return [_sender_out(row, opted_out) for row, opted_out in rows]


def _sender_out(entry: models.IntakeAllowEntry, opted_out: bool) -> AllowedSenderOut:
    return AllowedSenderOut.model_validate(entry).model_copy(update={"receipts_opted_out": opted_out})


@router.post(
    "/email-intake/allowed-senders", response_model=AllowedSenderOut, status_code=201, dependencies=[Depends(_require_enabled)]
)
def add_allowed_sender(body: AllowedSenderCreate, db: Session = Depends(get_db)):
    value = body.value.strip().lower()
    local, _, domain = value.partition("@")
    if len(value) > 254 or len(local) > 64 or not _LOCAL.fullmatch(local) or not _DOMAIN.fullmatch(domain):
        raise HTTPException(422, "Enter one valid email address.")
    entry = models.IntakeAllowEntry(
        kind=models.IntakeAllowKind.address, value=value, label=body.label, send_receipts=body.send_receipts,
    )
    db.add(entry)
    try:
        db.commit()
    except IntegrityError as exc:
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) != "uq_intake_allow_entries_value":
            raise
        raise HTTPException(409, "This address is already on the list.") from None
    db.refresh(entry)
    return _sender_out(entry, db.get(models.IntakeNotificationOptOut, entry.value) is not None)


@router.patch(
    "/email-intake/allowed-senders/{entry_id}", response_model=AllowedSenderOut, dependencies=[Depends(_require_enabled)]
)
def change_allowed_sender(entry_id: uuid.UUID, body: AllowedSenderChange, db: Session = Depends(get_db)):
    entry = db.get(models.IntakeAllowEntry, entry_id)
    if entry is None or entry.kind != models.IntakeAllowKind.address:
        raise HTTPException(404, "Allowed sender not found.")
    if body.label is None and body.send_receipts is None:
        raise HTTPException(422, "Provide a team or role or a receipt preference.")
    if body.label is not None:
        entry.label = body.label
    if body.send_receipts is not None:
        entry.send_receipts = body.send_receipts
    db.commit()
    db.refresh(entry)
    return _sender_out(entry, db.get(models.IntakeNotificationOptOut, entry.value) is not None)


@router.delete("/email-intake/allowed-senders/{entry_id}", status_code=204, dependencies=[Depends(_require_enabled)])
def remove_allowed_sender(entry_id: uuid.UUID, db: Session = Depends(get_db)):
    entry = db.get(models.IntakeAllowEntry, entry_id)
    if entry is None:
        raise HTTPException(404, "Allowed sender not found.")
    db.delete(entry)
    db.commit()
    return Response(status_code=204)


@router.get("/email-intake/log", response_model=EmailLogPage, dependencies=[Depends(_require_enabled)])
def email_log(
    db: Session = Depends(get_db), limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)
):
    table = models.IntakeMessage
    rows = db.scalars(
        select(table).order_by(table.received_at.desc(), table.id.desc()).options(selectinload(table.files))
        .limit(limit).offset(offset)
    ).all()
    items = []
    for row in rows:
        outcomes = [item.outcome for item in row.files]
        items.append(EmailLogRow(
            id=row.id, received_at=row.received_at, outcome=row.outcome, reason=row.reason,
            file_count=row.file_count, files_skipped=row.files_skipped,
            files_loaded=sum(x in (intake.FileOutcome.loaded, intake.FileOutcome.needs_report_type, intake.FileOutcome.released) for x in outcomes),
            files_held=sum(x in (intake.FileOutcome.held, intake.FileOutcome.held_deleted) for x in outcomes),
            files_refused=sum(x in (intake.FileOutcome.refused, intake.FileOutcome.duplicate) for x in outcomes),
            sender_address=row.sender_address, sender_label=row.sender_label, reply_status=row.reply_status,
        ))
    return EmailLogPage(items=items, total=db.scalar(select(func.count()).select_from(table)) or 0)


@router.get("/email-intake/held", response_model=list[HeldFileOut], dependencies=[Depends(_require_enabled)])
def list_held_files(db: Session = Depends(get_db)):
    table = models.IntakeFile
    files = db.scalars(
        select(table).where(table.outcome == intake.FileOutcome.held)
        .options(selectinload(table.message)).order_by(table.created_at, table.message_id, table.position)
    ).all()
    return [
        HeldFileOut(id=item.id, received_at=item.message.received_at, sender_label=item.message.sender_label,
                    sender_address=item.message.sender_address, original_filename=item.original_filename,
                    position=item.position,
                    reason=_FILE_REASON.get(item.reason_code or "", _FILE_REASON["unsure"]),
                    page_count=item.page_count, size_bytes=item.size_bytes)
        for item in files
    ]


def _get_held(db: Session, file_id: uuid.UUID, *, lock: bool = False) -> tuple[models.IntakeFile, Path]:
    table = models.IntakeFile
    query = select(table).where(table.id == file_id)
    item = db.scalar(query.with_for_update() if lock else query)
    if item is None or (not lock and item.outcome != intake.FileOutcome.held):
        raise HTTPException(404, "Held file not found.")
    if item.outcome != intake.FileOutcome.held:
        raise HTTPException(409, "This file was already released or deleted.")
    try:
        path = intake.held_path(item)
    except (ValueError, OSError):
        raise HTTPException(404, "Held file not found.") from None
    if not path.is_file():
        raise HTTPException(404, "Held file not found.")
    return item, path


@router.get("/email-intake/held/{file_id}/file", dependencies=[Depends(_require_enabled)])
def download_held_file(file_id: uuid.UUID, db: Session = Depends(get_db)):
    # Attachment only: a held PDF is untrusted, so no browser PDF viewer may open it (the preview is a sandboxed image).
    item, path = _get_held(db, file_id)
    return FileResponse(
        path, media_type="application/pdf", filename=item.original_filename or f"attachment-{item.position}.pdf",
        content_disposition_type="attachment",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
    )


@router.get(
    "/email-intake/held/{file_id}/pages/{page}", dependencies=[Depends(_require_enabled)],
    response_class=Response, responses={200: {"content": {"image/png": {}}}},
)
def preview_held_page(file_id: uuid.UUID, page: int, db: Session = Depends(get_db)):
    item, path = _get_held(db, file_id)
    try:
        data = path.read_bytes()
    except OSError:
        raise HTTPException(404, "Held file not found.") from None
    # The PDF is rendered in the sandboxed child (no pdfium in this process, which holds the secrets).
    rendered = render_page(data, page, width=1200)
    if rendered.status == "page_not_found":
        raise HTTPException(404, "Page not found.")
    if rendered.status != "ok":
        raise HTTPException(422, "Could not preview this PDF.")
    image = rendered.png
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}
    if item.preview_key is not None:
        headers["X-Held-Preview-Key"] = str(item.preview_key)
    return Response(image, media_type="image/png", headers=headers)


@router.post("/email-intake/held/{file_id}/release", response_model=ReleaseOut, dependencies=[Depends(_require_enabled)])
def release_held_file(file_id: uuid.UUID, body: HeldReleaseRequest | None = None, db: Session = Depends(get_db)):
    item, path = _get_held(db, file_id, lock=True)
    if body is None or body.preview_key != item.preview_key:
        raise HTTPException(409, "Preview this PDF before creating a draft.")
    if item.content_sha256 and find_read_copy(db, item.content_sha256):
        raise HTTPException(409, "This PDF is already in ServiceLedger.")
    contents = path.read_bytes()
    paths: list[Path] = []
    try:
        item.outcome = intake.FileOutcome.released
        item.decided_at = datetime.now(timezone.utc)
        item.held_path = None
        item.preview_key = None
        queued = intake.create_draft(db, item, contents, extract_text(contents), paths)
        assert item.report is not None and item.read_state is not None
        result = ReleaseOut(report_id=item.report.id, read_state=item.read_state)
        db.commit()
    except Exception:
        intake.clean_paths(paths)
        raise
    intake.clean_paths([path])
    if queued:
        notify_job_queued()
    return result


@router.delete("/email-intake/held/{file_id}", status_code=204, dependencies=[Depends(_require_enabled)])
def delete_held_file(file_id: uuid.UUID, db: Session = Depends(get_db)):
    item, path = _get_held(db, file_id, lock=True)
    item.outcome = intake.FileOutcome.held_deleted
    item.decided_at = datetime.now(timezone.utc)
    item.held_path = None
    item.preview_key = None
    item.original_filename = None
    db.commit()
    intake.clean_paths([path])
    return Response(status_code=204)


@router.get("/reports/{report_id}/intake-state", response_model=IntakeStateOut)
def report_intake_state(report_id: uuid.UUID, db: Session = Depends(get_db)):
    report = db.get(models.Report, report_id)
    if report is None:
        raise HTTPException(404, "Report not found.")
    attachment = min(report.attachments, key=lambda row: (row.created_at, row.id), default=None)
    jobs: dict[models.ExtractionJobKind, schemas.ExtractionJobOut | None] = {
        kind: None for kind in models.ExtractionJobKind
    }
    if attachment:
        for job in db.scalars(
            select(models.ExtractionJob).where(models.ExtractionJob.attachment_id == attachment.id)
            .order_by(models.ExtractionJob.started_at.desc().nulls_last(), models.ExtractionJob.id.desc())
        ):
            if jobs[job.kind] is None:
                jobs[job.kind] = schemas.ExtractionJobOut.model_validate(job)
    source = ReportSourceOut.model_validate(report.source) if report.source else None
    translation_required = bool(
        attachment and source and source.read_state == models.IntakeReadState.needs_person
        and attachment.translation_status is None and translation_gate(attachment)
    )
    return IntakeStateOut(
        report_id=report.id, status=report.status, attachment_id=attachment.id if attachment else None,
        translation_status=attachment.translation_status if attachment else None,
        translation_required=translation_required, latest_jobs=jobs, source=source,
    )
