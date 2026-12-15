"""Photos on a report: the server pipeline, removal, captions and the download name.

docs/features/report-photos/API.md. The browser has already shrunk the photo, blurred faces and re-encoded it,
but the server trusts none of that (AC-14, AC-19, R-1): `add_photo` checks the type and size, decodes the photo,
drops every piece of metadata, blurs any face it finds and re-encodes it, all in memory. Nothing reaches the disk
before the face check, and there is never a temporary file. Then the photo and its thumbnail are written under
`<storage root>/<report id>/photos/` and the row is committed.

Everything here is synchronous on purpose: the face check (photo_faces.detect_and_blur) is CPU-bound, takes 0.2 to
0.4 s and holds a process-wide lock, so a route calls these functions from a plain `def` handler (FastAPI runs it
in a worker thread), never from an `async def` one.

Logs name the photo id, the report id, the stored size and `server_blurred`, never a caption, the bytes or a file
name (AC-30).
"""
from __future__ import annotations

import io
import logging
import re
import uuid
import warnings
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.config import get_settings

from .documents import detect_media_type
from .domain_errors import ConflictError, DomainError, InvalidError, NotFoundError
from .image_size import image_dimensions
from .photo_faces import detect_and_blur
from .privacy import scrub_text

logger = logging.getLogger(__name__)

MAX_PHOTOS_PER_REPORT = 10  # R-5, AC-24
MAX_CAPTION_LENGTH = 200  # AC-04, the column is varchar(200)
PHOTO_MAX_SIDE = 2000  # long side of the stored photo, as the browser's imageUpload.ts (AC-23)
THUMBNAIL_MAX_SIDE = 320  # AC-25
JPEG_QUALITY = 85
PHOTO_TYPES = ("image/jpeg", "image/png", "image/webp")  # AC-22: judged from the bytes
_PILLOW_FORMATS = ["JPEG", "PNG", "WEBP"]

FINALIZED_MESSAGE = "This report is finalized. Press Edit to reopen it before changing its photos."
LIMIT_MESSAGE = f"This report already has {MAX_PHOTOS_PER_REPORT} photos."
TOO_LARGE_MESSAGE = "This photo is too large (over 5 MB)."
TYPE_MESSAGE = "Only JPEG, PNG and WebP photos can be added."
UNREADABLE_MESSAGE = "This photo could not be read."
CHECK_FAILED_MESSAGE = "The photo could not be checked. Nothing was saved."
CAPTION_MESSAGE = f"A caption can be at most {MAX_CAPTION_LENGTH} characters."
_MB = 1024 * 1024  # as in "over 5 MB" for max_image_upload_bytes


def total_too_large_message(max_total_bytes: int) -> str:
    """The 409 detail for the report total, with the setting in whole MB: rounded to the nearest MB (half up),
    at least 1, so 10485760 reads "10 MB"."""
    whole_mb = max(1, (max_total_bytes + _MB // 2) // _MB)
    return f"This photo would take the report over {whole_mb} MB of photos."


class ReportFinalizedError(ConflictError):
    """The report is finalized, so its photos cannot change until Edit reopens it (409, issue #504, AC-02)."""


class PhotoLimitError(ConflictError):
    """The report already has MAX_PHOTOS_PER_REPORT photos (409)."""


class PhotoTotalTooLargeError(ConflictError):
    """The encoded photo would take the report's stored photos over report_photos_max_total_bytes (409, AC-24)."""


class PhotoTooLargeError(DomainError):
    """The upload is over max_image_upload_bytes (413). Not mapped in app/main.py: the route answers 413."""


class PhotoTypeError(DomainError):
    """The bytes are not JPEG, PNG or WebP (415). Not mapped in app/main.py: the route answers 415."""


class PhotoUnreadableError(InvalidError):
    """The photo cannot be decoded, or is over the pixel ceiling (422)."""


class PhotoCheckFailedError(DomainError):
    """The face check could not run, so nothing was written (500, R-1). Not mapped in app/main.py: the route
    answers 500 with this message."""


@dataclass(frozen=True)
class PreparedPhoto:
    """A photo after the in-memory pipeline, ready to be written."""

    jpeg: bytes
    thumbnail: bytes
    width: int
    height: int
    server_blurred: bool


# ---------------------------------------------------------------------------------------------------- pipeline


def _check_pixel_ceiling(data: bytes) -> None:
    """The lower of the photo ceiling (report_photos_max_pixels) and the ceiling of services/image_size.py,
    without its minimum size (that one is for scans of a report page, not for photos). Reads the header only."""
    settings = get_settings()
    ceiling = min(settings.report_photos_max_pixels, settings.max_image_pixels_total)
    try:
        size = image_dimensions(data)
    except Image.DecompressionBombError:
        raise PhotoUnreadableError(
            "This image has far too many pixels to open safely. Reduce its resolution and upload it again."
        ) from None
    if size is None:
        raise PhotoUnreadableError(UNREADABLE_MESSAGE)
    width, height = size
    if width * height > ceiling:
        raise PhotoUnreadableError(
            f"This image is {width} x {height} pixels, which is too large to open safely "
            f"(over {ceiling:,} pixels). Reduce its resolution and upload it again."
        )


# Modes that Pillow resizes with LANCZOS as they are (with alpha premultiplied for RGBA and LA).
_RESIZABLE_MODES = ("RGB", "RGBA", "L", "LA")


def _to_rgb(image: Image.Image) -> Image.Image:
    """RGB pixels; transparent parts become white, as in image_size.reading_copy."""
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        flat = Image.new("RGB", rgba.size, "white")
        flat.paste(rgba, mask=rgba.getchannel("A"))
        return flat
    return image if image.mode == "RGB" else image.convert("RGB")


def _decode(data: bytes) -> Image.Image:
    """The photo as RGB pixels and nothing else: EXIF orientation applied, at most PHOTO_MAX_SIDE on the long
    side, and a fresh image with no metadata of any kind (no EXIF, ICC, XMP, comment or thumbnail).

    Shrinks first, then orients and converts, so the full-size pixels are held once and never copied (code
    review finding 1). A JPEG decodes at a reduced size; a PNG or WebP decodes at full size, which the photo
    pixel ceiling keeps small enough."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)  # the ceiling above decides
            with Image.open(io.BytesIO(data), formats=_PILLOW_FORMATS) as opened:
                opened.draft("RGB", (PHOTO_MAX_SIDE, PHOTO_MAX_SIDE))  # JPEG: decode at a reduced size
                opened.load()
                image: Image.Image = opened
                if image.mode not in _RESIZABLE_MODES:
                    # A palette or 1-bit image would shrink with nearest-neighbour only; convert it first.
                    image = _to_rgb(image)
                image.thumbnail((PHOTO_MAX_SIDE, PHOTO_MAX_SIDE), Image.Resampling.LANCZOS)
                small = _to_rgb(ImageOps.exif_transpose(image))
                # Only the pixels go on: Image.frombytes carries no info dictionary from the original.
                return Image.frombytes("RGB", small.size, small.tobytes())
    except (OSError, ValueError, SyntaxError, EOFError, Image.DecompressionBombError):
        raise PhotoUnreadableError(UNREADABLE_MESSAGE) from None


def _encode(image: Image.Image) -> bytes:
    """JPEG with no EXIF, ICC profile, comment or embedded thumbnail: `image` has an empty info dictionary and
    nothing else is passed to the encoder."""
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return out.getvalue()


def prepare_photo(data: bytes) -> PreparedPhoto:
    """Steps 1 to 6 of API.md, in memory only. Raises PhotoTooLargeError, PhotoTypeError, PhotoUnreadableError
    or PhotoCheckFailedError, in that order of checks; writes nothing."""
    limit = get_settings().max_image_upload_bytes
    if len(data) > limit:
        raise PhotoTooLargeError(TOO_LARGE_MESSAGE)
    if detect_media_type(data) not in PHOTO_TYPES:
        raise PhotoTypeError(TYPE_MESSAGE)
    _check_pixel_ceiling(data)
    # Shrunk before the face check rather than after (API.md lists it after): photo_faces is tuned for the photo
    # at its stored size, and the pixels it checks are then exactly the ones stored.
    image = _decode(data)
    try:
        image, faces = detect_and_blur(image)
    except Exception as exc:  # noqa: BLE001 - any failure of the face step refuses the upload (R-1)
        logger.error("Face check failed, photo refused and nothing written: %s", type(exc).__name__)
        raise PhotoCheckFailedError(CHECK_FAILED_MESSAGE) from None
    jpeg = _encode(image)
    if len(jpeg) > limit:
        raise PhotoTooLargeError(TOO_LARGE_MESSAGE)
    thumb = image.copy()
    thumb.thumbnail((THUMBNAIL_MAX_SIDE, THUMBNAIL_MAX_SIDE), Image.Resampling.LANCZOS)
    return PreparedPhoto(
        jpeg=jpeg, thumbnail=_encode(thumb), width=image.width, height=image.height, server_blurred=faces > 0
    )


# ---------------------------------------------------------------------------------------------------- rows


def count_photos(db: Session, report_id: uuid.UUID) -> int:
    return db.scalar(
        select(func.count()).select_from(models.ReportPhoto).where(models.ReportPhoto.report_id == report_id)
    ) or 0


def _check_not_finalized(status: models.ReportStatus | None) -> None:
    if status == models.ReportStatus.finalized:
        raise ReportFinalizedError(FINALIZED_MESSAGE)


def _current_status(db: Session, report_id: uuid.UUID) -> models.ReportStatus | None:
    """The status as stored now (a column select, so not the possibly stale one of the loaded report)."""
    return db.scalar(select(models.Report.status).where(models.Report.id == report_id))


def _check_room(db: Session, report_id: uuid.UUID) -> None:
    if count_photos(db, report_id) >= MAX_PHOTOS_PER_REPORT:
        raise PhotoLimitError(LIMIT_MESSAGE)


def _stored_bytes(db: Session, report_id: uuid.UUID) -> int:
    """Sum of size_bytes of the report's stored photos (thumbnails are not counted)."""
    return db.scalar(
        select(func.coalesce(func.sum(models.ReportPhoto.size_bytes), 0)).where(
            models.ReportPhoto.report_id == report_id
        )
    ) or 0


def _check_total(db: Session, report_id: uuid.UUID, new_bytes: int) -> None:
    max_total = get_settings().report_photos_max_total_bytes
    if _stored_bytes(db, report_id) + new_bytes > max_total:
        raise PhotoTotalTooLargeError(total_too_large_message(max_total))


def _lock_report(db: Session, report_id: uuid.UUID) -> models.ReportStatus:
    """Lock the report's row until the commit, so two uploads cannot both see room for one more photo, and a
    finalize cannot slip in between the check and the write. Returns the status read under the lock."""
    status = db.scalar(select(models.Report.status).where(models.Report.id == report_id).with_for_update())
    if status is None:  # the column is NOT NULL, so None means the report is gone
        raise NotFoundError("Report not found")
    return status


def _remove_files(paths: list[Path], photo_id: uuid.UUID) -> None:
    """Best effort, inside the storage root only: a file that cannot be removed is logged by photo id."""
    root = get_settings().attachment_storage_path.resolve()
    for path in paths:
        resolved = path.resolve()
        if root not in resolved.parents:
            logger.warning("Photo %s: a stored path outside the storage root was not removed", photo_id)
            continue
        try:
            resolved.unlink(missing_ok=True)
        except OSError:
            logger.warning("Photo %s: could not remove one of its files", photo_id)


def add_photo(db: Session, report: models.Report, data: bytes) -> models.ReportPhoto:
    """Add one photo to `report` and commit (API.md, POST /reports/{report_id}/photos).

    Checks in the order of API.md: ReportFinalizedError (409), PhotoLimitError (409), PhotoTooLargeError (413), PhotoTypeError (415),
    PhotoUnreadableError (422), PhotoCheckFailedError (500), PhotoTooLargeError for the encoded photo (413), then
    PhotoTotalTooLargeError (409) when the encoded photo would take the report's stored photos over
    report_photos_max_total_bytes. The status and the count are checked first without a lock (so a finalized or
    full report answers 409 before the photo is processed) and again under a row lock on the report just before
    the write, followed by the total under the same lock; so a report finalized while the photo was processed is
    refused too (issue #504). A refusal there rolls back, which releases the lock, and writes nothing. A report deleted
    in between raises NotFoundError. The two files are removed again when the write or the commit fails."""
    _check_not_finalized(_current_status(db, report.id))
    _check_room(db, report.id)
    prepared = prepare_photo(data)
    status = _lock_report(db, report.id)
    try:
        _check_not_finalized(status)
        _check_room(db, report.id)
        _check_total(db, report.id, len(prepared.jpeg))
    except (ReportFinalizedError, PhotoLimitError, PhotoTotalTooLargeError):
        db.rollback()
        raise

    photo_id = uuid.uuid4()
    folder = get_settings().attachment_storage_path / str(report.id) / "photos"
    photo_path = folder / f"{photo_id}.jpg"
    thumb_path = folder / f"{photo_id}.thumb.jpg"
    files = [photo_path, thumb_path]
    try:
        folder.mkdir(parents=True, exist_ok=True)
        photo_path.write_bytes(prepared.jpeg)
        thumb_path.write_bytes(prepared.thumbnail)
        photo = models.ReportPhoto(
            id=photo_id,
            report_id=report.id,
            file_path=str(photo_path),
            thumbnail_path=str(thumb_path),
            width=prepared.width,
            height=prepared.height,
            size_bytes=len(prepared.jpeg),
            server_blurred=prepared.server_blurred,
        )
        db.add(photo)
        db.commit()
    except BaseException:
        db.rollback()
        _remove_files(files, photo_id)
        raise
    logger.info(
        "Photo added: photo_id=%s report_id=%s size_bytes=%d server_blurred=%s",
        photo_id, report.id, len(prepared.jpeg), prepared.server_blurred,
    )
    return photo


def get_photo(db: Session, report: models.Report, photo_id: uuid.UUID) -> models.ReportPhoto:
    """The photo, or NotFoundError("Photo not found") when it does not exist or belongs to another report."""
    photo = db.get(models.ReportPhoto, photo_id)
    if photo is None or photo.report_id != report.id:
        raise NotFoundError("Photo not found")
    return photo


def _locked_photo(db: Session, report: models.Report, photo_id: uuid.UUID) -> models.ReportPhoto:
    """Lock the report's row until the commit (as add_photo does), then find the photo and refuse a finalized
    report, both as they stand under the lock and in the order of API.md (photo not found, then finalized). So a
    finalize committed after the route's fast check cannot let a caption change or a delete through (issue #504,
    #517). A refusal rolls back, which releases the lock."""
    try:
        status = _lock_report(db, report.id)
        photo = db.get(models.ReportPhoto, photo_id, populate_existing=True)  # read again, not the cached row
        if photo is None or photo.report_id != report.id:
            raise NotFoundError("Photo not found")
        _check_not_finalized(status)
    except (NotFoundError, ReportFinalizedError):
        db.rollback()
        raise
    return photo


def remove_photo(db: Session, report: models.Report, photo_id: uuid.UUID) -> None:
    """Delete the row, commit, then remove the photo and its thumbnail at once (R-6, AC-05). A file that cannot be
    removed is logged by photo id and left behind, as remove_report_files does for scans. Refused with
    ReportFinalizedError when the report is finalized, checked under the report's row lock."""
    photo = _locked_photo(db, report, photo_id)
    paths = [Path(photo.file_path), Path(photo.thumbnail_path)]
    size_bytes, server_blurred = photo.size_bytes, photo.server_blurred
    db.delete(photo)
    db.commit()
    _remove_files(paths, photo_id)
    logger.info(
        "Photo removed: photo_id=%s report_id=%s size_bytes=%d server_blurred=%s",
        photo_id, report.id, size_bytes, server_blurred,
    )


def set_caption(db: Session, report: models.Report, photo_id: uuid.UUID, caption: str | None) -> models.ReportPhoto:
    """Trim the caption, refuse it over MAX_CAPTION_LENGTH (InvalidError, 422), scrub it with privacy.scrub_text
    (AC-04) and store it; empty means none. Commits. Refused with ReportFinalizedError (before the length) when the
    report is finalized, checked under the report's row lock."""
    photo = _locked_photo(db, report, photo_id)
    text = (caption or "").strip()
    if len(text) > MAX_CAPTION_LENGTH:
        db.rollback()  # releases the row lock
        raise InvalidError(CAPTION_MESSAGE)
    photo.caption = scrub_text(text).strip() or None
    db.commit()
    return photo


# ---------------------------------------------------------------------------------------------------- download


def _file_part(text: str) -> str:
    """Letters, digits, dot, underscore and hyphen only, so the name is safe in Content-Disposition."""
    return re.sub(r"-{2,}", "-", re.sub(r"[^A-Za-z0-9._-]", "-", text)).strip(".-_")


def download_name(db: Session, photo: models.ReportPhoto) -> str:
    """`<serial>-<report date>-photo-<n>.jpg` (AC-20), n counted from 1 in the report's order (created_at, id).
    A report with no instrument uses `report-<first 8 of the report id>`, one with no date the upload date."""
    report = photo.report
    serial = _file_part(report.instrument.serial_number) if report.instrument is not None else ""
    prefix = serial or f"report-{str(report.id)[:8]}"
    day = report.report_date or photo.created_at.date()
    order = db.scalars(
        select(models.ReportPhoto.id)
        .where(models.ReportPhoto.report_id == report.id)
        .order_by(models.ReportPhoto.created_at, models.ReportPhoto.id)
    ).all()
    n = order.index(photo.id) + 1
    return f"{prefix}-{day.isoformat()}-photo-{n}.jpg"
