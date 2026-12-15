"""A face in a photo the camera stored sideways (EXIF orientation 6) is found and blurred after the photo is turned
upright (test review suggestion 9, AC-14). Uses the drawn test face of SL-161 (tests/fixtures/photo_faces/)."""
from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image

from app import models
from app.config import get_settings
from app.services.photo_faces import detect_and_blur
from app.services.report_photos import add_photo

FACES = Path(__file__).parent / "fixtures" / "photo_faces"
ORIENTATION = 0x0112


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


def sideways(upright: Image.Image) -> bytes:
    """The upright picture stored turned a quarter to the left, with orientation 6 (turn right to show it)."""
    stored = upright.transpose(Image.Transpose.ROTATE_90)
    exif = Image.Exif()
    exif[ORIENTATION] = 6
    out = io.BytesIO()
    stored.save(out, format="JPEG", quality=95, exif=exif)
    return out.getvalue()


def test_a_face_in_a_sideways_photo_is_blurred_after_it_is_turned(db_session, storage, report):
    with Image.open(FACES / "frontal.jpg") as source:
        upright = source.convert("RGB")
    _, faces_upright = detect_and_blur(upright)
    assert faces_upright >= 1  # the test face is found when upright

    photo = add_photo(db_session, report, sideways(upright))

    assert photo.server_blurred is True
    assert (photo.width, photo.height) == upright.size  # stored the right way up
    for path in (photo.file_path, photo.thumbnail_path):
        with Image.open(path) as stored:
            assert stored.getexif().get(ORIENTATION) is None
            _, faces = detect_and_blur(stored.convert("RGB"))
        assert faces == 0, f"a face is still recognisable in {Path(path).name}"


def test_zz_diagnostic_temporary(db_session, storage, report):  # TEMPORARY: removed in the next commit
    from app.services import photo_faces as pf
    from app.services.report_photos import prepare_photo

    with Image.open(FACES / "frontal.jpg") as source:
        upright = source.convert("RGB")
    out = io.BytesIO()
    upright.save(out, format="JPEG", quality=95)
    lines = [f"upright boxes {pf.find_faces(upright)}"]
    for label, data in (
        ("original", (FACES / "frontal.jpg").read_bytes()),
        ("q95", out.getvalue()),
        ("sideways", sideways(upright)),
    ):
        prepared = prepare_photo(data)
        with Image.open(io.BytesIO(prepared.jpeg)) as stored:
            full = stored.convert("RGB")
        with Image.open(io.BytesIO(prepared.thumbnail)) as stored:
            thumb = stored.convert("RGB")
        lines.append(
            f"{label}: blurred={prepared.server_blurred} size={full.size} "
            f"full_boxes={pf.find_faces(full)} thumb_size={thumb.size} thumb_boxes={pf.find_faces(thumb)}"
        )
    raise AssertionError("DIAG " + " || ".join(lines))
