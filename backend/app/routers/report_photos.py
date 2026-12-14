"""Photos on a report (docs/features/report-photos/API.md).

Thin routes over services/report_photos.py. Every route is a plain `def`, which FastAPI runs in a worker thread:
the pipeline's face check is CPU-bound and holds a process-wide lock, so it must never run on the event loop.

The switch (`REPORT_PHOTOS_ENABLED`, AC-27a) is checked by the route class below before anything else, so with it
off every endpoint answers 404 without reading the body or touching the database. An upload is the image itself as
the request body, read from the stream into memory with a cap (`_photo_body`): no multipart form, because Starlette
spools a large part to a temporary file, and R-1 forbids any copy on disk before the server's own face check.

What is logged is the service's one line per upload and per delete (photo id, report id, stored size,
server_blurred). Never a caption, the bytes or a file name (AC-30).
"""
from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models, schemas
from app.config import get_settings
from app.db import get_db
from app.services.report_photos import (
    CHECK_FAILED_MESSAGE,
    FINALIZED_MESSAGE,
    PhotoCheckFailedError,
    PhotoTooLargeError,
    PhotoTypeError,
    ReportFinalizedError,
    add_photo,
    download_name,
    get_photo,
    remove_photo,
    set_caption,
)

logger = logging.getLogger(__name__)

SWITCH_OFF_DETAIL = "Not found"
MISSING_FILE_DETAIL = "Photo file is missing from storage"
PHOTO_MEDIA_TYPE = "image/jpeg"
# AC-27: browsers and proxies keep no shared copy; nosniff so the bytes are only ever shown as an image.
PHOTO_HEADERS = {"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"}


class _SwitchedRoute(APIRoute):
    """A route that answers 404 while report photos are switched off, before FastAPI reads the body, parses
    parameters or opens a database session (API.md, "Switch")."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def switched(request: Request) -> Response:
            if not get_settings().report_photos_enabled:
                raise HTTPException(404, SWITCH_OFF_DETAIL)
            return await handler(request)

        return switched


router = APIRouter(tags=["report photos"], route_class=_SwitchedRoute)


async def _photo_body(request: Request) -> bytes:
    """The request body, read from the stream into memory and cut at max_image_upload_bytes + 1 bytes: enough for
    the pipeline to tell that it is too large (413) without holding more, and never a temporary file (R-1)."""
    cap = get_settings().max_image_upload_bytes + 1
    parts: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        part = chunk[: cap - size]
        parts.append(part)
        size += len(part)
        if size >= cap:
            break
    return b"".join(parts)


def _report(db: Session, report_id: uuid.UUID) -> models.Report:
    report = db.get(models.Report, report_id)
    if report is None:
        raise HTTPException(404, "Report not found")
    return report


def _refuse_finalized(report: models.Report) -> None:
    """Issue #504, AC-02: a finalized report's photos change only after Edit reopens it."""
    if report.status == models.ReportStatus.finalized:
        raise ReportFinalizedError(FINALIZED_MESSAGE)


def _out(photo: models.ReportPhoto) -> schemas.ReportPhotoOut:
    return schemas.ReportPhotoOut(
        id=photo.id,
        report_id=photo.report_id,
        caption=photo.caption,
        width=photo.width,
        height=photo.height,
        created_at=photo.created_at,
        file_url=f"/report-photos/{photo.id}/file",
        thumbnail_url=f"/report-photos/{photo.id}/thumbnail",
        server_blurred=photo.server_blurred,
    )


_UPLOAD_BODY = {
    "requestBody": {
        "required": True,
        "description": "The photo itself (JPEG, PNG or WebP, judged from the bytes), at most 5 MB.",
        "content": {
            media_type: {"schema": {"type": "string", "format": "binary"}}
            for media_type in ("image/jpeg", "image/png", "image/webp")
        },
    }
}
_REFUSALS: dict[int | str, dict[str, Any]] = {
    404: {"description": "Photos are switched off (`Not found`), or the report does not exist."},
    409: {"description": "The report is finalized, already has 10 photos, or would go over its total of photos."},
    413: {"description": "This photo is too large (over 5 MB)."},
    415: {"description": "Only JPEG, PNG and WebP photos can be added."},
    422: {"description": "The photo could not be read, or has too many pixels."},
    500: {"description": CHECK_FAILED_MESSAGE},
}


@router.get("/reports/{report_id}/photos", response_model=list[schemas.ReportPhotoOut])
def list_report_photos(report_id: uuid.UUID, db: Session = Depends(get_db)):
    """The report's photos in the order they were added (created_at, then id)."""
    report = _report(db, report_id)
    photos = db.scalars(
        select(models.ReportPhoto)
        .where(models.ReportPhoto.report_id == report.id)
        .order_by(models.ReportPhoto.created_at, models.ReportPhoto.id)
    ).all()
    return [_out(photo) for photo in photos]


@router.post(
    "/reports/{report_id}/photos",
    response_model=schemas.ReportPhotoOut,
    status_code=201,
    openapi_extra=_UPLOAD_BODY,
    responses=_REFUSALS,
)
def add_report_photo(report_id: uuid.UUID, body: bytes = Depends(_photo_body), db: Session = Depends(get_db)):
    """Add one photo; the body is the image itself. The server checks, cleans, face-checks and re-encodes it in
    memory before anything is written (services/report_photos.add_photo). The caption is set with PATCH afterwards,
    so it never appears in a URL or a request log (AC-30). Errors in the order of API.md."""
    report = _report(db, report_id)
    _refuse_finalized(report)  # a fast answer; add_photo checks again under the report's row lock
    try:
        photo = add_photo(db, report, body)
    except PhotoTooLargeError as exc:
        raise HTTPException(413, str(exc)) from None
    except PhotoTypeError as exc:
        raise HTTPException(415, str(exc)) from None
    except PhotoCheckFailedError as exc:
        # Its own message: the generic 500 handler would hide that nothing was saved (R-1).
        raise HTTPException(500, str(exc)) from None
    return _out(photo)


@router.patch("/reports/{report_id}/photos/{photo_id}", response_model=schemas.ReportPhotoOut)
def set_report_photo_caption(
    report_id: uuid.UUID, photo_id: uuid.UUID, payload: schemas.ReportPhotoCaptionIn, db: Session = Depends(get_db)
):
    """Set or clear the caption: trimmed, at most 200 characters, scrubbed (AC-04). A photo of another report is
    not found. Refused on a finalized report."""
    report = _report(db, report_id)
    get_photo(db, report, photo_id)
    _refuse_finalized(report)  # a fast answer; set_caption checks again under the report's row lock
    return _out(set_caption(db, report, photo_id, payload.caption))


@router.delete("/reports/{report_id}/photos/{photo_id}", status_code=204)
def delete_report_photo(report_id: uuid.UUID, photo_id: uuid.UUID, db: Session = Depends(get_db)):
    """Delete the photo, then its two files at once (R-6, AC-05). Refused on a finalized report."""
    report = _report(db, report_id)
    get_photo(db, report, photo_id)
    _refuse_finalized(report)  # a fast answer; remove_photo checks again under the report's row lock
    remove_photo(db, report, photo_id)
    return Response(status_code=204)


def _stored(db: Session, photo_id: uuid.UUID, thumbnail: bool) -> tuple[models.ReportPhoto, Path]:
    photo = db.get(models.ReportPhoto, photo_id)
    if photo is None:
        raise HTTPException(404, "Photo not found")
    try:
        path: Path | None = Path(photo.thumbnail_path if thumbnail else photo.file_path)
    except ValueError:  # a stored path that would leave the storage root (storage_paths.to_absolute)
        path = None
    if path is None or not path.is_file():
        logger.warning("Photo %s: its %s is missing from storage", photo.id, "thumbnail" if thumbnail else "file")
        raise HTTPException(404, MISSING_FILE_DETAIL)
    return photo, path


@router.get(
    "/report-photos/{photo_id}/file",
    response_class=FileResponse,
    responses={200: {"content": {PHOTO_MEDIA_TYPE: {}}, "description": "The stored photo."}},
)
def get_report_photo_file(photo_id: uuid.UUID, download: bool = False, db: Session = Depends(get_db)):
    """The stored photo. `?download=true` sends it as an attachment named `<serial>-<report date>-photo-<n>.jpg`
    (AC-20); otherwise inline. Private caching only (AC-27)."""
    photo, path = _stored(db, photo_id, thumbnail=False)
    if download:
        return FileResponse(
            path,
            media_type=PHOTO_MEDIA_TYPE,
            filename=download_name(db, photo),
            content_disposition_type="attachment",
            headers=PHOTO_HEADERS,
        )
    return FileResponse(path, media_type=PHOTO_MEDIA_TYPE, headers={**PHOTO_HEADERS, "Content-Disposition": "inline"})


@router.get(
    "/report-photos/{photo_id}/thumbnail",
    response_class=FileResponse,
    responses={200: {"content": {PHOTO_MEDIA_TYPE: {}}, "description": "The 320 px thumbnail."}},
)
def get_report_photo_thumbnail(photo_id: uuid.UUID, db: Session = Depends(get_db)):
    """The 320 px thumbnail (AC-25), with the same headers and errors as the photo."""
    _photo, path = _stored(db, photo_id, thumbnail=True)
    return FileResponse(path, media_type=PHOTO_MEDIA_TYPE, headers={**PHOTO_HEADERS, "Content-Disposition": "inline"})
