"""A face in a photo the camera stored sideways (EXIF orientation 6) is found and blurred after the photo is turned
upright (test review suggestion 9, AC-14). Uses the drawn test face of SL-161 (tests/fixtures/photo_faces/)."""
from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image

from app import models
from app.config import get_settings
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
    import numpy as np

    from app.services import photo_faces as pf

    with Image.open(FACES / "frontal.jpg") as source:
        upright = source.convert("RGB")
    faces_upright = pf.find_faces(upright)
    assert faces_upright  # the test face is found when upright

    photo = add_photo(db_session, report, sideways(upright))

    assert photo.server_blurred is True
    assert (photo.width, photo.height) == upright.size  # stored the right way up
    with Image.open(photo.thumbnail_path) as thumb:
        assert thumb.getexif().get(ORIENTATION) is None
    with Image.open(photo.file_path) as stored:
        assert stored.getexif().get(ORIENTATION) is None
        after = np.asarray(stored.convert("RGB")).astype(int)
    before = np.asarray(upright).astype(int)
    # The face area of the upright photo was replaced: pixelated and blurred, almost no detail left. (A second
    # face check on this copy can still find a faint face in the blurred patch: issue #559, low priority.)
    for box in faces_upright:
        x0, y0, x1, y1 = pf.grow_box(box, upright.width, upright.height)
        inside_before, inside_after = before[y0:y1, x0:x1], after[y0:y1, x0:x1]
        assert np.abs(inside_before - inside_after).mean() > 3
        assert (
            np.abs(np.diff(inside_after, axis=1)).mean()
            < np.abs(np.diff(inside_before, axis=1)).mean() / 2
        )
