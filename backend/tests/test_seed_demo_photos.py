"""The demo photo seed (SL-167, AC-32): drawn photos on the demo reports, through the real photo pipeline."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest
from sqlalchemy import select

from app import models, seed_demo_photos, seed_demo_reports
from app.config import get_settings
from app.services import report_photos
from app.services.report_photos import MAX_PHOTOS_PER_REPORT

EXPECTED = Counter(
    {seed_demo_photos.ARIA: 2, seed_demo_photos.FORTESSA: 1, seed_demo_photos.S8: 1}
)


@pytest.fixture
def storage(monkeypatch, tmp_path):
    root = tmp_path / "attachments"
    monkeypatch.setattr(get_settings(), "attachment_storage_dir", str(root))
    monkeypatch.setattr(seed_demo_reports.settings, "attachment_storage_dir", str(root))
    return root


@pytest.fixture
def demo_reports(seeded, storage):
    reports = seed_demo_reports.seed(seeded)
    assert len(reports) == 3
    return reports


def labels(db) -> dict:
    """Report id -> the label of the demo report it is, found the way the photo seed finds it."""
    return {seed_demo_photos.demo_report(db, label).id: label for label in EXPECTED}


def photos(db) -> list[models.ReportPhoto]:
    db.expire_all()
    return list(db.scalars(select(models.ReportPhoto)).all())


def test_photos_go_on_the_demo_reports(seeded, demo_reports):
    result = seed_demo_photos.seed(seeded)

    assert len(result.added) == 4 and result.already_there == 0 and result.skipped == []
    rows = photos(seeded)
    label_of = labels(seeded)
    assert len(label_of) == 3
    by_report = Counter(label_of[row.report_id] for row in rows)
    assert by_report == EXPECTED
    expected_captions = {(p.report_label, p.caption) for p in seed_demo_photos.DEMO_PHOTOS}
    assert {(label_of[row.report_id], row.caption) for row in rows} == expected_captions


def test_second_run_adds_nothing(seeded, demo_reports, storage):
    seed_demo_photos.seed(seeded)
    files_before = sorted(p for p in storage.rglob("*") if p.is_file())

    again = seed_demo_photos.seed(seeded)

    assert again.added == [] and again.already_there == 4 and again.skipped == []
    assert len(photos(seeded)) == 4
    assert sorted(p for p in storage.rglob("*") if p.is_file()) == files_before


def test_files_are_stored_under_the_report(seeded, demo_reports, storage):
    seed_demo_photos.seed(seeded)

    for row in photos(seeded):
        for path in (Path(row.file_path), Path(row.thumbnail_path)):
            assert path.is_file() and path.stat().st_size > 0
            assert path.parent == storage / str(row.report_id) / "photos"
        assert Path(row.file_path).read_bytes()[:2] == b"\xff\xd8"  # stored as JPEG by the pipeline
        assert Path(row.file_path).stat().st_size == row.size_bytes


def test_no_face_is_found(seeded, demo_reports):
    seed_demo_photos.seed(seeded)

    assert [row.server_blurred for row in photos(seeded)] == [False] * 4


def test_sizes_stay_within_the_limits(seeded, demo_reports):
    settings = get_settings()
    for spec in seed_demo_photos.DEMO_PHOTOS:
        assert len(seed_demo_photos.png_bytes(spec.draw())) <= settings.max_image_upload_bytes

    seed_demo_photos.seed(seeded)

    rows = photos(seeded)
    for report_id in {row.report_id for row in rows}:
        own = [row for row in rows if row.report_id == report_id]
        assert len(own) <= MAX_PHOTOS_PER_REPORT
        assert sum(row.size_bytes for row in own) <= settings.report_photos_max_total_bytes
    assert all(row.width <= report_photos.PHOTO_MAX_SIDE and row.height <= report_photos.PHOTO_MAX_SIDE for row in rows)


def test_a_photo_over_the_total_is_skipped_not_forced(seeded, demo_reports, monkeypatch):
    # After encoding each photo is under 100 kB on its own, but the two Aria photos together are over it.
    monkeypatch.setattr(get_settings(), "report_photos_max_total_bytes", 100_000)

    result = seed_demo_photos.seed(seeded)

    assert len(result.added) == 3
    assert len(result.skipped) == 1 and result.skipped[0].startswith(seed_demo_photos.DEMO_PHOTOS[1].caption)
    assert "would take the report over" in result.skipped[0]
    rows = photos(seeded)
    for report_id in {row.report_id for row in rows}:
        assert sum(row.size_bytes for row in rows if row.report_id == report_id) <= 100_000


def test_a_full_report_is_skipped_not_forced(seeded, demo_reports, monkeypatch):
    monkeypatch.setattr(report_photos, "MAX_PHOTOS_PER_REPORT", 1)

    result = seed_demo_photos.seed(seeded)

    assert len(result.added) == 3
    assert len(result.skipped) == 1 and result.skipped[0].startswith(seed_demo_photos.DEMO_PHOTOS[1].caption)
    assert Counter(row.report_id for row in photos(seeded)).most_common(1)[0][1] == 1


def test_without_the_demo_reports_nothing_is_added(seeded, storage):
    result = seed_demo_photos.seed(seeded)

    assert result.added == [] and len(result.skipped) == 4
    assert all("run seed_demo_reports" in line for line in result.skipped)
    assert photos(seeded) == []


def test_finalized_demo_reports_stay_finalized(seeded, demo_reports, monkeypatch):
    """add_photo refuses a finalized report (#504); the seed opens each finalized demo report for its photo and
    finalizes it again with the original time, also when the photo is refused."""
    seeded.expire_all()
    before = {r.id: (r.status, r.finalized_at) for r in seeded.scalars(select(models.Report)).all()}
    assert models.ReportStatus.finalized in {status for status, _ in before.values()}
    monkeypatch.setattr(report_photos, "MAX_PHOTOS_PER_REPORT", 1)  # one Aria photo is refused

    result = seed_demo_photos.seed(seeded)

    assert len(result.added) == 3 and len(result.skipped) == 1
    seeded.expire_all()
    assert {r.id: (r.status, r.finalized_at) for r in seeded.scalars(select(models.Report)).all()} == before


def test_a_report_that_is_not_finalized_stays_as_it_is(seeded, demo_reports):
    seeded.expire_all()
    fortessa = seed_demo_photos.demo_report(seeded, seed_demo_photos.FORTESSA)
    fortessa.status, fortessa.finalized_at = models.ReportStatus.in_review, None
    seeded.commit()

    seed_demo_photos.seed(seeded)

    seeded.expire_all()
    assert (fortessa.status, fortessa.finalized_at) == (models.ReportStatus.in_review, None)
    assert len(fortessa.photos) == 1
