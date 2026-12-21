"""Pruning finished jobs ranks a re-read preview apart from the original reading (issue #643)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app import models
from app.job_queue import prune_finished_jobs

K, S = models.ExtractionJobKind, models.ExtractionJobStatus


def _attachment(db):
    report = models.Report()
    db.add(report)
    db.flush()
    attachment = models.Attachment(report_id=report.id, file_path="scan.pdf", file_type="application/pdf", page_count=1)
    db.add(attachment)
    db.flush()
    return attachment


def _job(db, attachment, *, age_days, preview=False):
    when = datetime.now(timezone.utc) - timedelta(days=age_days)
    job = models.ExtractionJob(
        attachment_id=attachment.id,
        kind=K.extract,
        status=S.succeeded,
        started_at=when,
        completed_at=when,
        params={"preview": True} if preview else None,
    )
    db.add(job)
    db.commit()
    return job


def test_a_newer_preview_does_not_make_pruning_delete_the_original_reading(seeded):
    a = _attachment(seeded)
    original = _job(seeded, a, age_days=90)
    preview = _job(seeded, a, age_days=60, preview=True)

    assert prune_finished_jobs(seeded, retention_days=30) == 0
    remaining = {row[0] for row in seeded.query(models.ExtractionJob.id).all()}
    assert {original.id, preview.id} <= remaining


def test_only_the_newest_preview_is_kept_and_the_original_is_ranked_on_its_own(seeded):
    a = _attachment(seeded)
    _job(seeded, a, age_days=90)
    newer_original = _job(seeded, a, age_days=80)
    _job(seeded, a, age_days=70, preview=True)
    newer_preview = _job(seeded, a, age_days=60, preview=True)

    keep = {newer_original.id, newer_preview.id}
    assert prune_finished_jobs(seeded, retention_days=30) == 2
    remaining = {row[0] for row in seeded.query(models.ExtractionJob.id).all()}
    assert remaining == keep
