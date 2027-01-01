"""The background worker — §3's "single background worker process, polling a
job table in Postgres."

Before this module existed, `app/routers/attachments.py` ran
`classify()`/`extract()` inline inside the HTTP request handling
`POST /attachments/{id}/classify` and `.../extract` — functionally correct
for a demo, but exactly the thing §3 says not to do ("long enough that it
shouldn't block an HTTP request"). Those two endpoints now do nothing but
insert a `pending` `ExtractionJob` row and return immediately (§9's
submit-and-poll contract); this module is the process that actually drains
that queue, so it has to be running for a report to ever leave `classified`
or `extracted`.

One `ExtractionJob` row is one `kind` (`classify` or `extract`, see
`models.ExtractionJobKind`) rather than the spec's prose description of "one
classify-then-extract attempt" spanning both — a real human-confirm
checkpoint can sit between the two (§4/§6: an uncertain classification
pauses for a manual pick before extraction is ever submitted), so a single
job row can't own both stages start to finish. `process_one_job` is the unit
the pytest suite calls directly (no real polling loop, no sleep) to drive a
job to completion deterministically inside a test; `run_forever` is what
actually runs continuously behind `python -m app.worker` in dev/demo.
"""
from __future__ import annotations

import argparse
import logging
import threading
import time
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app import models
from app.config import get_settings
from app.db import SessionLocal
from app.debug_claude_log import announce_debug_log
from app.job_queue import (
    _claim_next_job,
    _fail_job,
    _heartbeat,
    _own_job,
    _recover_orphaned_jobs,
    _was_cancelled,
    current_worker_id,
    prune_finished_jobs,
    run_lock,
    set_email_job_state,
)
from app.services import model_provider, prompt_gate
from app.services.classification import classify as run_classify
from app.services.duplicates import normalize_work_order
from app.services.errors import ClassificationError, ExtractionError, TranslationError
from app.services.extraction import extract as run_extract
from app.services.extraction import prompt_fingerprint
from app.services.serial_check import correct_serial_typos
from app.services.text_reader import extract_text
from app.services.translation import identifier_check, text_layer_hebrew_share
from app.services.translation import translate as run_translate
from app.services.worker_uptime import BEAT_INTERVAL_SECONDS, record_beat, record_start
from app.trace import bound_job, configure_logging

logger = logging.getLogger("app.worker")
settings = get_settings()


def _fail_own_job(db: Session, job: models.ExtractionJob, message: str) -> None:
    """_fail_job behind the fence, for the places that do not hold it yet."""
    if _own_job(db, job.id):
        _fail_job(db, job, message)


def _finish_email_classification(
    db: Session, job: models.ExtractionJob, attachment: models.Attachment, *, resolved: bool
) -> None:
    if not (job.params or {}).get("auto_extract"):
        return
    # Import here so normal worker startup does not load mailbox adapters.
    from app.services.email_intake import queue_read

    source = attachment.report.source
    intake_file = source.intake_file if source else None
    if intake_file is None:
        return
    if not resolved:
        intake_file.read_state = models.IntakeReadState.needs_person
        return
    queue_read(db, intake_file, attachment, models.ExtractionJobKind.extract)


def _run_classify_job(db: Session, job: models.ExtractionJob) -> None:
    attachment = db.get(models.Attachment, job.attachment_id)
    if attachment is None:
        # The attachment/report was deleted out from under a queued job
        # (DELETE /reports/{id} and /instruments/{id} refuse while a job is in
        # flight, but a delete can still land between claim and here) —
        # cheaper to guard than to let the worker crash on a None.
        _fail_own_job(db, job, "Attachment no longer exists.")
        return

    try:
        result = run_classify(db, attachment)
    except ClassificationError as e:
        _fail_own_job(db, job, str(e))
        return

    if _was_cancelled(db, job_id := job.id) or not _own_job(db, job_id):  # the rollback expired `job`
        return
    job.classification = result.model_dump(mode="json")

    # Re-read the report under a row lock *after* the (slow) classify call,
    # not before it: a report finalized while Claude was working must still
    # be caught here, and the lock holds off a concurrent finalize/confirm
    # until this job's own commit below, so the check can't go stale between
    # here and the write.
    report = attachment.report
    db.refresh(report, with_for_update=True)
    if report.status == models.ReportStatus.finalized:
        # The router rejects this synchronously before enqueuing (see
        # app/routers/attachments.py's classify_attachment), but a report can
        # still be finalized between submit and here. Reject rather than
        # silently overwriting instrument_id/template_id and reverting
        # status on an already-finalized report.
        _fail_job(db, job, "Report was finalized after this job was submitted — classification discarded.")
        return
    if result.resolved_instrument_id and result.resolved_template_id:
        # Confident on both — resolve automatically and move straight toward
        # extraction (§4: "the system resolves the matching template
        # automatically and moves straight to extraction"). The frontend
        # still submits the separate POST /attachments/{id}/extract call
        # once it sees this on the job — the worker doesn't chain straight
        # into extraction itself, since a technician may still want to look
        # at a confident classification before committing to it.
        if report.template_id != result.resolved_template_id:
            # Same rule confirm_template (routers/reports.py) applies: values
            # extracted under a different template aren't corrections to
            # keep, they're noise to discard. Without this, re-classifying an
            # already-extracted report onto a new template left the old
            # template's field keys sitting in extracted_fields.
            report.extracted_fields = {}
        report.instrument_id = result.resolved_instrument_id
        report.template_id = result.resolved_template_id
        report.status = models.ReportStatus.classified
    # Below threshold on either guess: leave instrument/template NULL. The
    # technician (or a caller) must PATCH /reports/{id}/template with a
    # manual pick before extraction can run (§4's fallback path) — nothing
    # else for this job to do.

    # Remember the work order read off the document so a later upload of the
    # same visit (a different file, same work order) is flagged as a duplicate.
    attachment.work_order_number = normalize_work_order(result.work_order_number)
    # Who issued the form and a second report type, when the model read them.
    # Only overwritten with a value actually read, so a re-classify never blanks
    # what a person already has.
    if result.issuer:
        report.issuer = result.issuer
    if result.report_type_note:
        report.report_type_note = result.report_type_note

    job.status = models.ExtractionJobStatus.succeeded
    job.completed_at = datetime.now(timezone.utc)
    _finish_email_classification(
        db, job, attachment, resolved=bool(result.resolved_instrument_id and result.resolved_template_id)
    )
    db.commit()


def _run_translate_job(db: Session, job: models.ExtractionJob) -> None:
    """Translate one attachment and store the result for review. A document that
    is not Hebrew gets a `not_needed` record and nothing to review. A new
    translation replaces any earlier one, which is kept as history (superseded)."""
    attachment = db.get(models.Attachment, job.attachment_id)
    if attachment is None:
        _fail_own_job(db, job, "Attachment no longer exists.")
        return
    if attachment.report.status == models.ReportStatus.finalized:
        _fail_own_job(db, job, "Report was finalized after this job was submitted — translation discarded.")
        return

    include_pages = list((job.params or {}).get("include_pages") or [])
    # A readable text layer that is not Hebrew is decided without the model (see translate()); such a
    # job must not use up the daily cap, which counts model jobs.
    layer_share = text_layer_hebrew_share(attachment)
    no_model = (
        settings.model_calls_enabled
        and not include_pages
        and layer_share is not None
        and layer_share <= settings.hebrew_letter_threshold
    )
    try:
        result = run_translate(attachment, include_pages)
    except TranslationError as e:
        _fail_own_job(db, job, str(e))
        return

    if _was_cancelled(db, job_id := job.id) or not _own_job(db, job_id):  # the rollback expired `job`
        return
    # Re-read under a row lock after the slow call, like the other job kinds.
    report = attachment.report
    db.refresh(report, with_for_update=True)
    if report.status == models.ReportStatus.finalized:
        _fail_job(db, job, "Report was finalized while this translation was running — translation discarded.")
        return

    reread = bool((job.params or {}).get("reread"))
    for earlier in attachment.translations:
        # A re-read keeps the translation in force (accepted) until the new one is accepted, and only
        # replaces an earlier re-read translation still waiting for review.
        if reread and earlier.status != models.TranslationStatus.pending_review:
            continue
        if earlier.status != models.TranslationStatus.superseded:
            earlier.status = models.TranslationStatus.superseded

    if result is None and no_model:
        job.params = {**(job.params or {}), "model_called": False}
    if result is None:
        row = models.Translation(
            attachment_id=attachment.id,
            # A re-read that finds no Hebrew is history only, so the translation in force stays current.
            status=models.TranslationStatus.superseded if reread else models.TranslationStatus.not_needed,
            source_language="other",
            ignored_pages=[],
            included_pages=[],
            identifier_check={},
            notes=[],
            reader="model" if settings.model_calls_enabled else "stub",
        )
    else:
        original_text = ""
        try:
            with open(attachment.file_path, "rb") as f:
                original_text = extract_text(f.read())
        except OSError:
            pass
        intake_settings = db.get(models.ReportIntakeSettings, 1)
        skip_review = intake_settings is not None and not intake_settings.show_translation_review
        row = models.Translation(
            attachment_id=attachment.id,
            status=models.TranslationStatus.accepted if skip_review else models.TranslationStatus.pending_review,
            accepted_text=result.translated_text if skip_review else None,
            source_language=result.source_language,
            hebrew_share=result.hebrew_share,
            model_text=result.translated_text,
            ignored_pages=result.ignored_pages,
            included_pages=include_pages,
            identifier_check=identifier_check(result.identifiers, result.translated_text, original_text),
            notes=result.notes,
            reader=result.reader,
            # The model the translate call's response named; None when it named none or no
            # model read the document. Never the saved setting, which may have changed meanwhile.
            model=model_provider.actual_model_of("translate", model_provider.recorded_calls())
            if result.reader == "model" else None,
        )
    db.add(row)
    job.status = models.ExtractionJobStatus.succeeded
    job.completed_at = datetime.now(timezone.utc)
    db.commit()


def _run_extract_job(db: Session, job: models.ExtractionJob) -> None:
    attachment = db.get(models.Attachment, job.attachment_id)
    if attachment is None:
        _fail_own_job(db, job, "Attachment no longer exists.")
        return

    report = attachment.report
    if not report.template_id or not report.instrument_id:
        # Submitting this shouldn't be possible — the router checks the same
        # condition synchronously before ever enqueuing the job (§9) — but a
        # template could in principle be un-resolved between submit and
        # pickup (e.g. two attachments on the same report racing), so the
        # worker re-checks rather than trusting the state it was enqueued
        # under.
        _fail_own_job(db, job, "Report has no resolved instrument/template — classify and confirm a template first (§4).")
        return
    if report.status == models.ReportStatus.finalized:
        # Cheap early-out so a report finalized between submit and pickup
        # doesn't spend an API call — the router (extract_attachment) already
        # rejects this synchronously. Not sufficient on its own: the
        # authoritative re-check happens under a row lock after run_extract.
        _fail_own_job(db, job, "Report was finalized after this job was submitted — extraction discarded.")
        return

    template = report.applied_template
    snapshot = report.template_snapshot
    if template is None:
        _fail_own_job(db, job, "Report's selected template definition is missing.")
        return

    try:
        result = run_extract(attachment, template)
    except ExtractionError as e:
        _fail_own_job(db, job, str(e))
        return

    if _was_cancelled(db, job_id := job.id) or not _own_job(db, job_id):  # the rollback expired `job`
        return
    # The checks above ran *before* the slow extract call — a report can be
    # finalized, or moved to a different template (PATCH .../template), while
    # Claude is still working. Re-read it under a row lock and re-check before
    # writing anything: the lock holds off a concurrent finalize/confirm until
    # this job's commit, so nothing can change between this check and the
    # write below.
    db.refresh(report, with_for_update=True)
    if report.status == models.ReportStatus.finalized:
        _fail_job(db, job, "Report was finalized while this extraction was running — extraction discarded.")
        return
    if report.template_id != template.id or report.template_snapshot != snapshot:
        _fail_job(
            db, job, "Report's template changed while this extraction was running — extraction discarded; resubmit."
        )
        return

    instrument = db.get(models.Instrument, report.instrument_id)
    if instrument is not None:
        for fix in correct_serial_typos(result.extracted_fields, instrument.serial_number):
            logger.warning(
                "Extraction job %s: replaced %r in field %r with the instrument's serial", job.id, fix.found, fix.field
            )
    if (job.params or {}).get("preview"):
        # A re-read (issue #643): keep the reading on the job and write nothing to the report.
        job.field_confidences = result.field_confidences
        job.params = {
            **(job.params or {}),
            **prompt_fingerprint(template, _read_by("extract")),
            "preview_result": {
                "fields": result.extracted_fields,
                "report_date": result.report_date.isoformat() if result.report_date else None,
                "field_boxes": result.field_boxes or None,
            },
        }
        job.status = models.ExtractionJobStatus.succeeded
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        return
    report.extracted_fields = result.extracted_fields
    # A separate copy (JSONB gets a new object on assignment, but be explicit): later edits change
    # `extracted_fields` only.
    report.original_fields = dict(result.extracted_fields)
    report.field_boxes = (
        {"attachment_id": str(attachment.id), "boxes": result.field_boxes} if result.field_boxes else None
    )
    if result.report_date is not None:
        # Only overwrite with a date actually read off the document — when
        # none could be read, keep whatever the report already has (e.g. a
        # date the technician entered by hand) rather than blanking it.
        report.report_date = result.report_date
    report.status = models.ReportStatus.extracted
    job.field_confidences = result.field_confidences
    if template is not None:  # always true here: the template id was matched above
        job.params = {**(job.params or {}), **prompt_fingerprint(template, _read_by("extract"))}
    job.status = models.ExtractionJobStatus.succeeded
    job.completed_at = datetime.now(timezone.utc)
    set_email_job_state(job, None)
    db.commit()


def _read_by(task: model_provider.Task) -> str | None:
    """The model a job records for accuracy comparison: the one this job's `task` call
    reported (None when it named none: unknown). In stub mode, where no model is called,
    "stub"; with model calls on but no `task` call made, None, never a model from settings."""
    calls = model_provider.recorded_calls()
    if any(call.task == task for call in calls):
        return model_provider.actual_model_of(task, calls)
    return "stub" if not settings.model_calls_enabled else None


def _save_model_calls(db: Session, job_id, calls: list[model_provider.ModelCall]) -> None:
    """Keep each call this job made on the job: provider, task, requested model and level,
    and the model the response named. Kept whatever the outcome, so a discarded or failed
    result still shows what it ran on."""
    if not calls:
        return
    try:
        row = db.get(models.ExtractionJob, job_id, with_for_update=True, populate_existing=True)
        if row is not None and row.worker_id == current_worker_id():
            row.params = {**(row.params or {}), "model_calls": [call.to_json() for call in calls]}
            db.commit()
        else:
            db.rollback()
    except Exception:  # noqa: BLE001 - attribution must not take the worker down
        logger.exception("Could not save the model calls of job %s", job_id)
        db.rollback()


def process_one_job(db: Session) -> bool:
    """Claim and fully run the single oldest pending job, if there is one.
    Returns whether a job was found — the pytest suite loops on this
    (`while process_one_job(db): ...`) to drain the queue synchronously
    instead of racing a real sleep-based loop against test assertions."""
    job = _claim_next_job(db)
    if job is None:
        return False

    job_id, kind = job.id, job.kind
    attachment = db.get(models.Attachment, job.attachment_id)
    with bound_job(job_id, attachment.report_id if attachment else None, job.attachment_id):
        with _heartbeat(job_id):
            _run_claimed_job(db, job, job_id, kind)
    return True


def _run_claimed_job(db: Session, job: models.ExtractionJob, job_id, kind) -> None:
    """One claimed job, with its lifecycle in the log: started, then finished with
    the outcome and the time it took. The ids are bound by the caller, so every
    line here and below (the Claude call, a warning) carries them."""
    started_at = time.perf_counter()
    queued_for = (datetime.now(timezone.utc) - job.started_at).total_seconds() if job.started_at else 0.0
    logger.info("Job %s started (kind=%s, queued %.1fs)", job_id, kind.value, queued_for)
    approved_token = prompt_gate.approved_var.set(bool((job.params or {}).get("prompt_approved")))
    try:
        with model_provider.recording_calls() as calls:
            _run_job_body(db, job, job_id)
        _save_model_calls(db, job_id, calls)
    finally:
        prompt_gate.approved_var.reset(approved_token)
    outcome = "unknown"
    try:
        db.expire_all()
        finished = db.get(models.ExtractionJob, job_id)
        outcome = finished.status.value if finished is not None else "missing"
    except Exception:  # noqa: BLE001 - the summary line must not take the worker down
        pass
    logger.info("Job %s finished: %s in %.1fs", job_id, outcome, time.perf_counter() - started_at)


def _run_job_body(db: Session, job: models.ExtractionJob, job_id) -> None:
    kind = job.kind
    try:
        if job.kind == models.ExtractionJobKind.classify:
            _run_classify_job(db, job)
        elif job.kind == models.ExtractionJobKind.translate:
            _run_translate_job(db, job)
        else:
            _run_extract_job(db, job)
    except prompt_gate.PromptApprovalNeeded as pause:
        # VIEW_PROMPTS: park the job with the prompt for a person to read.
        db.rollback()
        parked = db.get(models.ExtractionJob, job_id) if _own_job(db, job_id) else None
        if parked is not None:
            parked.status = models.ExtractionJobStatus.awaiting_approval
            parked.prompt_preview = pause.preview
            db.commit()
    except Exception:  # noqa: BLE001 — a bug in this file must not wedge the queue
        logger.exception("Unhandled error processing extraction job %s (kind=%s)", job_id, kind)
        try:
            db.rollback()
            failed_job = db.get(models.ExtractionJob, job_id) if _own_job(db, job_id) else None
            if failed_job is not None:
                _fail_job(db, failed_job, "Worker crashed processing this job — see server logs.")
        except Exception:  # noqa: BLE001
            # The exception above wasn't just a bug in this file's own logic
            # — the session/connection itself is what's broken (a dropped
            # DB connection, a deadlock), so rollback()/get()/commit() can
            # raise too. That second failure must not escape and take the
            # whole worker process down with it (this used to be exactly
            # that: uncaught, it propagated out of process_one_job into
            # run_forever's bare loop and killed the process, silently
            # stranding every job submitted afterward in `pending` forever).
            # The job is left stuck in classifying/extracting; the next
            # worker startup's _recover_orphaned_jobs cleans it up.
            logger.exception(
                "Also failed to mark extraction job %s as failed after the error above — it will stay "
                "in-progress until the worker restarts and _recover_orphaned_jobs picks it up.",
                job_id,
            )
            try:
                db.rollback()  # release the job row, or the heartbeat thread waits on it
            except Exception:  # noqa: BLE001
                pass


def _worker_tick() -> bool:
    """One iteration of run_forever's loop, factored out so its crash
    resilience — the actual point of this function — can be unit-tested
    directly rather than only by way of the infinite loop, which (like
    reset_db.py's CLI entrypoint) isn't itself covered by tests. Catches
    everything, including SessionLocal() itself failing (e.g. the DB is
    down), so one bad tick can never take the whole worker process with it
    — this used to have no top-level handling at all, so any exception that
    reached here (not just a bug in one job's processing, which
    process_one_job already guards) killed run_forever's `while True` loop
    outright."""
    try:
        with SessionLocal() as db:
            return process_one_job(db)
    except Exception:  # noqa: BLE001
        logger.exception("Unhandled error in the worker's main loop — staying up and retrying rather than exiting.")
        return False


def _periodic_recovery() -> None:
    """Re-run orphan recovery while the worker is up, so a job whose worker died is
    failed within about a minute even when no worker restarts (a replica crashed,
    another kept running). Never takes the loop down."""
    try:
        with SessionLocal() as db:
            recovered = _recover_orphaned_jobs(db)
        if recovered:
            logger.warning("Recovered %d job(s) whose worker stopped sending heartbeats.", recovered)
    except Exception:  # noqa: BLE001
        logger.exception("Periodic orphan recovery failed — will retry.")


def _periodic_retention() -> None:
    """Delete old finished jobs (job_queue.prune_finished_jobs). Never takes the loop down."""
    try:
        with SessionLocal() as db:
            pruned = prune_finished_jobs(db)
        if pruned:
            logger.info("Pruned %d finished job(s) past the retention window.", pruned)
    except Exception:  # noqa: BLE001
        logger.exception("Job retention pass failed — will retry.")


def _start_uptime_beat() -> threading.Thread:
    """Refresh the uptime file every BEAT_INTERVAL_SECONDS from a daemon thread, so a long job in the
    main loop does not make the worker look gone."""
    stop = threading.Event()  # Event.wait rather than time.sleep: never set, it is only the timer

    def run() -> None:
        while not stop.wait(BEAT_INTERVAL_SECONDS):
            record_beat()

    thread = threading.Thread(target=run, name="uptime-beat", daemon=True)
    thread.start()
    return thread


def run_forever() -> None:
    """The actual `python -m app.worker` entry point: one dedicated process,
    one dedicated session per iteration, polling forever (§3). A fresh
    session per job (rather than one long-lived session for the process'
    whole life) keeps a stuck or errored job from poisoning every job after
    it with a half-open transaction."""
    configure_logging("worker")
    announce_debug_log()
    logger.info(
        "ServiceLedger worker %s starting (poll interval %.1fs, live_claude=%s)",
        current_worker_id(),
        settings.worker_poll_interval_seconds,
        settings.model_calls_enabled,
    )
    if (warning := settings.stub_mode_warning):
        logger.warning(warning)
    with SessionLocal() as db:
        recovered = _recover_orphaned_jobs(db)
    if recovered:
        logger.warning("Recovered %d job(s) left in-progress by a previous worker run.", recovered)

    record_start()  # the Admin screen's "worker up for N hours" notice reads this
    _start_uptime_beat()
    next_recovery = time.monotonic() + settings.worker_recovery_interval_seconds
    next_retention = time.monotonic()  # one pass right after startup
    while True:
        if not _worker_tick():
            time.sleep(settings.worker_poll_interval_seconds)
        if time.monotonic() >= next_recovery:
            next_recovery = time.monotonic() + settings.worker_recovery_interval_seconds
            _periodic_recovery()
        if time.monotonic() >= next_retention:
            next_retention = time.monotonic() + settings.worker_retention_interval_seconds
            _periodic_retention()


def run_once() -> int:
    """The on-demand entry point (`python -m app.worker --once`): work the queue until it has
    been empty for `worker_idle_exit_seconds`, then exit. Started by app/job_trigger.py each
    time a job is queued (and by a scheduled fallback run). Returns how many jobs it ran.

    Only one run works the queue at a time (job_queue.run_lock); a run that cannot get the lock
    exits at once with 0. Orphan recovery runs at the start and pruning once before the run ends,
    since there is no long-lived loop to do them on a timer."""
    configure_logging("worker")
    announce_debug_log()
    settings = get_settings()
    if (warning := settings.stub_mode_warning):
        logger.warning(warning)
    with run_lock(settings.worker_run_lock_wait_seconds) as got:
        if not got:
            logger.info("Another worker run is already working the queue; this one exits.")
            return 0
        logger.info(
            "ServiceLedger worker %s run starting (exits after %.0fs idle, live_claude=%s)",
            current_worker_id(),
            settings.worker_idle_exit_seconds,
            settings.model_calls_enabled,
        )
        _periodic_recovery()
        ran = 0
        run_started = time.monotonic()
        idle_since = run_started
        pruned = False
        next_recovery = run_started + settings.worker_recovery_interval_seconds
        while True:
            if settings.worker_max_run_seconds and time.monotonic() - run_started >= settings.worker_max_run_seconds:
                # Stay well inside the platform's run timeout (replicaTimeout): stop claiming, so no job is
                # cut off half done. What is still pending waits for the next trigger or the scheduled run.
                logger.warning("Worker run reached its %.0fs limit; exiting.", settings.worker_max_run_seconds)
                break
            if _worker_tick():
                ran += 1
                idle_since = time.monotonic()
            elif time.monotonic() - idle_since >= settings.worker_idle_exit_seconds:
                if pruned:
                    break
                # Prune first, then look at the queue once more before leaving: the prune can be slow, and
                # a run started for a job queued meanwhile gives up waiting for the lock after a few seconds.
                _periodic_retention()
                pruned = True
                continue
            else:
                time.sleep(settings.worker_poll_interval_seconds)
            if time.monotonic() >= next_recovery:
                next_recovery = time.monotonic() + settings.worker_recovery_interval_seconds
                _periodic_recovery()
        logger.info("Worker run finished: %d job(s) processed, queue idle.", ran)
        return ran


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ServiceLedger extraction worker")
    parser.add_argument(
        "--once",
        action="store_true",
        help="work the queue until it is idle, then exit (on-demand runs) instead of polling forever",
    )
    args = parser.parse_args()
    if args.once:
        run_once()
    else:
        run_forever()
