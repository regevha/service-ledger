"""Direct unit coverage of app/worker.py (§3) — the pieces the end-to-end
flow tests (test_document_first_flow.py, via the run_worker fixture) only
exercise on the happy path. This file drives `process_one_job` directly
against a plain db_session (no HTTP layer) to cover: the empty-queue
no-op, FIFO ordering across multiple pending jobs, and the "attachment
deleted out from under a queued job" defensive branch neither the router
nor a real user flow can trigger today (§10: there's no delete endpoint),
but that a worker crash there shouldn't ever produce silently.

Also covers the worker's crash-recovery path, found missing during a
test-gap analysis: a broken session surviving process_one_job's own
recovery attempt, orphaned in-progress jobs being cleaned up on worker
startup, and _worker_tick staying up when the database is unreachable at
all — none of which the happy-path/single-bad-job tests above exercised.
"""
from __future__ import annotations

import logging
import os
import socket
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app import job_queue, models, worker
from app.config import get_settings
from app.job_queue import (
    _beat,
    _claim_next_job,
    _heartbeat,
    _own_job,
    current_worker_id,
)
from app.services import prompt_gate
from app.services.errors import ExtractionError
from app.worker import (
    _recover_orphaned_jobs,
    _run_claimed_job,
    _worker_tick,
    process_one_job,
)
from tests.conftest import TestSessionLocal, test_engine
from tests.test_regressions import _confident


def _make_attachment(db, *, report=None, file_path="scan.pdf") -> models.Attachment:
    if report is None:
        report = models.Report()
        db.add(report)
        db.flush()
    attachment = models.Attachment(report_id=report.id, file_path=file_path, file_type="application/pdf", page_count=1)
    db.add(attachment)
    db.flush()
    return attachment


def test_process_one_job_returns_false_on_an_empty_queue(db_session):
    assert process_one_job(db_session) is False


def test_process_one_job_processes_oldest_pending_job_first(seeded):
    db = seeded
    attachment = _make_attachment(db)
    now = datetime.now(timezone.utc)

    newer = models.ExtractionJob(
        attachment_id=attachment.id,
        kind=models.ExtractionJobKind.classify,
        status=models.ExtractionJobStatus.pending,
        started_at=now,
    )
    older = models.ExtractionJob(
        attachment_id=attachment.id,
        kind=models.ExtractionJobKind.classify,
        status=models.ExtractionJobStatus.pending,
        started_at=now - timedelta(minutes=5),
    )
    db.add(newer)
    db.add(older)
    db.commit()

    assert process_one_job(db) is True
    db.refresh(older)
    db.refresh(newer)
    # FIFO by enqueue time (§3) — the older row is claimed first regardless
    # of insertion order, so a backlog drains oldest-first rather than
    # arbitrarily.
    assert older.status == models.ExtractionJobStatus.succeeded
    assert newer.status == models.ExtractionJobStatus.pending

    assert process_one_job(db) is True
    db.refresh(newer)
    assert newer.status == models.ExtractionJobStatus.succeeded

    assert process_one_job(db) is False


def test_classify_job_for_a_missing_attachment_fails_cleanly(seeded, monkeypatch):
    """§10: there's no delete endpoint for attachments today, and the
    foreign key on extraction_jobs.attachment_id means a job outliving its
    attachment can't actually happen through the API (or even be constructed
    directly against the real schema — it's enforced at the database level).
    But a worker that crashed on a dangling reference instead of failing the
    job cleanly would be a much worse bug to discover later than this guard
    is to keep now, so this simulates "vanished between enqueue and pickup"
    by making a real, validly-referenced job's own attachment lookup miss."""
    db = seeded
    attachment = _make_attachment(db)
    job = models.ExtractionJob(
        attachment_id=attachment.id,
        kind=models.ExtractionJobKind.classify,
        status=models.ExtractionJobStatus.pending,
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()

    real_get = db.get

    def _get_that_misses_the_attachment(model, ident, *args, **kwargs):
        if model is models.Attachment:
            return None
        return real_get(model, ident, *args, **kwargs)

    monkeypatch.setattr(db, "get", _get_that_misses_the_attachment)

    assert process_one_job(db) is True
    db.refresh(job)
    assert job.status == models.ExtractionJobStatus.failed
    assert "no longer exists" in job.error_message
    assert job.completed_at is not None


def test_extract_job_for_a_missing_attachment_fails_cleanly(seeded, monkeypatch):
    """Same defensive branch as the classify version above, on the extract
    side of `process_one_job` (`app.worker._run_extract_job`)."""
    db = seeded
    attachment = _make_attachment(db)
    job = models.ExtractionJob(
        attachment_id=attachment.id,
        kind=models.ExtractionJobKind.extract,
        status=models.ExtractionJobStatus.pending,
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()

    real_get = db.get

    def _get_that_misses_the_attachment(model, ident, *args, **kwargs):
        if model is models.Attachment:
            return None
        return real_get(model, ident, *args, **kwargs)

    monkeypatch.setattr(db, "get", _get_that_misses_the_attachment)

    assert process_one_job(db) is True
    db.refresh(job)
    assert job.status == models.ExtractionJobStatus.failed
    assert "no longer exists" in job.error_message


def test_extract_job_fails_cleanly_when_report_has_no_resolved_template(seeded):
    """Mirrors the router's own 409 (test_error_paths.py) but at the worker
    layer: defends against a template becoming un-resolved between a job
    being submitted and the worker picking it up (see the comment in
    app.worker._run_extract_job)."""
    db = seeded
    attachment = _make_attachment(db)
    job = models.ExtractionJob(
        attachment_id=attachment.id,
        kind=models.ExtractionJobKind.extract,
        status=models.ExtractionJobStatus.pending,
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()

    assert process_one_job(db) is True
    db.refresh(job)
    assert job.status == models.ExtractionJobStatus.failed
    assert "resolved instrument/template" in job.error_message


def test_worker_crash_fails_the_job_instead_of_wedging_the_queue(seeded, monkeypatch):
    """If a bug in classification.py/extraction.py raised something other
    than ClassificationError/ExtractionError, the old inline endpoint would
    have 500'd the request — there's no request here to 500, so the worker
    has to convert that into a failed job itself or every job behind it in
    the queue would starve forever."""
    db = seeded
    attachment = _make_attachment(db)
    job = models.ExtractionJob(
        attachment_id=attachment.id,
        kind=models.ExtractionJobKind.classify,
        status=models.ExtractionJobStatus.pending,
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()
    job_id = job.id

    def _boom(db, attachment):
        raise RuntimeError("unexpected bug")

    monkeypatch.setattr("app.worker.run_classify", _boom)

    assert process_one_job(db) is True
    reloaded = db.get(models.ExtractionJob, job_id)
    assert reloaded.status == models.ExtractionJobStatus.failed
    assert "Worker crashed" in reloaded.error_message


def test_process_one_job_survives_when_it_cannot_even_mark_the_job_failed(seeded, monkeypatch):
    """The gap the crash-recovery fix closes: if the exception that crashed a
    job also broke the session itself (a dropped DB connection, a deadlock —
    not just a bug in classification.py/extraction.py), the *recovery*
    attempt (rollback + re-fetch the job to mark it failed) can raise too.
    That second failure must not escape process_one_job — previously it did,
    propagating out of process_one_job into run_forever's bare loop and
    killing the whole worker process, silently stranding every job behind it
    in `pending` forever."""
    db = seeded
    attachment = _make_attachment(db)
    job = models.ExtractionJob(
        attachment_id=attachment.id,
        kind=models.ExtractionJobKind.classify,
        status=models.ExtractionJobStatus.pending,
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()

    def _boom(db, attachment):
        raise RuntimeError("unexpected bug")

    monkeypatch.setattr("app.worker.run_classify", _boom)

    real_get = db.get

    def _get_that_also_cant_reach_the_job(model, ident, *args, **kwargs):
        if model is models.ExtractionJob:
            raise RuntimeError("connection lost")
        return real_get(model, ident, *args, **kwargs)

    monkeypatch.setattr(db, "get", _get_that_also_cant_reach_the_job)

    # The whole point: this must not raise, even though both the job and its
    # own recovery attempt failed.
    assert process_one_job(db) is True

    # Recovery couldn't reach the job to mark it failed, so it's left stuck
    # in-progress — exactly the state _recover_orphaned_jobs exists to clean
    # up on the next worker restart (covered below).
    db.refresh(job)
    assert job.status == models.ExtractionJobStatus.classifying


def test_recover_orphaned_jobs_fails_jobs_stuck_in_progress(seeded):
    """classifying/extracting are otherwise a dead end within one worker
    process's lifetime — process_one_job always drives a claimed job to
    succeeded/failed before returning. The only way a job is left in one of
    those statuses is that a previous worker process died after claiming it
    but before finishing — _claim_next_job only ever looks at
    `status == pending`, so without this recovery step such a job would sit
    there silently forever, invisible to the queue and to the frontend's
    poll."""
    db = seeded
    attachment = _make_attachment(db)
    stuck_classifying = models.ExtractionJob(
        attachment_id=attachment.id,
        kind=models.ExtractionJobKind.classify,
        status=models.ExtractionJobStatus.classifying,
        started_at=datetime.now(timezone.utc),
    )
    stuck_extracting = models.ExtractionJob(
        attachment_id=attachment.id,
        kind=models.ExtractionJobKind.extract,
        status=models.ExtractionJobStatus.extracting,
        started_at=datetime.now(timezone.utc),
    )
    still_pending = models.ExtractionJob(
        attachment_id=attachment.id,
        kind=models.ExtractionJobKind.classify,
        status=models.ExtractionJobStatus.pending,
        started_at=datetime.now(timezone.utc),
    )
    already_succeeded = models.ExtractionJob(
        attachment_id=attachment.id,
        kind=models.ExtractionJobKind.classify,
        status=models.ExtractionJobStatus.succeeded,
        started_at=datetime.now(timezone.utc),
        completed_at=datetime.now(timezone.utc),
    )
    db.add_all([stuck_classifying, stuck_extracting, still_pending, already_succeeded])
    db.commit()

    recovered_count = _recover_orphaned_jobs(db)
    assert recovered_count == 2

    db.refresh(stuck_classifying)
    db.refresh(stuck_extracting)
    db.refresh(still_pending)
    db.refresh(already_succeeded)

    assert stuck_classifying.status == models.ExtractionJobStatus.failed
    assert "restarted while this job was in progress" in stuck_classifying.error_message
    assert stuck_classifying.completed_at is not None

    assert stuck_extracting.status == models.ExtractionJobStatus.failed
    assert "restarted while this job was in progress" in stuck_extracting.error_message

    # Untouched — recovery only ever targets in-progress statuses.
    assert still_pending.status == models.ExtractionJobStatus.pending
    assert already_succeeded.status == models.ExtractionJobStatus.succeeded


def test_recover_orphaned_jobs_is_a_no_op_when_nothing_is_stuck(seeded):
    assert _recover_orphaned_jobs(seeded) == 0


def test_worker_tick_processes_a_real_pending_job(seeded):
    """The happy path through _worker_tick itself (not just process_one_job
    directly, which the tests above already cover) — opens its own real
    session via SessionLocal exactly as run_forever's loop does."""
    db = seeded
    attachment = _make_attachment(db)
    job = models.ExtractionJob(
        attachment_id=attachment.id,
        kind=models.ExtractionJobKind.classify,
        status=models.ExtractionJobStatus.pending,
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()
    job_id = job.id

    assert _worker_tick() is True

    # _worker_tick did its work through its own session (app.db.SessionLocal,
    # a different connection than this test's `seeded` session) — db.get()
    # can return this test's already-cached identity-mapped object without
    # re-querying, so force an unconditional reload rather than trust it.
    db.refresh(job)
    assert job.status == models.ExtractionJobStatus.succeeded
    assert job.id == job_id

    assert _worker_tick() is False  # queue is empty now


def test_worker_tick_survives_the_database_being_completely_unreachable(monkeypatch):
    """run_forever's loop used to call process_one_job with no wrapper at
    all — if opening the session itself failed (SessionLocal() raising, e.g.
    the DB connection is down), that exception had nothing to catch it and
    took the whole worker process down. _worker_tick is the per-iteration
    unit that must survive that."""

    def _broken_session_local():
        raise RuntimeError("could not connect to the database")

    monkeypatch.setattr("app.worker.SessionLocal", _broken_session_local)

    # Must not raise, and reports "nothing processed" so run_forever sleeps
    # and retries on the next tick rather than busy-looping.
    assert _worker_tick() is False


def _in_progress_job(db, *, heartbeat_age_seconds):
    attachment = _make_attachment(db)
    beat = None if heartbeat_age_seconds is None else datetime.now(timezone.utc) - timedelta(seconds=heartbeat_age_seconds)
    job = models.ExtractionJob(
        attachment_id=attachment.id,
        kind=models.ExtractionJobKind.extract,
        status=models.ExtractionJobStatus.extracting,
        started_at=datetime.now(timezone.utc),
        heartbeat_at=beat,
        worker_id=current_worker_id(),
    )
    db.add(job)
    db.commit()
    return job


def test_recovery_leaves_a_job_with_a_fresh_heartbeat_alone(seeded):
    """With a second worker or replica, a job in progress may be running right now
    on the other one: only a missing or stale heartbeat marks it as orphaned."""
    live = _in_progress_job(seeded, heartbeat_age_seconds=5)
    assert _recover_orphaned_jobs(seeded) == 0
    seeded.refresh(live)
    assert live.status == models.ExtractionJobStatus.extracting


def test_recovery_fails_a_job_whose_heartbeat_went_stale(seeded):
    dead = _in_progress_job(seeded, heartbeat_age_seconds=10_000)
    assert _recover_orphaned_jobs(seeded) == 1
    seeded.refresh(dead)
    assert dead.status == models.ExtractionJobStatus.failed


def test_claiming_a_job_starts_its_heartbeat(seeded):
    from app.job_queue import _claim_next_job

    attachment = _make_attachment(seeded)
    seeded.add(models.ExtractionJob(attachment_id=attachment.id, kind=models.ExtractionJobKind.classify,
                                    status=models.ExtractionJobStatus.pending, started_at=datetime.now(timezone.utc)))
    seeded.commit()
    claimed = _claim_next_job(seeded)
    assert claimed.heartbeat_at is not None


def test_heartbeat_context_refreshes_the_beat_while_the_job_runs(seeded, monkeypatch):
    import time as _time

    from app import job_queue
    from tests.conftest import TestSessionLocal

    job = _in_progress_job(seeded, heartbeat_age_seconds=10_000)
    monkeypatch.setattr(job_queue, "SessionLocal", TestSessionLocal)
    monkeypatch.setattr(job_queue.get_settings(), "worker_heartbeat_interval_seconds", 0.05)
    with job_queue._heartbeat(job.id):
        _time.sleep(0.4)
    seeded.refresh(job)
    assert (datetime.now(timezone.utc) - job.heartbeat_at).total_seconds() < 5


def _finished_job(db, attachment, kind, status, *, age_days):
    when = datetime.now(timezone.utc) - timedelta(days=age_days)
    job = models.ExtractionJob(
        attachment_id=attachment.id, kind=kind, status=status, started_at=when, completed_at=when
    )
    db.add(job)
    db.commit()
    return job


def test_prune_keeps_the_newest_finished_job_per_kind_and_anything_recent_or_running(seeded):
    from app.job_queue import prune_finished_jobs

    K, S = models.ExtractionJobKind, models.ExtractionJobStatus
    a = _make_attachment(seeded)
    old_extract = _finished_job(seeded, a, K.extract, S.succeeded, age_days=90)
    newer_old_extract = _finished_job(seeded, a, K.extract, S.failed, age_days=60)  # newest extract: kept
    old_classify = _finished_job(seeded, a, K.classify, S.succeeded, age_days=80)  # only classify: kept
    recent_extra = _finished_job(seeded, a, K.extract, S.failed, age_days=0)  # recent, makes the 60d one non-newest
    running = _in_progress_job(seeded, heartbeat_age_seconds=5)
    running.started_at = datetime.now(timezone.utc) - timedelta(days=90)
    seeded.commit()

    gone = {old_extract.id, newer_old_extract.id}
    kept = {old_classify.id, recent_extra.id, running.id}
    assert prune_finished_jobs(seeded, retention_days=30) == 2
    remaining = {row[0] for row in seeded.query(models.ExtractionJob.id).all()}
    assert not (gone & remaining)
    assert kept <= remaining


def test_prune_is_off_at_zero_days_and_never_prunes_inside_the_cap_window(seeded):
    from app.job_queue import prune_finished_jobs

    K, S = models.ExtractionJobKind, models.ExtractionJobStatus
    a = _make_attachment(seeded)
    _finished_job(seeded, a, K.extract, S.succeeded, age_days=90)
    _finished_job(seeded, a, K.extract, S.succeeded, age_days=1)
    _finished_job(seeded, a, K.extract, S.succeeded, age_days=0)
    assert prune_finished_jobs(seeded, retention_days=0) == 0
    assert prune_finished_jobs(seeded, retention_days=1) == 1  # clamped to 2 days: only the 90 day one goes
    assert seeded.query(models.ExtractionJob).count() == 2


# ---------- SL-18: the worker ID fence (SL-17 acceptance 1-5 and 8) ----------
# Two workers in one process: act_as() sets get_settings().worker_id, which current_worker_id()
# reads at call time. A worker thread keeps the id it had when it started, so the test switches
# the setting only while that thread is held at a gate (never while it reads the id).

WAIT = 15.0  # bound on every wait below; the expected wait is far shorter
SCAN = ("scan.pdf", b"%PDF-1.4 x", "application/pdf")
HEBREW_SCAN = ("hebrew_a.pdf", b"%PDF-1.4 fake scan", "application/pdf")
RUN_NAME = {"classify": "run_classify", "extract": "run_extract", "translate": "run_translate"}


def act_as(monkeypatch, worker_id: str) -> None:
    monkeypatch.setattr(get_settings(), "worker_id", worker_id)


def quiet_beats(monkeypatch) -> None:
    """No heartbeat thread beats during a test: a beat would move heartbeat_at and take row locks."""
    monkeypatch.setattr(get_settings(), "worker_heartbeat_interval_seconds", 3600.0)


class Gate:
    """Holds one worker call at a point the test picks, until the test releases it."""

    def __init__(self) -> None:
        self.reached = threading.Event()
        self.release = threading.Event()
        self.left = threading.Event()  # set when the held call goes on past the gate

    def hold(self) -> None:
        self.reached.set()
        if not self.release.wait(WAIT):
            raise AssertionError("the test never released the worker")


class Background:
    """One call on its own thread; its result or exception is kept for the test to read."""

    def __init__(self, fn) -> None:
        self.result = None
        self.error: BaseException | None = None
        self._thread = threading.Thread(target=self._run, args=(fn,), daemon=True)

    def _run(self, fn) -> None:
        try:
            self.result = fn()
        except BaseException as exc:  # noqa: BLE001 - the test reads it, nothing is lost
            self.error = exc

    def start(self) -> "Background":
        self._thread.start()
        return self

    def finish(self) -> "Background":
        self._thread.join(WAIT)
        if self._thread.is_alive():
            raise AssertionError("a background call did not finish: it is stuck (lock wait or deadlock)")
        return self


def wait_until(check, what: str) -> None:
    deadline = time.monotonic() + WAIT
    while not check():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        time.sleep(0.02)


def wait_for_a_session_blocked_on_job_rows() -> None:
    """Until some other session is blocked on a lock held on extraction_jobs (pg_stat_activity)."""

    def blocked() -> bool:
        with test_engine.connect() as conn:
            queries = conn.execute(
                text("SELECT query FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND datname = current_database()")
            ).scalars().all()
        return any("extraction_jobs" in q for q in queries)

    wait_until(blocked, "a session to block on an extraction job row lock")


def succeeded_job_pending(db) -> bool:
    return any(
        isinstance(o, models.ExtractionJob) and o.status == models.ExtractionJobStatus.succeeded
        for o in db.identity_map.values()
    )


def hold_commit(db, gate: Gate, when=lambda: True) -> None:
    """The session's next commit (when `when()` is true) waits at the gate first, with its row locks held."""
    real_commit = db.commit

    def commit():
        if when():
            gate.hold()
        real_commit()

    db.commit = commit


def hold_slow_call(monkeypatch, name: str, gate: Gate, outcome: BaseException | None = None) -> None:
    """Replace app.worker.run_classify / run_extract / run_translate: the call waits at the gate, then
    runs the real one (or raises `outcome`), so the late write that follows is the real one."""
    real = getattr(worker, name)

    def slow(*args, **kwargs):
        gate.hold()
        try:
            if outcome is not None:
                raise outcome
            return real(*args, **kwargs)
        finally:
            gate.left.set()

    monkeypatch.setattr(worker, name, slow)


def process_in_background(commit_gate: Gate | None = None) -> Background:
    """process_one_job on its own thread and session, as worker `current_worker_id()` at the time it starts."""

    def work():
        with TestSessionLocal() as db:
            if commit_gate is not None:
                hold_commit(db, commit_gate, when=lambda: succeeded_job_pending(db))
            return process_one_job(db)

    return Background(work).start()


def queue_job(kind: str, client, run_worker, monkeypatch) -> tuple[str, str, str]:
    """Upload a scan and queue one job of `kind`. Returns (report_id, attachment_id, job_id)."""
    if kind == "translate":
        report = client.post("/reports", json={}).json()
        att = client.post(f"/reports/{report['id']}/attachments", files={"file": HEBREW_SCAN}).json()
        job = client.post(f"/attachments/{att['id']}/translate").json()
        return report["id"], att["id"], job["id"]
    _confident(monkeypatch)
    report = client.post("/reports", json={}).json()
    att = client.post(f"/reports/{report['id']}/attachments", files={"file": SCAN}).json()
    if kind == "classify":
        job = client.post(f"/attachments/{att['id']}/classify").json()
    else:
        client.post(f"/attachments/{att['id']}/classify")
        run_worker()  # the classify job; the report is now classified
        job = client.post(f"/attachments/{att['id']}/extract").json()
    return report["id"], att["id"], job["id"]


def add_email_intake(report_id: str, job_id: str) -> str:
    """The report came in by email: its source row and an intake file in state queued. The job
    hands over by email (auto_extract), so a classify success would queue an extract job."""
    now = datetime.now(timezone.utc)
    rid = uuid.UUID(report_id)
    with TestSessionLocal() as db:
        message = models.IntakeMessage(
            message_key=uuid.uuid4().hex * 2, received_at=now, sender_address="sender@example.test",
            sender_label="Test sender", outcome=models.IntakeMessageOutcome.processed, file_count=1,
        )
        db.add(message)
        db.flush()
        intake = models.IntakeFile(
            message_id=message.id, position=1, outcome=models.IntakeFileOutcome.loaded, size_bytes=10,
            report_id=rid, read_state=models.IntakeReadState.queued,
        )
        db.add(intake)
        db.flush()
        db.add(models.ReportSource(
            report_id=rid, channel=models.ReportSourceChannel.email, sender_address="sender@example.test",
            sender_label="Test sender", received_at=now, intake_file_id=intake.id,
        ))
        db.get(models.ExtractionJob, uuid.UUID(job_id)).params = {"auto_extract": True}
        db.commit()
        return str(intake.id)


def add_earlier_translation(attachment_id: str) -> str:
    with TestSessionLocal() as db:
        row = models.Translation(
            attachment_id=uuid.UUID(attachment_id), status=models.TranslationStatus.pending_review,
            source_language="he", hebrew_share=0.8, model_text="earlier", ignored_pages=[], included_pages=[],
            identifier_check={}, notes=[], reader="stub",
        )
        db.add(row)
        db.commit()
        return str(row.id)


def _v(value):
    return value.value if hasattr(value, "value") else value


def snapshot(report_id: str, attachment_id: str, job_id: str, intake_id: str) -> dict:
    """Everything a late worker write could change, read from a fresh session."""
    with TestSessionLocal() as db:
        report = db.get(models.Report, uuid.UUID(report_id))
        attachment = db.get(models.Attachment, uuid.UUID(attachment_id))
        job = db.get(models.ExtractionJob, uuid.UUID(job_id))
        intake = db.get(models.IntakeFile, uuid.UUID(intake_id))
        translations = db.query(models.Translation).filter(
            models.Translation.attachment_id == uuid.UUID(attachment_id)
        ).all()
        return {
            "job": (_v(job.status), job.error_message, job.worker_id, job.params, job.classification,
                    job.field_confidences) if job else None,
            "jobs_total": db.query(models.ExtractionJob).count(),
            "report": (_v(report.status), str(report.instrument_id), str(report.template_id),
                       report.extracted_fields, report.original_fields, str(report.report_date),
                       report.issuer, report.report_type_note) if report else None,
            "work_order": attachment.work_order_number if attachment else None,
            "translations": sorted((str(t.id), _v(t.status), t.accepted_text) for t in translations),
            "intake": (_v(intake.read_state), _v(intake.waiting_kind)) if intake else None,
        }


RECOVERED = "Worker restarted while this job was in progress — resubmit to retry."


def run_zombie(kind, failure, client, run_worker, monkeypatch, late: BaseException | None = None):
    """Claim a job as worker A, hold it in its slow call, fail it by recovery (run by B) or by cancel,
    release it, and let its late write run. Returns (snapshot after the failure, job's error text)."""
    quiet_beats(monkeypatch)
    report_id, att_id, job_id = queue_job(kind, client, run_worker, monkeypatch)
    intake_id = add_email_intake(report_id, job_id)
    if kind == "translate":
        add_earlier_translation(att_id)
    act_as(monkeypatch, "worker-a")
    gate = Gate()
    hold_slow_call(monkeypatch, RUN_NAME[kind], gate, outcome=late)
    worker_thread = process_in_background()
    wait_until(gate.reached.is_set, "worker A to reach its slow call")

    if failure == "recovery":
        with TestSessionLocal() as db:
            db.get(models.ExtractionJob, uuid.UUID(job_id)).heartbeat_at = datetime.now(timezone.utc) - timedelta(seconds=10_000)
            db.commit()
        act_as(monkeypatch, "worker-b")
        with TestSessionLocal() as db:
            assert _recover_orphaned_jobs(db) == 1
        act_as(monkeypatch, "worker-a")
    else:
        assert client.post(f"/extraction-jobs/{job_id}/cancel").status_code == 200

    failed = snapshot(report_id, att_id, job_id, intake_id)
    gate.release.set()
    worker_thread.finish()
    assert worker_thread.error is None, worker_thread.error
    assert gate.left.is_set(), "the late call never went on past the gate, so the late write was not tested"
    return report_id, att_id, job_id, intake_id, failed


ZOMBIE_KINDS = ["classify", "extract", "translate"]


@pytest.mark.parametrize("failure", ["recovery", "cancel"])
@pytest.mark.parametrize("kind", ZOMBIE_KINDS)
def test_zombie_success_write_after_the_job_failed_changes_nothing(kind, failure, client, run_worker, monkeypatch):
    """SL-17 point 3 and SL-18 acceptance 2: the worker's late success (job, report, translations,
    intake file, queued extract job) must change nothing once recovery or cancel failed the job."""
    report_id, att_id, job_id, intake_id, failed = run_zombie(kind, failure, client, run_worker, monkeypatch)
    expected = RECOVERED if failure == "recovery" else "Cancelled."
    assert failed["job"][0] == "failed" and failed["job"][1] == expected
    assert snapshot(report_id, att_id, job_id, intake_id) == failed
    if kind == "translate":
        assert len(failed["translations"]) == 1 and failed["translations"][0][1] == "pending_review"


@pytest.mark.parametrize("failure", ["recovery", "cancel"])
@pytest.mark.parametrize(
    "late",
    [
        ExtractionError("the model returned nothing usable"),
        prompt_gate.PromptApprovalNeeded({"text": "preview"}),
        RuntimeError("boom"),
    ],
    ids=["late-model-error", "late-park", "late-crash"],
)
def test_zombie_late_failure_park_or_crash_after_the_job_failed_changes_nothing(
    late, failure, client, run_worker, monkeypatch
):
    """SL-17 point 3: the late failure (fenced _fail_job), the park for approval and the crash handler
    each take the fence; after recovery or cancel none of them may overwrite the job or the report."""
    report_id, att_id, job_id, intake_id, failed = run_zombie("extract", failure, client, run_worker, monkeypatch, late=late)
    expected = RECOVERED if failure == "recovery" else "Cancelled."
    assert failed["job"][0] == "failed" and failed["job"][1] == expected
    assert snapshot(report_id, att_id, job_id, intake_id) == failed


def test_a_failed_job_gets_no_more_heartbeats(seeded, monkeypatch):
    """SL-17 point 3: after recovery failed the job, the worker's own heartbeat does not move heartbeat_at."""
    attachment = _make_attachment(seeded)
    job = models.ExtractionJob(attachment_id=attachment.id, kind=models.ExtractionJobKind.extract,
                               status=models.ExtractionJobStatus.extracting, started_at=datetime.now(timezone.utc),
                               heartbeat_at=datetime.now(timezone.utc) - timedelta(seconds=10_000), worker_id="worker-a")
    seeded.add(job)
    seeded.commit()
    job_id = job.id
    act_as(monkeypatch, "worker-b")
    assert _recover_orphaned_jobs(seeded) == 1
    seeded.refresh(job)
    beat_before = job.heartbeat_at

    act_as(monkeypatch, "worker-a")
    monkeypatch.setattr(get_settings(), "worker_heartbeat_interval_seconds", 0.01)
    monkeypatch.setattr(job_queue, "SessionLocal", TestSessionLocal)
    beat_ran = threading.Event()
    real_beat = job_queue._beat

    def counted_beat(*args, **kwargs):
        real_beat(*args, **kwargs)
        beat_ran.set()

    monkeypatch.setattr(job_queue, "_beat", counted_beat)
    with _heartbeat(job_id):
        assert beat_ran.wait(WAIT), "the heartbeat thread never ran"
    with TestSessionLocal() as db:
        assert db.get(models.ExtractionJob, job_id).heartbeat_at == beat_before


def _claim_kind_job(db, *, worker_id, status, heartbeat_age_seconds, kind=models.ExtractionJobKind.classify):
    attachment = _make_attachment(db)
    beat = None if heartbeat_age_seconds is None else datetime.now(timezone.utc) - timedelta(seconds=heartbeat_age_seconds)
    job = models.ExtractionJob(attachment_id=attachment.id, kind=kind, status=status,
                               started_at=datetime.now(timezone.utc), heartbeat_at=beat, worker_id=worker_id)
    db.add(job)
    db.commit()
    return job.id


def test_a_job_owned_by_worker_b_is_not_fenced_or_beaten_by_worker_a(seeded, monkeypatch):
    """SL-17 point 4: worker A cannot write or beat a job whose row says worker B."""
    _confident(monkeypatch)
    job_id = _claim_kind_job(seeded, worker_id="worker-b", status=models.ExtractionJobStatus.classifying,
                             heartbeat_age_seconds=5)
    with TestSessionLocal() as db:
        before = db.get(models.ExtractionJob, job_id)
        beat_before = before.heartbeat_at
        report_before = str(before.attachment.report.status.value)
    act_as(monkeypatch, "worker-a")
    with TestSessionLocal() as db:
        assert _own_job(db, job_id) is False
    _beat(job_id, "worker-a")  # A's own beat, as its heartbeat thread would send it
    with TestSessionLocal() as db:
        job = db.get(models.ExtractionJob, job_id)
        _run_claimed_job(db, job, job_id, job.kind)  # A runs the job to the end: the stub call succeeds
    with TestSessionLocal() as db:
        job = db.get(models.ExtractionJob, job_id)
        assert job.status == models.ExtractionJobStatus.classifying and job.worker_id == "worker-b"
        assert job.heartbeat_at == beat_before
        assert job.attachment.report.status.value == report_before and job.attachment.report.instrument_id is None
        assert job.classification is None
    act_as(monkeypatch, "worker-b")
    with TestSessionLocal() as db:
        assert _own_job(db, job_id) is True  # B still holds it


def test_a_job_parked_approved_and_claimed_by_b_takes_no_late_write_from_a(client, run_worker, monkeypatch):
    """SL-17 point 4: A is still in its slow call when the job is parked, approved and claimed by B.
    A's late write must change nothing; the row stays B's."""
    quiet_beats(monkeypatch)
    report_id, att_id, job_id = queue_job("classify", client, run_worker, monkeypatch)
    act_as(monkeypatch, "worker-a")
    gate = Gate()
    hold_slow_call(monkeypatch, "run_classify", gate)
    worker_thread = process_in_background()
    wait_until(gate.reached.is_set, "worker A to reach its slow call")

    with TestSessionLocal() as db:  # the job is parked for approval, then a person approves it
        db.get(models.ExtractionJob, uuid.UUID(job_id)).status = models.ExtractionJobStatus.awaiting_approval
        db.commit()
    approved = client.post(f"/extraction-jobs/{job_id}/approve")
    assert approved.status_code == 200, approved.text
    act_as(monkeypatch, "worker-b")
    with TestSessionLocal() as db:
        claimed = _claim_next_job(db)
        assert claimed is not None and str(claimed.id) == job_id and claimed.worker_id == "worker-b"
    act_as(monkeypatch, "worker-a")
    gate.release.set()
    worker_thread.finish()
    assert worker_thread.error is None, worker_thread.error

    with TestSessionLocal() as db:
        job = db.get(models.ExtractionJob, uuid.UUID(job_id))
        assert job.worker_id == "worker-b" and job.status == models.ExtractionJobStatus.classifying
        report = db.get(models.Report, uuid.UUID(report_id))
        assert report.status == models.ReportStatus.draft and report.instrument_id is None


def test_two_workers_on_one_database_recovery_leaves_a_fresh_job_alone(seeded, monkeypatch):
    """SL-17 point 2: worker B's recovery does not fail A's job while A's heartbeat is fresh, and B cannot
    write A's job. Then A's own write goes through."""
    _confident(monkeypatch)
    quiet_beats(monkeypatch)
    attachment_job = None
    with TestSessionLocal() as db:
        report = models.Report()
        db.add(report)
        db.flush()
        attachment = models.Attachment(report_id=report.id, file_path="scan.pdf", file_type="application/pdf", page_count=1)
        db.add(attachment)
        db.flush()
        db.add(models.ExtractionJob(attachment_id=attachment.id, kind=models.ExtractionJobKind.classify,
                                    status=models.ExtractionJobStatus.pending, started_at=datetime.now(timezone.utc)))
        db.commit()
    act_as(monkeypatch, "worker-a")
    gate = Gate()
    hold_slow_call(monkeypatch, "run_classify", gate)
    worker_thread = process_in_background()
    wait_until(gate.reached.is_set, "worker A to reach its slow call")

    act_as(monkeypatch, "worker-b")
    with TestSessionLocal() as db:
        assert _recover_orphaned_jobs(db) == 0
        job = db.query(models.ExtractionJob).one()
        attachment_job = job.id
        assert job.status == models.ExtractionJobStatus.classifying and job.worker_id == "worker-a"
        assert _own_job(db, job.id) is False
    act_as(monkeypatch, "worker-a")
    gate.release.set()
    worker_thread.finish()
    assert worker_thread.error is None, worker_thread.error
    with TestSessionLocal() as db:
        job = db.get(models.ExtractionJob, attachment_job)
        assert job.status == models.ExtractionJobStatus.succeeded and job.worker_id == "worker-a"


@pytest.mark.parametrize("heartbeat_age_seconds", [10_000, None], ids=["stale", "never-beaten"])
def test_a_stale_job_with_no_owner_is_recovered_and_logged_as_unknown(seeded, caplog, heartbeat_age_seconds):
    """SL-17 point 5: a job claimed before worker_id existed (NULL) is still recovered; the log says unknown."""
    job_id = _claim_kind_job(seeded, worker_id=None, status=models.ExtractionJobStatus.extracting,
                             heartbeat_age_seconds=heartbeat_age_seconds, kind=models.ExtractionJobKind.extract)
    with caplog.at_level(logging.WARNING, logger="app.worker"):
        assert _recover_orphaned_jobs(seeded) == 1
    seeded.expire_all()
    job = seeded.get(models.ExtractionJob, job_id)
    assert job.status == models.ExtractionJobStatus.failed
    assert any(f"Failed orphaned job {job_id} (owner unknown)" in r.getMessage() for r in caplog.records)


# ---------- SL-17 point 1: the id on claim ----------


def test_a_claimed_job_carries_the_configured_worker_id(seeded, monkeypatch):
    act_as(monkeypatch, "worker-a")
    attachment = _make_attachment(seeded)
    seeded.add(models.ExtractionJob(attachment_id=attachment.id, kind=models.ExtractionJobKind.classify,
                                    status=models.ExtractionJobStatus.pending, started_at=datetime.now(timezone.utc)))
    seeded.commit()
    assert _claim_next_job(seeded).worker_id == "worker-a"


def test_a_claim_overwrites_an_older_worker_id(seeded, monkeypatch):
    act_as(monkeypatch, "worker-a")
    attachment = _make_attachment(seeded)
    seeded.add(models.ExtractionJob(attachment_id=attachment.id, kind=models.ExtractionJobKind.classify,
                                    status=models.ExtractionJobStatus.pending, started_at=datetime.now(timezone.utc),
                                    worker_id="an-older-worker"))
    seeded.commit()
    assert _claim_next_job(seeded).worker_id == "worker-a"


def test_without_a_configured_id_the_claim_uses_hostname_and_pid(seeded, monkeypatch):
    act_as(monkeypatch, "")
    attachment = _make_attachment(seeded)
    seeded.add(models.ExtractionJob(attachment_id=attachment.id, kind=models.ExtractionJobKind.classify,
                                    status=models.ExtractionJobStatus.pending, started_at=datetime.now(timezone.utc)))
    seeded.commit()
    expected = f"{socket.gethostname()}-{os.getpid()}"
    assert current_worker_id() == expected
    assert _claim_next_job(seeded).worker_id == expected


def test_a_configured_id_longer_than_the_column_is_cut_to_255(seeded, monkeypatch):
    act_as(monkeypatch, "w" * 300)
    attachment = _make_attachment(seeded)
    seeded.add(models.ExtractionJob(attachment_id=attachment.id, kind=models.ExtractionJobKind.classify,
                                    status=models.ExtractionJobStatus.pending, started_at=datetime.now(timezone.utc)))
    seeded.commit()
    assert _claim_next_job(seeded).worker_id == "w" * 255


# ---------- SL-17 point 8: the entry points claim with the id and log it ----------


def test_run_once_claims_with_the_configured_id_and_logs_it(client, monkeypatch, caplog):
    report = client.post("/reports", json={}).json()
    att = client.post(f"/reports/{report['id']}/attachments", files={"file": SCAN}).json()
    job = client.post(f"/attachments/{att['id']}/classify").json()
    act_as(monkeypatch, "worker-a")
    monkeypatch.setattr(get_settings(), "worker_idle_exit_seconds", 0.0)
    with caplog.at_level(logging.INFO, logger="app.worker"):
        assert worker.run_once() == 1
    with TestSessionLocal() as db:
        assert db.get(models.ExtractionJob, uuid.UUID(job["id"])).worker_id == "worker-a"
    assert any("worker worker-a run starting" in r.getMessage() for r in caplog.records)


def test_run_forever_claims_with_the_configured_id_and_logs_it(client, monkeypatch, caplog):
    report = client.post("/reports", json={}).json()
    att = client.post(f"/reports/{report['id']}/attachments", files={"file": SCAN}).json()
    job = client.post(f"/attachments/{att['id']}/classify").json()
    act_as(monkeypatch, "worker-a")

    class _StopLoop(Exception):
        pass

    real_tick = worker._worker_tick
    ticks = []

    def tick():
        ticks.append(1)
        if len(ticks) > 1:
            raise _StopLoop
        return real_tick()

    monkeypatch.setattr(worker, "_worker_tick", tick)
    monkeypatch.setattr(worker, "SessionLocal", TestSessionLocal)
    monkeypatch.setattr(worker, "record_start", lambda: None)
    monkeypatch.setattr(worker, "_start_uptime_beat", lambda: None)
    with caplog.at_level(logging.INFO, logger="app.worker"), pytest.raises(_StopLoop):
        worker.run_forever()
    with TestSessionLocal() as db:
        assert db.get(models.ExtractionJob, uuid.UUID(job["id"])).worker_id == "worker-a"
    assert any("worker worker-a starting" in r.getMessage() for r in caplog.records)
