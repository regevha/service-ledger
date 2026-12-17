from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pypdfium2 as pdfium
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app import models, schemas
from app.config import get_settings
from app.db import get_db
from app.job_queue import set_email_job_state
from app.job_trigger import notify_job_queued
from app.services.attachment_names import source_name
from app.services.attachment_storage import store_attachment
from app.services.documents import (
    ACCEPTED_DESCRIPTION,
    HTML,
    IMAGE_TYPES,
    PDF,
    detect_media_type,
)
from app.services.duplicates import (
    find_duplicate_report_ids,
    find_read_copy,
)
from app.services.field_locator import FieldToLocate, Located, locate_fields
from app.services.html_pdf import ensure_display_pdf
from app.services.image_size import ImageSizeError, check_image_size
from app.services.job_limits import (
    CANCELLED_UNSENT,
    enforce_job_limits,
    find_unfinished_job,
)
from app.services.page_text import (
    PDFIUM_LOCK,
    PdfRenderError,
    page_words,
    render_pdf_page,
)
from app.services.source_excerpts import (
    build_excerpts,
    build_translation_excerpts,
    position_excerpt,
)
from app.services.text_reader import extract_text
from app.services.translation import current_translation, translation_gate
from app.services.upload_grouping import compose, load_source, source_page_count

logger = logging.getLogger(__name__)

router = APIRouter(tags=["attachments"])
settings = get_settings()


@router.post("/uploads/inspect")
async def inspect_upload(file: UploadFile) -> dict[str, int]:
    data, media = await load_source(file)
    return {"page_count": await run_in_threadpool(source_page_count, data, media)}


@router.post("/uploads/compose", response_class=Response, responses={200: {"content": {PDF: {}}}})
async def compose_upload(files: list[UploadFile] = File(), selection: str = Form()) -> Response:
    return Response(
        await compose(files, selection), media_type=PDF,
        headers={"Content-Disposition": "attachment", "X-Content-Type-Options": "nosniff"},
    )


@router.post(
    "/reports/{report_id}/attachments",
    response_model=schemas.AttachmentOut,
    status_code=201,
    responses={
        409: {
            "description": "This exact file is already on file under a report that has been read. "
            "Body: {detail, existing_report_id}. Nothing is stored."
        }
    },
)
async def upload_attachment(report_id: uuid.UUID, file: UploadFile, request: Request, db: Session = Depends(get_db)):
    """§4 step 1 / §9: upload a scanned original. The only entry path for
    MVP (§4) — there is no blank-form fallback."""
    report = db.get(models.Report, report_id)
    if not report:
        raise HTTPException(404, "Report not found")

    # Validate the bytes before anything touches the disk. The type comes from
    # the file's own leading bytes, never from the client-supplied
    # content_type: that header is whatever the uploader's browser or script
    # says (a "text/html" upload used to be stored with that type and served
    # straight back from GET /attachments/{id}/file), and Claude needs the
    # real type to read the file (services/documents.py).
    # Read in chunks and stop at the limit, so a very large upload is never held
    # in memory whole. The type (and with it the limit) is known from the first chunk.
    first = await file.read(_CHUNK_BYTES)
    if not first:
        raise HTTPException(422, "The uploaded file is empty.")
    media_type = detect_media_type(first)
    if media_type is None:
        raise HTTPException(415, f"Unsupported file type. Upload {ACCEPTED_DESCRIPTION}.")
    limit = {
        PDF: settings.max_pdf_upload_bytes,
        HTML: settings.max_html_upload_bytes,
    }.get(media_type, settings.max_image_upload_bytes)
    kind_name = {PDF: "PDF", HTML: "HTML file"}.get(media_type, "image")
    chunks, size = [first], len(first)
    while size <= limit:
        chunk = await file.read(_CHUNK_BYTES)
        if not chunk:
            break
        chunks.append(chunk)
        size += len(chunk)
    if size > limit:
        declared = request.headers.get("content-length")
        shown = f"{int(declared) / 1048576:.1f} MB" if declared and declared.isdigit() else f"over {limit // 1048576} MB"
        raise HTTPException(
            413,
            f"This {kind_name} is {shown}; "
            f"the limit is {limit // 1048576} MB. Reduce its size or resolution and upload it again.",
        )
    contents = b"".join(chunks)
    if detect_media_type(contents) != media_type:
        raise HTTPException(415, f"Unsupported file type. Upload {ACCEPTED_DESCRIPTION}.")
    if media_type in IMAGE_TYPES:
        try:
            check_image_size(contents)  # too small or too many pixels: refused before anything is stored or read
        except ImageSizeError as e:
            raise HTTPException(422, str(e)) from None

    # The exact same file already read under another report: don't store it
    # and don't let it be classified and extracted a second time (two more
    # model calls, same answer). Point at the existing report instead. A
    # report that was never read (draft, classified only) doesn't count, so
    # re-uploading after a failed first attempt still works.
    content_sha256 = hashlib.sha256(contents).hexdigest()
    existing = find_read_copy(db, content_sha256, report_id)
    if existing is not None:
        return JSONResponse(
            status_code=409,
            content={
                "detail": "This exact file is already on file. Open the existing report instead of loading it again.",
                "existing_report_id": str(existing.id),
            },
        )

    attachment, _ = store_attachment(db, report_id, contents, media_type, file.filename)
    db.commit()
    db.refresh(attachment)
    # Same bytes, or the same work-order number, already on file under another
    # report? Warn, don't block: the file is stored either way, and the
    # response tells the intake screen.
    duplicates = find_duplicate_report_ids(db, attachment)
    return schemas.AttachmentOut.model_validate(attachment).model_copy(update={"duplicate_report_ids": duplicates})


@router.get("/attachments/{attachment_id}/file")
def get_attachment_file(attachment_id: uuid.UUID, inline: bool = False, db: Session = Depends(get_db)):
    """Serves the original scanned file back byte-for-byte off local disk
    (§8: local disk for MVP) — the report screen's "View original scan"
    link. Nothing here re-derives, re-encodes, or previews the file; it's
    the same bytes upload_attachment wrote, so a technician can always check
    the review screen's extracted values against the actual scan.

    By default the response is an attachment (a link to it downloads the file).
    `?inline=1` serves the same bytes for display instead, which the translation
    review needs: a browser refuses to show an attachment in an <iframe>, so the
    original pane stayed blank (found 2026-10-16 with the Cytek PDF, whose pages
    are images; a text PDF behaved the same in Chromium)."""
    attachment = db.get(models.Attachment, attachment_id)
    if not attachment:
        raise HTTPException(404, "Attachment not found")

    path = Path(attachment.file_path)
    if not path.exists():
        # Genuinely seen in practice with the stub-mode E2E/demo databases,
        # which get reseeded independently of storage/attachments/ on disk —
        # a stale attachment row can outlive its file. Distinct from a
        # missing row (404 above) so this is diagnosable rather than looking
        # like a bad attachment_id.
        raise HTTPException(404, "Attachment file is missing from storage")

    # The browser's save-as name is the uploader's own file name. Starlette
    # encodes a non-ASCII name (Hebrew) as filename*=utf-8''... for us.
    original_name = source_name(attachment)
    if attachment.file_type == HTML:
        # An HTML upload is never served back as a web page (it could run script on this origin).
        # Shown inline it is the text the app reads; downloaded it is the original bytes, as opaque data.
        safe = {"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox; default-src 'none'"}
        if inline:
            copy = ensure_display_pdf(path)
            if copy is not None:
                # The PDF copy rendered with scripts and network off, shown like any stored PDF.
                return FileResponse(copy, media_type="application/pdf", filename=original_name + ".pdf", content_disposition_type="inline", headers=safe)
            return Response(extract_text(path.read_bytes()), media_type="text/plain; charset=utf-8", headers=safe)
        return FileResponse(
            path, media_type="application/octet-stream", filename=original_name, content_disposition_type="attachment", headers=safe
        )
    return FileResponse(
        path,
        media_type=attachment.file_type or "application/octet-stream",
        filename=original_name,
        content_disposition_type="inline" if inline else "attachment",
        # Only PDFs and raster images are ever stored (checked at upload), and
        # this keeps the browser from treating them as anything else.
        headers={"X-Content-Type-Options": "nosniff"} if inline else None,
    )


def _stored_scan(db: Session, attachment_id: uuid.UUID) -> tuple[models.Attachment, Path]:
    attachment = db.get(models.Attachment, attachment_id)
    if not attachment:
        raise HTTPException(404, "Attachment not found")
    path = Path(attachment.file_path)
    if not path.exists():
        raise HTTPException(404, "Attachment file is missing from storage")
    return attachment, path


def _pdf_view(attachment: models.Attachment, path: Path) -> Path | None:
    """The PDF to draw pages, words and field positions from: the stored PDF itself, or for an HTML report
    its PDF copy (made on first use). None for an image, and for an HTML report whose copy cannot be made."""
    if attachment.file_type == "application/pdf":
        return path
    if attachment.file_type == HTML:
        return ensure_display_pdf(path)
    return None


@router.get("/attachments/{attachment_id}/pages")
def get_attachment_pages(attachment_id: uuid.UUID, db: Session = Depends(get_db)):
    """How many viewable pages the stored scan has (an image is one page).
    The phone's Scan view lists these and fetches each as a PNG, because
    Android Chrome cannot show a PDF inside an <iframe>."""
    attachment, path = _stored_scan(db, attachment_id)
    pdf_path = _pdf_view(attachment, path)
    if pdf_path is not None:
        try:
            with PDFIUM_LOCK:
                pdf = pdfium.PdfDocument(str(pdf_path))
                try:
                    return {"page_count": len(pdf)}
                finally:
                    pdf.close()
        except pdfium.PdfiumError:
            raise HTTPException(422, "The stored PDF could not be opened") from None
    if attachment.file_type == HTML:
        # No PDF copy could be made: the screens show the extracted text instead of page images.
        return {"page_count": 1, "kind": "text"}
    return {"page_count": 1}


@router.get("/attachments/{attachment_id}/pages/{page}")
def get_attachment_page_image(
    attachment_id: uuid.UUID,
    page: int,
    width: int = Query(900, ge=200, le=2400),
    db: Session = Depends(get_db),
):
    """One page of the stored scan as a PNG `width` pixels wide (1-based).
    A raster image scan is returned as stored."""
    attachment, path = _stored_scan(db, attachment_id)
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"}
    pdf_path = _pdf_view(attachment, path)
    if attachment.file_type == HTML and pdf_path is None:
        raise HTTPException(404, "This HTML report has no page images")
    if pdf_path is None:
        if page != 1:
            raise HTTPException(404, "Page not found")
        return FileResponse(path, media_type=attachment.file_type or "application/octet-stream", headers=headers)

    try:
        image = render_pdf_page(pdf_path, page, width)
    except IndexError:
        raise HTTPException(404, "Page not found") from None
    except PdfRenderError:
        raise HTTPException(422, "The stored PDF could not be opened") from None
    return Response(image, media_type="image/png", headers=headers)


@router.get("/attachments/{attachment_id}/pages/{page}/words", response_model=schemas.PageWordsOut)
def get_attachment_page_words(attachment_id: uuid.UUID, page: int, db: Session = Depends(get_db)):
    """The words on one page of a stored PDF and where they sit (fractions of
    the page, from the top left). The template editor draws these over the page
    image so a person can click a word or drag a box to turn it into a field.
    An image scan, or a PDF with no text layer, has no words (`has_text` false)."""
    attachment, path = _stored_scan(db, attachment_id)
    pdf_path = _pdf_view(attachment, path)
    if pdf_path is None:
        if page != 1:
            raise HTTPException(404, "Page not found")
        return schemas.PageWordsOut(page=1, has_text=False, words=[])
    path = pdf_path

    try:
        words, has_text = page_words(path, page)
    except IndexError:
        raise HTTPException(404, "Page not found") from None
    except pdfium.PdfiumError:
        raise HTTPException(422, "The stored PDF could not be opened") from None
    return schemas.PageWordsOut(
        page=page,
        has_text=has_text,
        words=[schemas.WordBoxOut(text=w.text, x=w.x, y=w.y, w=w.w, h=w.h, line=w.line) for w in words],
    )


@router.get(
    "/attachments/{attachment_id}/field-locations",
    response_model=schemas.FieldLocationsOut,
    response_model_exclude_unset=True,
)
def get_attachment_field_locations(attachment_id: uuid.UUID, db: Session = Depends(get_db)):
    """Where each field of this document's report was read from, so the review screen can draw the fields on
    the PDF. A value is looked up among the page's words, using what the reading first produced (so a field
    a person has since corrected still points at the spot it came from). Evidence crops are returned separately
    from value highlights so label context and local OCR never appear as precise field positions."""
    attachment, path = _stored_scan(db, attachment_id)
    pdf_path = _pdf_view(attachment, path)
    if attachment.file_type == HTML and pdf_path is None:
        return schemas.FieldLocationsOut(has_text=False, page_count=1, fields={}, kind="text")
    report = attachment.report
    translation = current_translation(attachment)
    if translation is not None and translation.status == models.TranslationStatus.accepted:
        image = pdf_path is None
        try:
            located = locate_fields(pdf_path, []) if pdf_path is not None else Located(False, 1)
        except pdfium.PdfiumError:
            raise HTTPException(422, "The stored PDF could not be opened") from None
        return schemas.FieldLocationsOut(
            has_text=located.has_text,
            page_count=located.page_count,
            fields={},
            excerpts=build_translation_excerpts(
                pdf_path or path, located, _wanted_fields(report, translated=True),
                translation.ignored_pages, image=image,
            ),
        )
    model_boxes = _model_boxes(report, attachment)
    if pdf_path is None:
        fields = _model_locations(model_boxes, 1)
        positions = fields.copy()
        template = report.applied_template
        if template is not None and (model_boxes or len(report.attachments) == 1):
            sources = {
                f["name"]: f["source"] for f in template.field_schema.get("fields", [])
                if f.get("name") and f.get("source")
            }
            for name, loc in _model_locations(sources, 1, source="template").items():
                positions.setdefault(name, loc)
        excerpts = {name: crop for name, loc in positions.items() if (crop := position_excerpt(loc, 1))}
        result = schemas.FieldLocationsOut(has_text=False, page_count=1, fields=fields)
        if excerpts:
            result.excerpts = excerpts
        return result

    wanted = _wanted_fields(report)
    try:
        located = locate_fields(pdf_path, wanted)
    except pdfium.PdfiumError:
        raise HTTPException(422, "The stored PDF could not be opened") from None
    fields = {
        name: schemas.FieldLocationOut(
            page=loc.page,
            rects=[schemas.RectOut(x=r.x, y=r.y, w=r.w, h=r.h) for r in loc.rects],
            matches=loc.matches,
            ambiguous=loc.ambiguous,
            source=loc.source,
        )
        for name, loc in located.fields.items()
    }
    # What the text could not place (a scan has no text at all) falls back to where the model said it read it.
    for name, loc in _model_locations(model_boxes, located.page_count).items():
        fields.setdefault(name, loc)
    result = schemas.FieldLocationsOut(has_text=located.has_text, page_count=located.page_count, fields=fields)
    excerpts = build_excerpts(pdf_path, located, wanted, fields)
    if excerpts:
        result.excerpts = excerpts
    return result


def _wanted_fields(report: models.Report, *, translated: bool = False) -> list[FieldToLocate]:
    template = report.applied_template
    original = report.original_fields or {}
    current = report.extracted_fields or {}

    def first_read(name: str):
        read = original.get(name)
        return read if translated or read not in (None, "", [], {}) else current.get(name)

    wanted = []
    if template is not None:
        for field in template.field_schema.get("fields", []):
            name = field.get("name")
            if name and not (translated and field.get("filled_by_person")):
                wanted.append(FieldToLocate(
                    name, field.get("label") or name, first_read(name), field.get("source"), current.get(name),
                ))
    # Even a blank date can be checked against a printed label.
    wanted.append(FieldToLocate(schemas.REPORT_DATE_KEY, "Service date",
                                report.report_date.isoformat() if report.report_date else None))
    return wanted


def _model_boxes(report: models.Report, attachment: models.Attachment) -> dict:
    """The boxes the model gave for this attachment, or {} when there are none or they belong to another
    document of the same report."""
    stored = report.field_boxes or {}
    if stored.get("attachment_id") != str(attachment.id):
        return {}
    boxes = stored.get("boxes")
    return boxes if isinstance(boxes, dict) else {}


def _model_locations(boxes: dict, page_count: int, *, source: str = "model") -> dict[str, schemas.FieldLocationOut]:
    """Turn saved boxes into approximate locations for the pages that exist."""
    out = {}
    for name, b in boxes.items():
        try:
            page = int(b["page"])
            rect = schemas.RectOut(x=float(b["x"]), y=float(b["y"]), w=float(b["w"]), h=float(b["h"]))
        except (KeyError, TypeError, ValueError):
            continue
        if 1 <= page <= page_count:
            out[name] = schemas.FieldLocationOut(page=page, rects=[rect], matches=1, ambiguous=False, source=source)
    return out


_CHUNK_BYTES = 1024 * 1024


@router.post(
    "/attachments/{attachment_id}/classify",
    response_model=schemas.ExtractionJobOut,
    status_code=202,
)
def classify_attachment(attachment_id: uuid.UUID, db: Session = Depends(get_db)):
    """§4 step 3 / §9 / §3: enqueue a classify job and return immediately —
    `app.worker` is what actually calls Claude and resolves a template when
    confident. This used to run `services.classification.classify` inline in
    the request; §3 is explicit that a vision call ("seconds, not
    milliseconds") shouldn't block an HTTP request, so this endpoint's only
    job now is validating the attachment exists and handing the worker a row
    to pick up. Poll `GET /extraction-jobs/{id}` on the returned job until its
    `status` leaves `pending`/`classifying`."""
    attachment = db.get(models.Attachment, attachment_id)
    if not attachment:
        raise HTTPException(404, "Attachment not found")
    if attachment.report.status == models.ReportStatus.finalized:
        # Without this, classifying an attachment on an already-finalized
        # report lets _run_classify_job (app/worker.py) silently overwrite
        # instrument_id/template_id and revert status back to "classified"
        # while finalized_at stays set — exactly the inconsistent state
        # reports.py's confirm_template rejects with a 409, reachable here
        # through an unguarded path instead.
        raise HTTPException(409, "Cannot classify an attachment on a finalized report.")
    blocked = translation_gate(attachment)
    if blocked:
        raise HTTPException(409, blocked)

    running = find_unfinished_job(db, attachment_id, models.ExtractionJobKind.classify)
    if running is not None:
        return running
    enforce_job_limits(db, attachment_id, models.ExtractionJobKind.classify)

    job = models.ExtractionJob(
        attachment_id=attachment_id,
        kind=models.ExtractionJobKind.classify,
        status=models.ExtractionJobStatus.pending,
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    logger.info("Queued %s job %s for attachment %s", job.kind.value, job.id, attachment_id)
    notify_job_queued()
    return job


@router.post(
    "/attachments/{attachment_id}/extract",
    response_model=schemas.ExtractionJobOut,
    status_code=202,
)
def extract_attachment(attachment_id: uuid.UUID, db: Session = Depends(get_db)):
    """§4 step 4-5 / §9 / §3: enqueue an extract job against the report's
    already-resolved template and return immediately — `app.worker` runs the
    actual Claude vision call asynchronously. The 409 here is still checked
    synchronously (a report with no resolved template is a client mistake to
    reject up front, not something worth a round trip through the queue to
    discover); the worker re-checks the same condition defensively before it
    runs (see `app.worker._run_extract_job`)."""
    attachment = db.get(models.Attachment, attachment_id)
    if not attachment:
        raise HTTPException(404, "Attachment not found")
    report = attachment.report
    if not report.template_id or not report.instrument_id:
        raise HTTPException(
            409, "Report has no resolved instrument/template yet — classify the attachment and confirm a template first (§4)."
        )
    if report.status == models.ReportStatus.finalized:
        # Same reasoning as classify_attachment above: without this,
        # extracting on an already-finalized report lets _run_extract_job
        # silently overwrite extracted_fields and revert status back to
        # "extracted" while finalized_at stays set.
        raise HTTPException(409, "Cannot extract an attachment on a finalized report.")
    blocked = translation_gate(attachment)
    if blocked:
        raise HTTPException(409, blocked)

    running = find_unfinished_job(db, attachment_id, models.ExtractionJobKind.extract)
    if running is not None:
        return running
    enforce_job_limits(db, attachment_id, models.ExtractionJobKind.extract)

    job = models.ExtractionJob(
        attachment_id=attachment_id,
        kind=models.ExtractionJobKind.extract,
        status=models.ExtractionJobStatus.pending,
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    logger.info("Queued %s job %s for attachment %s", job.kind.value, job.id, attachment_id)
    notify_job_queued()
    return job


@router.get("/extraction-jobs/{job_id}", response_model=schemas.ExtractionJobOut)
def get_extraction_job(job_id: uuid.UUID, db: Session = Depends(get_db)):
    """§9: poll job status, classification result, and per-field confidence."""
    job = db.get(models.ExtractionJob, job_id)
    if not job:
        raise HTTPException(404, "Extraction job not found")
    return job


@router.post("/extraction-jobs/{job_id}/approve", response_model=schemas.ExtractionJobOut)
def approve_extraction_job(job_id: uuid.UUID, db: Session = Depends(get_db)):
    """VIEW_PROMPTS: the person read the prompt and pressed Send. The job goes
    back to the queue and this time the Claude call is made."""
    job = db.get(models.ExtractionJob, job_id)
    if not job:
        raise HTTPException(404, "Extraction job not found")
    if job.status != models.ExtractionJobStatus.awaiting_approval:
        raise HTTPException(409, "This job is not waiting for approval.")
    job.params = {**(job.params or {}), "prompt_approved": True}
    job.status = models.ExtractionJobStatus.pending
    db.commit()
    db.refresh(job)
    logger.info("Prompt approved for %s job %s", job.kind.value, job.id)
    notify_job_queued()
    return job


@router.post("/extraction-jobs/{job_id}/cancel", response_model=schemas.ExtractionJobOut)
def cancel_extraction_job(job_id: uuid.UUID, db: Session = Depends(get_db)):
    """The person pressed Cancel. A job that has not started is simply never run, so nothing is
    sent to Claude. A job the worker is already running cannot be interrupted, but its result is
    thrown away and nothing is written (the worker checks before it writes). Either way the job
    ends as failed with "Cancelled." Only a job that already finished is refused."""
    job = db.get(models.ExtractionJob, job_id)
    if not job:
        raise HTTPException(404, "Extraction job not found")
    if job.status in (models.ExtractionJobStatus.succeeded, models.ExtractionJobStatus.failed):
        raise HTTPException(409, "This job has already finished.")
    waiting = job.status == models.ExtractionJobStatus.awaiting_approval
    job.params = {**(job.params or {}), "cancelled": True}
    job.status = models.ExtractionJobStatus.failed
    job.error_message = CANCELLED_UNSENT if waiting else "Cancelled."
    job.completed_at = datetime.now(timezone.utc)
    set_email_job_state(job, models.IntakeReadState.needs_person)
    db.commit()
    db.refresh(job)
    logger.info("Cancelled %s job %s", job.kind.value, job.id)
    return job
