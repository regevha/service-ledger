"""The photo pipeline service (SL-164): checks, metadata, faces, files, removal, captions and the download name.

Generated images only, plus the drawn test faces of SL-161 (tests/fixtures/photo_faces/). Invented serials."""
from __future__ import annotations

import io
import logging
import struct
import uuid
from datetime import date
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy import text as sql_text

from app import models
from app.config import Settings, get_settings
from app.services import report_photos
from app.services.domain_errors import InvalidError, NotFoundError
from app.services.photo_faces import FaceDetectorUnavailable, detect_and_blur
from app.services.report_photos import (
    PhotoCheckFailedError,
    PhotoLimitError,
    PhotoTooLargeError,
    PhotoTotalTooLargeError,
    PhotoTypeError,
    PhotoUnreadableError,
    ReportFinalizedError,
    add_photo,
    download_name,
    remove_photo,
    set_caption,
)
from tests.conftest import TestSessionLocal

FACES = Path(__file__).parent / "fixtures" / "photo_faces"
SOI = b"\xff\xd8"


@pytest.fixture
def storage(monkeypatch, tmp_path):
    root = tmp_path / "attachments"
    monkeypatch.setattr(get_settings(), "attachment_storage_dir", str(root))
    return root


@pytest.fixture
def report(db_session):
    report = models.Report(status=models.ReportStatus.draft, extracted_fields={})
    db_session.add(report)
    db_session.commit()
    return report


def stored_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file()) if root.exists() else []


def photo_rows(db) -> list[models.ReportPhoto]:
    db.expire_all()
    return list(db.scalars(select(models.ReportPhoto)).all())


def picture(size=(400, 300), fmt="JPEG", mode="RGB", **save) -> bytes:
    """A plain picture with a gradient, no face."""
    image = Image.new(mode, size)
    image.putdata([((x * 255) // size[0], (y * 255) // size[1], 120) + ((200,) if mode == "RGBA" else ())
                   for y in range(size[1]) for x in range(size[0])])
    out = io.BytesIO()
    image.save(out, format=fmt, **save)
    return out.getvalue()


def _ifd(entries: list[tuple[int, int, int, bytes]], start: int, next_ifd: int) -> tuple[bytes, bytes]:
    """One little-endian TIFF IFD at offset `start`: (directory, data area right after it)."""
    head = 2 + 12 * len(entries) + 4
    directory, data = struct.pack("<H", len(entries)), b""
    for tag, kind, count, value in sorted(entries):
        if len(value) <= 4:
            directory += struct.pack("<HHI", tag, kind, count) + value.ljust(4, b"\0")
        else:
            directory += struct.pack("<HHII", tag, kind, count, start + head + len(data))
            data += value + (b"\0" if len(value) % 2 else b"")
    return directory + struct.pack("<I", next_ifd), data


def exif_with_everything(thumbnail: bytes) -> bytes:
    """EXIF holding a camera model, a time taken, an owner, a software tag, GPS and an embedded thumbnail (IFD1)."""
    ascii_ = lambda s: (2, len(s) + 1, s.encode() + b"\0")  # noqa: E731
    rational3 = (5, 3, b"".join(struct.pack("<II", n, 1) for n in (32, 5, 7)))
    ifd0_entries = [(0x0110, *ascii_("PhoneModelX")), (0x0131, *ascii_("CameraAppY")),
                    (0x0132, *ascii_("2026:12:13 09:41:00")), (0x013B, *ascii_("OwnerZ")),
                    (0x8825, 4, 1, b"\0\0\0\0")]
    # Lay the IFDs out one after another: IFD0, GPS, IFD1, thumbnail.
    size0 = len(b"".join(_ifd(ifd0_entries, 8, 0)))
    gps_at = 8 + size0
    gps_dir, gps_data = _ifd([(0x0001, *ascii_("N")), (0x0002, *rational3)], gps_at, 0)
    ifd1_at = gps_at + len(gps_dir) + len(gps_data)
    thumb_at = ifd1_at + 2 + 12 * 2 + 4
    ifd1_dir, _ = _ifd([(0x0201, 4, 1, struct.pack("<I", thumb_at)), (0x0202, 4, 1, struct.pack("<I", len(thumbnail)))],
                       ifd1_at, 0)
    ifd0_entries[-1] = (0x8825, 4, 1, struct.pack("<I", gps_at))
    ifd0_dir, ifd0_data = _ifd(ifd0_entries, 8, ifd1_at)
    tiff = b"II*\0" + struct.pack("<I", 8) + ifd0_dir + ifd0_data + gps_dir + gps_data + ifd1_dir + thumbnail
    return b"Exif\0\0" + tiff


def jpeg_segments(data: bytes) -> list[int]:
    """The marker bytes of the segments before the image data (APPn, COM, DQT, ...)."""
    markers, i = [], 2
    while i < len(data) and data[i] == 0xFF:
        marker = data[i + 1]
        markers.append(marker)
        if marker == 0xDA:  # start of scan: image data follows
            break
        i += 2 + struct.unpack(">H", data[i + 2 : i + 4])[0]
    return markers


# ---------------------------------------------------------------------------------------------------- types


def test_gif_is_refused_and_nothing_is_written(db_session, storage, report):
    with pytest.raises(PhotoTypeError, match="Only JPEG, PNG and WebP"):
        add_photo(db_session, report, picture(fmt="GIF"))
    assert stored_files(storage) == [] and photo_rows(db_session) == []


@pytest.mark.parametrize("data", [b"%PDF-1.7\n%junk", b"<html><body>x</body></html>", b"not an image at all"])
def test_other_types_are_refused_by_their_bytes(db_session, storage, report, data):
    with pytest.raises(PhotoTypeError):
        add_photo(db_session, report, data)
    assert stored_files(storage) == []


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_jpeg_png_and_webp_are_stored_as_jpeg(db_session, storage, report, fmt):
    photo = add_photo(db_session, report, picture(fmt=fmt))
    with Image.open(photo.file_path) as stored:
        assert stored.format == "JPEG" and stored.size == (400, 300)
    assert (photo.width, photo.height) == (400, 300)


def test_a_transparent_png_gets_a_white_background(db_session, storage, report):
    photo = add_photo(db_session, report, picture(fmt="PNG", mode="RGBA"))
    with Image.open(photo.file_path) as stored:
        assert stored.mode == "RGB"


# ---------------------------------------------------------------------------------------------------- size


def test_a_photo_over_the_upload_limit_is_refused(db_session, storage, report, monkeypatch):
    data = picture()
    monkeypatch.setattr(get_settings(), "max_image_upload_bytes", len(data) - 1)
    with pytest.raises(PhotoTooLargeError, match="over 5 MB"):
        add_photo(db_session, report, data)
    assert stored_files(storage) == []


def test_a_photo_over_the_pixel_ceiling_is_refused(db_session, storage, report, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_image_pixels_total", 400 * 300 - 1)
    with pytest.raises(PhotoUnreadableError, match="400 x 300 pixels"):
        add_photo(db_session, report, picture())
    assert stored_files(storage) == []


def test_photos_have_their_own_lower_pixel_ceiling(db_session, storage, report, monkeypatch):
    """Code review finding 1: a PNG or WebP decodes at full size, so photos stop at 25 MP by default, well under
    the 100 MP ceiling for report scans. The lower of the two applies."""
    defaults = Settings()
    assert defaults.report_photos_max_pixels == 25_000_000 < defaults.max_image_pixels_total
    monkeypatch.setattr(get_settings(), "report_photos_max_pixels", 400 * 300 - 1)
    with pytest.raises(PhotoUnreadableError, match=r"400 x 300 pixels.*over 119,999 pixels"):
        add_photo(db_session, report, picture(size=(400, 300), fmt="PNG"))
    assert stored_files(storage) == []


def test_the_photo_pixel_ceiling_must_be_positive():
    with pytest.raises(ValueError, match="REPORT_PHOTOS_MAX_PIXELS"):
        Settings(report_photos_max_pixels=0)


def test_a_broken_photo_cannot_be_read(db_session, storage, report):
    with pytest.raises(PhotoUnreadableError, match="could not be read"):
        add_photo(db_session, report, b"\xff\xd8\xff\xe0" + b"\x00" * 200)
    truncated = picture()[:600]
    with pytest.raises(PhotoUnreadableError):
        add_photo(db_session, report, truncated)
    assert stored_files(storage) == []


def test_a_large_photo_is_shrunk_to_2000_px(db_session, storage, report):
    photo = add_photo(db_session, report, picture(size=(3000, 1500), fmt="PNG"))
    assert (photo.width, photo.height) == (2000, 1000)
    with Image.open(photo.file_path) as stored:
        assert stored.size == (2000, 1000)


def test_a_large_rotated_photo_is_shrunk_then_turned(db_session, storage, report):
    # Shrinking now comes before the EXIF turn: the result must still be upright and at most 2000 px.
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 degrees clockwise to view
    photo = add_photo(db_session, report, picture(size=(3000, 1500), exif=exif.tobytes()))
    assert (photo.width, photo.height) == (1000, 2000)
    with Image.open(photo.file_path) as stored:
        assert stored.size == (1000, 2000)
        assert stored.getexif().get(0x0112) is None


def test_a_large_palette_png_with_transparency_is_shrunk_on_white(db_session, storage, report):
    image = Image.new("P", (3000, 1500), 0)
    image.putpalette([0, 0, 0, 200, 30, 30] + [0] * 762)
    image.paste(1, (0, 0, 3000, 750))  # top half red, bottom half the transparent colour
    out = io.BytesIO()
    image.save(out, format="PNG", transparency=0)
    photo = add_photo(db_session, report, out.getvalue())
    assert (photo.width, photo.height) == (2000, 1000)
    with Image.open(photo.file_path) as stored:
        top, bottom = stored.getpixel((1000, 200)), stored.getpixel((1000, 800))
    assert top[0] > 150 and top[1] < 80  # red stays red
    assert min(bottom) > 240  # transparent parts become white


def test_a_small_photo_is_not_refused_as_a_report_scan_would_be(db_session, storage, report):
    # The minimum size of image_size.py is for report scans; a photo may be small.
    photo = add_photo(db_session, report, picture(size=(200, 120)))
    assert (photo.width, photo.height) == (200, 120)


# ---------------------------------------------------------------------------------------------------- metadata


def test_metadata_is_gone(db_session, storage, report):
    """AC-19: no GPS, camera model, time taken, owner or software tag, no embedded thumbnail, ICC or comment."""
    embedded = picture(size=(160, 120))
    image = Image.open(io.BytesIO(picture(size=(400, 300))))
    out = io.BytesIO()
    image.save(out, format="JPEG", exif=exif_with_everything(embedded), icc_profile=b"\0" * 128,
               comment=b"taken by someone")
    original = out.getvalue()
    # The input really carries all of it, so the checks below can fail.
    with Image.open(io.BytesIO(original)) as check:
        exif = check.getexif()
        assert exif[0x0110] == "PhoneModelX" and exif[0x0132].startswith("2026") and exif[0x013B] == "OwnerZ"
        assert exif.get_ifd(0x8825)[1] == "N"
        assert "icc_profile" in check.info and "comment" in check.info
    assert original.count(SOI) >= 2 and b"PhoneModelX" in original

    photo = add_photo(db_session, report, original)
    for path in (photo.file_path, photo.thumbnail_path):
        stored = Path(path).read_bytes()
        assert stored.count(SOI) == 1  # no embedded thumbnail
        assert all(marker not in jpeg_segments(stored) for marker in (0xE1, 0xE2, 0xFE))  # no EXIF/XMP, ICC, comment
        for text in (b"PhoneModelX", b"CameraAppY", b"OwnerZ", b"2026:12:13", b"Exif", b"taken by"):
            assert text not in stored
        with Image.open(path) as reopened:
            assert len(reopened.getexif()) == 0
            assert not {"exif", "icc_profile", "comment", "xmp"} & set(reopened.info)


def test_the_exif_orientation_is_applied_then_dropped(db_session, storage, report):
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 degrees clockwise to view
    data = picture(size=(400, 300), exif=exif.tobytes())
    photo = add_photo(db_session, report, data)
    with Image.open(photo.file_path) as stored:
        assert stored.size == (300, 400)
        assert stored.getexif().get(0x0112) is None


# ---------------------------------------------------------------------------------------------------- faces


def test_a_face_is_blurred_and_server_blurred_is_set(db_session, storage, report):
    photo = add_photo(db_session, report, (FACES / "frontal.jpg").read_bytes())
    assert photo.server_blurred is True
    for path in (photo.file_path, photo.thumbnail_path):
        with Image.open(path) as stored:
            _, faces = detect_and_blur(stored.convert("RGB"))
        assert faces == 0, f"a face is still recognisable in {Path(path).name}"


def test_a_photo_with_no_face_is_stored_unblurred(db_session, storage, report):
    photo = add_photo(db_session, report, (FACES / "no_face.jpg").read_bytes())
    assert photo.server_blurred is False


@pytest.mark.parametrize("error", [FaceDetectorUnavailable("model missing"), RuntimeError("native"), MemoryError()])
def test_any_face_check_failure_refuses_the_upload_and_writes_nothing(db_session, storage, report, monkeypatch, error):
    def broken(_image):
        raise error

    monkeypatch.setattr(report_photos, "detect_and_blur", broken)
    with pytest.raises(PhotoCheckFailedError, match="Nothing was saved"):
        add_photo(db_session, report, picture())
    assert stored_files(storage) == [] and photo_rows(db_session) == []


def test_nothing_is_written_before_the_face_check(db_session, storage, report, monkeypatch):
    """R-1: when the face check runs, the storage root holds nothing for the report yet."""
    seen = []

    def spy(image):
        seen.append(stored_files(storage))
        return detect_and_blur(image)

    monkeypatch.setattr(report_photos, "detect_and_blur", spy)
    add_photo(db_session, report, picture())
    assert seen == [[]]


# ---------------------------------------------------------------------------------------------------- files


def test_files_are_under_the_report_photos_folder(db_session, storage, report):
    photo = add_photo(db_session, report, picture(size=(1000, 500)))
    folder = storage / str(report.id) / "photos"
    assert stored_files(storage) == sorted([folder / f"{photo.id}.jpg", folder / f"{photo.id}.thumb.jpg"])
    assert photo.stored_path == f"{report.id}/photos/{photo.id}.jpg"
    assert photo.stored_thumbnail_path == f"{report.id}/photos/{photo.id}.thumb.jpg"
    assert photo.size_bytes == (folder / f"{photo.id}.jpg").stat().st_size
    with Image.open(photo.thumbnail_path) as thumb:
        assert thumb.size == (320, 160)


def test_a_failed_write_leaves_no_file_and_no_row(db_session, storage, report, monkeypatch):
    original = Path.write_bytes

    def write_bytes(self, data):
        if self.name.endswith(".thumb.jpg"):
            raise OSError(28, "No space left on device")
        return original(self, data)

    monkeypatch.setattr(Path, "write_bytes", write_bytes)
    with pytest.raises(OSError):
        add_photo(db_session, report, picture())
    assert stored_files(storage) == [] and photo_rows(db_session) == []


def test_a_failed_commit_removes_both_files(db_session, storage, report, monkeypatch):
    def failing_commit():
        raise RuntimeError("database went away")

    monkeypatch.setattr(db_session, "commit", failing_commit)
    with pytest.raises(RuntimeError):
        add_photo(db_session, report, picture())
    monkeypatch.undo()
    assert stored_files(storage) == [] and photo_rows(db_session) == []


# ---------------------------------------------------------------------------------------------------- count


def _fill(db, report, n, size_bytes=10):
    for _ in range(n):
        name = uuid.uuid4()
        db.add(models.ReportPhoto(report_id=report.id, width=10, height=10, size_bytes=size_bytes,
                                  stored_path=f"{report.id}/photos/{name}.jpg",
                                  stored_thumbnail_path=f"{report.id}/photos/{name}.thumb.jpg"))
    db.commit()


def test_an_eleventh_photo_is_refused(db_session, storage, report):
    _fill(db_session, report, 9)
    add_photo(db_session, report, picture())
    with pytest.raises(PhotoLimitError, match="already has 10 photos"):
        add_photo(db_session, report, picture())
    assert len(photo_rows(db_session)) == 10 and len(stored_files(storage)) == 2


def test_the_limit_is_checked_before_the_photo_itself(db_session, storage, report):
    _fill(db_session, report, 10)
    with pytest.raises(PhotoLimitError):
        add_photo(db_session, report, b"GIF89a not even a photo")


def test_the_count_is_checked_again_under_the_lock(db_session, storage, report, monkeypatch):
    """A photo committed by another request while this one was being processed fills the tenth place."""
    _fill(db_session, report, 9)
    prepare = report_photos.prepare_photo

    def prepare_while_another_upload_commits(data):
        prepared = prepare(data)
        other = TestSessionLocal()
        try:
            _fill(other, report, 1)
        finally:
            other.close()
        return prepared

    monkeypatch.setattr(report_photos, "prepare_photo", prepare_while_another_upload_commits)
    with pytest.raises(PhotoLimitError):
        add_photo(db_session, report, picture())
    db_session.rollback()
    assert stored_files(storage) == [] and len(photo_rows(db_session)) == 10


def test_the_count_takes_a_row_lock_on_the_report(db_session, storage, report, monkeypatch):
    statements = []
    real_scalar = db_session.scalar

    def recording_scalar(statement, *args, **kwargs):
        statements.append(str(statement.compile(dialect=db_session.bind.dialect)))
        return real_scalar(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "scalar", recording_scalar)
    add_photo(db_session, report, picture())
    locks = [i for i, s in enumerate(statements) if "FROM reports" in s and "FOR UPDATE" in s]
    counts = [i for i, s in enumerate(statements) if "count(*)" in s and "report_photos" in s]
    assert locks and counts[-1] > locks[0]


# ---------------------------------------------------------------------------------------------------- finalized

FINALIZED = "This report is finalized. Press Edit to reopen it before changing its photos."


def _set_status(db, report, status):
    db.get(models.Report, report.id).status = status
    db.commit()


def test_a_finalized_report_is_refused_before_the_photo_is_processed(db_session, storage, report, monkeypatch):
    """Issue #504, AC-02: nothing changes a finalized report's photos; the photo itself is never looked at."""
    _set_status(db_session, report, models.ReportStatus.finalized)
    monkeypatch.setattr(report_photos, "prepare_photo", lambda data: pytest.fail("the photo was processed"))
    with pytest.raises(ReportFinalizedError) as refused:
        add_photo(db_session, report, b"GIF89a not even a photo")
    assert str(refused.value) == FINALIZED
    assert stored_files(storage) == [] and photo_rows(db_session) == []


def test_finalized_is_refused_before_the_photo_limit(db_session, storage, report):
    _fill(db_session, report, 10)
    _set_status(db_session, report, models.ReportStatus.finalized)
    with pytest.raises(ReportFinalizedError):
        add_photo(db_session, report, picture())


@pytest.mark.parametrize("status", [models.ReportStatus.draft, models.ReportStatus.extracted, models.ReportStatus.in_review])
def test_a_report_that_is_not_finalized_takes_photos(db_session, storage, report, status):
    _set_status(db_session, report, status)
    add_photo(db_session, report, picture())
    assert len(photo_rows(db_session)) == 1
    db_session.expire_all()
    assert db_session.get(models.Report, report.id).status == status  # AC-02: a photo never changes the status


def test_a_report_finalized_while_the_photo_was_processed_is_refused(db_session, storage, report, monkeypatch):
    """The status is read again under the row lock taken before the write: a finalize committed by another request
    while this photo went through the pipeline refuses it, and nothing is written."""
    prepare = report_photos.prepare_photo

    def prepare_while_another_request_finalizes(data):
        prepared = prepare(data)
        other = TestSessionLocal()
        try:
            _set_status(other, report, models.ReportStatus.finalized)
        finally:
            other.close()
        return prepared

    monkeypatch.setattr(report_photos, "prepare_photo", prepare_while_another_request_finalizes)
    with pytest.raises(ReportFinalizedError, match="Press Edit to reopen it"):
        add_photo(db_session, report, picture())
    assert stored_files(storage) == [] and photo_rows(db_session) == []
    # The refusal rolled back, so the row lock is released: another session can change the report at once.
    other = TestSessionLocal()
    try:
        other.execute(sql_text("SET lock_timeout = '2s'"))
        _set_status(other, report, models.ReportStatus.in_review)
    finally:
        other.close()


def test_finalized_is_checked_before_the_limit_under_the_lock(db_session, storage, report, monkeypatch):
    _fill(db_session, report, 9)
    prepare = report_photos.prepare_photo

    def prepare_while_another_request_fills_and_finalizes(data):
        prepared = prepare(data)
        other = TestSessionLocal()
        try:
            _fill(other, report, 1)
            _set_status(other, report, models.ReportStatus.finalized)
        finally:
            other.close()
        return prepared

    monkeypatch.setattr(report_photos, "prepare_photo", prepare_while_another_request_fills_and_finalizes)
    with pytest.raises(ReportFinalizedError):
        add_photo(db_session, report, picture())
    assert stored_files(storage) == [] and len(photo_rows(db_session)) == 10


def test_the_status_is_read_under_the_row_lock(db_session, storage, report, monkeypatch):
    statements = []
    real_scalar = db_session.scalar

    def recording_scalar(statement, *args, **kwargs):
        statements.append(str(statement.compile(dialect=db_session.bind.dialect)))
        return real_scalar(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "scalar", recording_scalar)
    add_photo(db_session, report, picture())
    assert any("reports.status" in s and "FOR UPDATE" in s for s in statements)


def _finalize_elsewhere(report):
    """Another request finalizes the report and commits, as if after this request's fast route check."""
    other = TestSessionLocal()
    try:
        _set_status(other, report, models.ReportStatus.finalized)
    finally:
        other.close()


def _lock_is_free(report):
    """Another session can change the report at once: the refusal rolled back and released the row lock."""
    other = TestSessionLocal()
    try:
        other.execute(sql_text("SET lock_timeout = '2s'"))
        _set_status(other, report, models.ReportStatus.in_review)
    finally:
        other.close()


def test_a_caption_change_is_refused_when_the_report_was_finalized_after_the_route_check(
    db_session, storage, report, monkeypatch
):
    """Issue #517: set_caption reads the status under the report's row lock, so a finalize committed after the
    route's fast check (the route still saw the report open) refuses the change, and nothing is stored."""
    photo = add_photo(db_session, report, picture())
    set_caption(db_session, report, photo.id, "Filter housing")
    statements = []
    real_scalar = db_session.scalar

    def recording_scalar(statement, *args, **kwargs):
        statements.append(str(statement.compile(dialect=db_session.bind.dialect)))
        return real_scalar(statement, *args, **kwargs)

    _finalize_elsewhere(report)
    monkeypatch.setattr(db_session, "scalar", recording_scalar)
    with pytest.raises(ReportFinalizedError) as refused:
        set_caption(db_session, report, photo.id, "Pump cover")
    assert str(refused.value) == FINALIZED
    assert any("reports.status" in s and "FOR UPDATE" in s for s in statements)
    assert [p.caption for p in photo_rows(db_session)] == ["Filter housing"]
    _lock_is_free(report)


def test_a_delete_is_refused_when_the_report_was_finalized_after_the_route_check(
    db_session, storage, report, monkeypatch
):
    """Issue #517: remove_photo reads the status under the report's row lock, like add_photo; the row and both
    files stay."""
    photo = add_photo(db_session, report, picture())
    photo_id, files = photo.id, [Path(photo.file_path), Path(photo.thumbnail_path)]
    statements = []
    real_scalar = db_session.scalar

    def recording_scalar(statement, *args, **kwargs):
        statements.append(str(statement.compile(dialect=db_session.bind.dialect)))
        return real_scalar(statement, *args, **kwargs)

    _finalize_elsewhere(report)
    monkeypatch.setattr(db_session, "scalar", recording_scalar)
    with pytest.raises(ReportFinalizedError, match="Press Edit to reopen it"):
        remove_photo(db_session, report, photo_id)
    assert any("reports.status" in s and "FOR UPDATE" in s for s in statements)
    assert [p.id for p in photo_rows(db_session)] == [photo_id]
    assert all(path.exists() for path in files)
    _lock_is_free(report)


def test_under_the_lock_a_missing_photo_comes_before_finalized(db_session, storage, report):
    """The order of API.md holds under the lock too: photo not found (404), then finalized (409)."""
    _set_status(db_session, report, models.ReportStatus.finalized)
    with pytest.raises(NotFoundError, match="Photo not found"):
        set_caption(db_session, report, uuid.uuid4(), "x")
    with pytest.raises(NotFoundError, match="Photo not found"):
        remove_photo(db_session, report, uuid.uuid4())
    _lock_is_free(report)


def test_a_photo_deleted_by_another_request_is_not_found_under_the_lock(db_session, storage, report):
    """The photo is read again once the lock is held, not taken from the session's cache: a delete committed by
    another request in between answers 404 instead of a second delete or a caption on a gone row."""
    photo = add_photo(db_session, report, picture())
    photo_id = photo.id
    assert db_session.get(models.ReportPhoto, photo_id) is not None  # cached in this session
    other = TestSessionLocal()
    try:
        remove_photo(other, other.get(models.Report, report.id), photo_id)
    finally:
        other.close()
    with pytest.raises(NotFoundError, match="Photo not found"):
        set_caption(db_session, report, photo_id, "x")
    with pytest.raises(NotFoundError, match="Photo not found"):
        remove_photo(db_session, report, photo_id)


def test_a_refused_caption_length_releases_the_lock(db_session, storage, report):
    photo = add_photo(db_session, report, picture())
    with pytest.raises(InvalidError):
        set_caption(db_session, report, photo.id, "a" * 201)
    _lock_is_free(report)


# ---------------------------------------------------------------------------------------------------- total


def _stored_size(data: bytes) -> int:
    """The size the photo will have once stored (the pipeline is deterministic)."""
    return len(report_photos.prepare_photo(data).jpeg)


def test_a_photo_over_the_report_total_is_refused_and_nothing_is_written(db_session, storage, report, monkeypatch):
    data = picture()
    new = _stored_size(data)
    monkeypatch.setattr(get_settings(), "report_photos_max_total_bytes", 10 * 1024 * 1024)
    _fill(db_session, report, 1, size_bytes=10 * 1024 * 1024 - new + 1)  # stored + new = the cap + 1 byte
    with pytest.raises(PhotoTotalTooLargeError) as refused:
        add_photo(db_session, report, data)
    assert str(refused.value) == "This photo would take the report over 10 MB of photos."
    assert stored_files(storage) == [] and len(photo_rows(db_session)) == 1


def test_a_photo_that_reaches_the_report_total_exactly_is_taken(db_session, storage, report, monkeypatch):
    data = picture()
    new = _stored_size(data)
    monkeypatch.setattr(get_settings(), "report_photos_max_total_bytes", 3 * new)
    _fill(db_session, report, 2, size_bytes=new)
    photo = add_photo(db_session, report, data)
    assert photo.size_bytes == new
    assert len(photo_rows(db_session)) == 3 and len(stored_files(storage)) == 2
    with pytest.raises(PhotoTotalTooLargeError):
        add_photo(db_session, report, data)
    assert len(photo_rows(db_session)) == 3 and len(stored_files(storage)) == 2


def test_the_total_counts_photos_committed_while_this_one_was_processed(db_session, storage, report, monkeypatch):
    data = picture()
    new = _stored_size(data)
    monkeypatch.setattr(get_settings(), "report_photos_max_total_bytes", 2 * new)
    _fill(db_session, report, 1, size_bytes=new)
    prepare = report_photos.prepare_photo

    def prepare_while_another_upload_commits(raw):
        prepared = prepare(raw)
        other = TestSessionLocal()
        try:
            _fill(other, report, 1, size_bytes=1)
        finally:
            other.close()
        return prepared

    monkeypatch.setattr(report_photos, "prepare_photo", prepare_while_another_upload_commits)
    with pytest.raises(PhotoTotalTooLargeError):
        add_photo(db_session, report, data)
    assert stored_files(storage) == [] and len(photo_rows(db_session)) == 2


def test_the_photo_limit_refuses_before_the_total(db_session, storage, report, monkeypatch):
    monkeypatch.setattr(get_settings(), "report_photos_max_total_bytes", 1000)
    _fill(db_session, report, 10, size_bytes=1000)
    with pytest.raises(PhotoLimitError):
        add_photo(db_session, report, picture())


def test_the_photo_limit_refuses_before_the_total_under_the_lock(db_session, storage, report, monkeypatch):
    data = picture()
    monkeypatch.setattr(get_settings(), "report_photos_max_total_bytes", 1000)
    _fill(db_session, report, 9, size_bytes=100)
    prepare = report_photos.prepare_photo

    def prepare_while_another_upload_commits(raw):
        prepared = prepare(raw)
        other = TestSessionLocal()
        try:
            _fill(other, report, 1, size_bytes=900)
        finally:
            other.close()
        return prepared

    monkeypatch.setattr(report_photos, "prepare_photo", prepare_while_another_upload_commits)
    with pytest.raises(PhotoLimitError):
        add_photo(db_session, report, data)
    assert stored_files(storage) == [] and len(photo_rows(db_session)) == 10


@pytest.mark.parametrize(
    ("max_total", "shown"),
    [(10 * 1024 * 1024, 10), (15 * 1024 * 1024 + 400 * 1024, 15), (15 * 1024 * 1024 + 600 * 1024, 16),
     (12_000_000, 11), (100_000, 1)],
)
def test_the_total_message_shows_whole_mb(max_total, shown):
    assert report_photos.total_too_large_message(max_total) == (
        f"This photo would take the report over {shown} MB of photos."
    )


def test_an_odd_total_setting_is_shown_rounded_in_the_refusal(db_session, storage, report, monkeypatch):
    monkeypatch.setattr(get_settings(), "report_photos_max_total_bytes", 12_000_000)
    _fill(db_session, report, 1, size_bytes=12_000_000)
    with pytest.raises(PhotoTotalTooLargeError, match=r"^This photo would take the report over 11 MB of photos\.$"):
        add_photo(db_session, report, picture())


def test_the_total_setting_is_read_from_the_environment(monkeypatch):
    assert Settings(_env_file=None).report_photos_max_total_bytes == 10 * 1024 * 1024
    monkeypatch.setenv("REPORT_PHOTOS_MAX_TOTAL_BYTES", "2097152")
    assert Settings(_env_file=None).report_photos_max_total_bytes == 2 * 1024 * 1024


@pytest.mark.parametrize("value", ["0", "-1"])
def test_the_total_setting_must_be_positive(monkeypatch, value):
    monkeypatch.setenv("REPORT_PHOTOS_MAX_TOTAL_BYTES", value)
    with pytest.raises(ValueError, match="REPORT_PHOTOS_MAX_TOTAL_BYTES must be positive"):
        Settings(_env_file=None)


# ---------------------------------------------------------------------------------------------------- removal


def test_remove_deletes_the_row_and_both_files(db_session, storage, report):
    keep = add_photo(db_session, report, picture())
    gone = add_photo(db_session, report, picture())
    gone_id, gone_files = gone.id, [Path(gone.file_path), Path(gone.thumbnail_path)]
    remove_photo(db_session, report, gone_id)
    assert not any(path.exists() for path in gone_files)
    assert [p.id for p in photo_rows(db_session)] == [keep.id]
    assert Path(keep.file_path).exists() and Path(keep.thumbnail_path).exists()


def test_a_photo_of_another_report_is_not_found(db_session, storage, report):
    other = models.Report(status=models.ReportStatus.draft, extracted_fields={})
    db_session.add(other)
    db_session.commit()
    photo = add_photo(db_session, other, picture())
    with pytest.raises(NotFoundError, match="Photo not found"):
        remove_photo(db_session, report, photo.id)
    with pytest.raises(NotFoundError):
        set_caption(db_session, report, photo.id, "x")
    with pytest.raises(NotFoundError):
        remove_photo(db_session, report, uuid.uuid4())
    assert Path(photo.file_path).exists()


def test_a_file_that_cannot_be_removed_is_logged_by_photo_id(db_session, storage, report, monkeypatch, caplog):
    photo = add_photo(db_session, report, picture())
    photo_id = photo.id

    def unlink(self, missing_ok=False):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(Path, "unlink", unlink)
    with caplog.at_level(logging.WARNING, logger="app.services.report_photos"):
        remove_photo(db_session, report, photo_id)
    assert photo_rows(db_session) == []
    assert str(photo_id) in caplog.text and "could not remove" in caplog.text


def test_deleting_the_report_removes_its_photos_folder(client, storage):
    """AC-28: DELETE /reports/{id} removes the photo rows and the whole <report id>/photos/ folder."""
    db = TestSessionLocal()
    try:
        report = models.Report(status=models.ReportStatus.draft, extracted_fields={})
        db.add(report)
        db.commit()
        report_id = report.id
        add_photo(db, report, picture())
        add_photo(db, report, picture())
    finally:
        db.close()
    folder = storage / str(report_id) / "photos"
    assert len(stored_files(folder)) == 4
    assert client.delete(f"/reports/{report_id}").status_code == 204
    assert not (storage / str(report_id)).exists()
    db = TestSessionLocal()
    try:
        assert photo_rows(db) == []
    finally:
        db.close()


# ---------------------------------------------------------------------------------------------------- captions


def test_a_caption_is_trimmed_and_scrubbed(db_session, storage, report):
    photo = add_photo(db_session, report, picture())
    set_caption(db_session, report, photo.id, "  Leak at the pump, ask tech@example.org or 052-123-4567  ")
    db_session.expire_all()
    caption = db_session.get(models.ReportPhoto, photo.id).caption
    assert caption.startswith("Leak at the pump")
    assert "example.org" not in caption and "123-4567" not in caption
    assert caption == caption.strip()


@pytest.mark.parametrize("empty", [None, "", "   "])
def test_an_empty_caption_means_none(db_session, storage, report, empty):
    photo = add_photo(db_session, report, picture())
    set_caption(db_session, report, photo.id, "Filter housing")
    assert set_caption(db_session, report, photo.id, empty).caption is None


def test_a_caption_over_200_characters_is_refused(db_session, storage, report):
    photo = add_photo(db_session, report, picture())
    assert set_caption(db_session, report, photo.id, "  " + "a" * 200 + "  ").caption == "a" * 200
    with pytest.raises(InvalidError, match="at most 200"):
        set_caption(db_session, report, photo.id, "a" * 201)


def test_logs_hold_ids_and_sizes_only(db_session, storage, report, caplog):
    """AC-30: never the caption or the bytes."""
    with caplog.at_level(logging.DEBUG):
        photo = add_photo(db_session, report, (FACES / "frontal.jpg").read_bytes())
        set_caption(db_session, report, photo.id, "Secret caption words")
        remove_photo(db_session, report, photo.id)
    lines = [r.getMessage() for r in caplog.records if r.name == "app.services.report_photos"]
    assert len(lines) == 2
    assert all(str(photo.id) in line and str(report.id) in line and "size_bytes=" in line for line in lines)
    assert "server_blurred=True" in lines[0]
    assert "Secret" not in caplog.text and "frontal" not in caplog.text and "photos/" not in caplog.text


# ---------------------------------------------------------------------------------------------------- download name


def test_download_name_uses_the_serial_the_date_and_the_place(db_session, storage):
    instrument = models.Instrument(name="Demo flow unit", model="LSRFortessa", serial_number="Z0000/0199 B")
    report = models.Report(status=models.ReportStatus.draft, extracted_fields={}, instrument=instrument,
                           report_date=date(2026, 12, 13))
    db_session.add(report)
    db_session.commit()
    first = add_photo(db_session, report, picture())
    second = add_photo(db_session, report, picture())
    assert download_name(db_session, first) == "Z0000-0199-B-2026-12-13-photo-1.jpg"
    assert download_name(db_session, second) == "Z0000-0199-B-2026-12-13-photo-2.jpg"


def test_download_name_without_instrument_or_date(db_session, storage, report):
    photo = add_photo(db_session, report, picture())
    uploaded = photo.created_at.date().isoformat()
    assert download_name(db_session, photo) == f"report-{str(report.id)[:8]}-{uploaded}-photo-1.jpg"
