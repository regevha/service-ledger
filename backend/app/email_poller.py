"""Poll email independently of whether the document worker is running."""
from __future__ import annotations

import argparse
import logging
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import exists, select, text
from sqlalchemy.orm import selectinload

from app import models
from app.config import Settings, get_settings
from app.db import SessionLocal, engine
from app.job_trigger import notify_job_queued
from app.services.email_intake import (
    clean_paths,
    compose_receipt,
    find_sender,
    process_message,
    prune_log,
    retry_waiting,
    sender_receives_receipts,
)
from app.services.gmail_api import GmailCredentials, GmailReconnectRequired
from app.services.intake_health import PollTrigger, automatic_poll_due, record_check
from app.services.mail_sender import create_sender
from app.services.mailbox import create_mailbox
from app.services.receipt_unsubscribe import issue_link
from app.trace import configure_logging

logger = logging.getLogger(__name__)
_POLL_LOCK = 1502316810
_REPLY_SUBJECT = "ServiceLedger email intake"
_RECEIPT_WAIT_SECONDS = 8
_WATCH_SETTINGS_REFRESH_SECONDS = 5


class IncompletePoll(RuntimeError):
    """A poll left mail unprocessed on purpose so the next attempt can retry it."""

    def __init__(self, message: str, *, error_code: str = "incomplete"):
        super().__init__(message)
        self.error_code = error_code


class PollInProgress(RuntimeError):
    """Another process holds the mailbox lock."""


def _clear_receipt_metadata(message: models.IntakeMessage) -> None:
    message.reply_subject = message.reply_to_message_id = None
    message.reply_thread_id = None
    for entry in message.files:
        entry.receipt_filename = None


def _receipts_waiting_for_reading() -> bool:
    with SessionLocal() as db:
        return bool(db.scalar(select(exists().where(
            models.IntakeFile.message_id == models.IntakeMessage.id,
            models.IntakeMessage.reply_status == models.IntakeReplyStatus.pending,
            models.IntakeFile.read_state == models.IntakeReadState.queued,
        ))))


def _wait_for_receipt_details() -> None:
    # Give the worker one shared window per batch. Each check opens a fresh
    # transaction so a completed read is visible without holding a DB session idle.
    deadline = time.monotonic() + _RECEIPT_WAIT_SECONDS
    while _receipts_waiting_for_reading():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(0.5, remaining))


def _send_replies(settings: Settings) -> None:
    if settings.model_calls_enabled:
        _wait_for_receipt_details()
    with SessionLocal() as db:
        report_loader = selectinload(models.IntakeMessage.files).selectinload(models.IntakeFile.report)
        pending = db.scalars(
            select(models.IntakeMessage)
            .where(models.IntakeMessage.reply_status == models.IntakeReplyStatus.pending)
            .options(report_loader.selectinload(models.Report.template),
                     report_loader.selectinload(models.Report.instrument))
            .order_by(models.IntakeMessage.handled_at, models.IntakeMessage.id)
            .limit(50)
        ).all()
        if not pending:
            return
        sender = create_sender(settings)
        attempted = failed = False
        domain = settings.email_intake_address.rsplit("@", 1)[-1] or "serviceledger.invalid"
        for message in pending:
            assert message.sender_address is not None  # Enforced by the pending-reply constraint.
            if not sender_receives_receipts(db, find_sender(db, message.sender_address)):
                message.reply_status = models.IntakeReplyStatus.none
                _clear_receipt_metadata(message)
                db.commit()
                continue
            # A deterministic Message-ID makes a retry recognizable. An ambiguous
            # provider disconnect can still cause a duplicate receipt.
            message_id = f"<sl-intake-{message.message_key}@{domain}>"
            message.reply_attempts += 1
            attempted = True
            try:
                subject = message.reply_subject or _REPLY_SUBJECT
                if message.reply_subject and not re.match(r"^re\s*:", subject, re.IGNORECASE):
                    subject = f"Re: {subject}"
                unsubscribe_url = issue_link(db, message.sender_address, settings)
                plain, html, unsubscribe = compose_receipt(message, settings, unsubscribe_url)
                sender.send(message.sender_address, subject, plain, message_id, html=html,
                            parent_id=message.reply_to_message_id, unsubscribe=unsubscribe,
                            thread_id=message.reply_thread_id)
            except GmailReconnectRequired:
                db.rollback()
                record_check("receipt", "gmail_reconnect")
                return
            except Exception:
                failed = True
                logger.warning("Email intake notification failed for message %s.", message.id)
                if message.reply_attempts >= 3:
                    message.reply_status = models.IntakeReplyStatus.failed
            else:
                message.reply_status = models.IntakeReplyStatus.sent
                message.reply_sent_at = datetime.now(timezone.utc)
            if message.reply_status != models.IntakeReplyStatus.pending:
                _clear_receipt_metadata(message)
            db.commit()
    if attempted:
        record_check("receipt", "receipt_failed" if failed else None)


def mailbox_setup_error(settings: Settings) -> str | None:
    if settings.email_mailbox != "folder":
        if not settings.imap_intake_allowed:
            return "Configure SHARED_PASSWORD before enabling a live inbox."
        if not settings.email_trusted_authserv_id.strip():
            return "Configure EMAIL_TRUSTED_AUTHSERV_ID before enabling a live inbox."
        address = settings.email_intake_address.strip().lower()
        if "@" not in address or address == "intake@example.invalid":
            return "Configure EMAIL_INTAKE_ADDRESS for the dedicated mailbox."
    if (settings.email_mailbox == "gmail") != (settings.email_sender == "gmail"):
        return "Use Gmail API for both the inbox and receipt delivery."
    if settings.email_mailbox == "gmail":
        try:
            GmailCredentials.from_settings(settings)
        except ValueError:
            return "Configure EMAIL_GMAIL_OAUTH for the dedicated Gmail mailbox."
    if settings.email_mailbox == "imap" or settings.email_sender == "smtp":
        if not settings.email_username.get_secret_value() or not settings.email_app_password.get_secret_value():
            return "Configure EMAIL_USERNAME and EMAIL_APP_PASSWORD for the dedicated mailbox."
    return None


def poll_once(*, report_busy: bool = False, trigger: PollTrigger = "manual", scheduled: bool = False) -> int:
    """Return the number of messages committed and acknowledged in this pass."""
    settings = get_settings()
    if not settings.email_intake_enabled:
        return 0
    # A session-level lock survives per-message commits. The report worker uses
    # a different lock and is free to process committed jobs during a poll.
    with engine.connect() as lock:
        obtained = lock.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": _POLL_LOCK})
        lock.commit()
        if not obtained:
            if report_busy:
                raise PollInProgress
            return 0
        try:
            if trigger == "automatic":
                with SessionLocal() as db:
                    if not automatic_poll_due(db, settings.email_poll_interval_seconds, scheduled=scheduled):
                        return 0
            setup_error = mailbox_setup_error(settings)
            if setup_error:
                record_check(trigger, "configuration")
                raise RuntimeError(setup_error)
            try:
                handled = _poll_mailbox(settings)
            except IncompletePoll as exc:
                record_check(trigger, exc.error_code)
                raise
            except Exception:
                record_check(trigger, "poll_failed")
                raise
            record_check(trigger)
            logger.info("Email intake poll handled %s message(s).", handled)
            return handled
        finally:
            lock.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": _POLL_LOCK})
            lock.commit()


def _poll_mailbox(settings: Settings) -> int:
    handled = 0
    incomplete = False
    mailbox_failed = False
    needs_reconnect = False
    try:
        with create_mailbox(settings) as mailbox:
            for incoming in mailbox.fetch():
                paths: list[Path] = []
                commit_started = False
                try:
                    with SessionLocal() as db:
                        queued = process_message(db, incoming, settings, paths)
                        db.flush()
                        commit_started = True
                        db.commit()
                except Exception as exc:
                    # A broken connection can obscure a successful COMMIT.
                    # Keep the scan in that case and let replay consult the DB.
                    if not commit_started:
                        clean_paths(paths)
                    incomplete = True
                    logger.error("Email intake message was left in the mailbox (%s).", type(exc).__name__)
                    continue
                if queued:
                    notify_job_queued()
                try:
                    mailbox.acknowledge(incoming.ref)
                    handled += 1
                except GmailReconnectRequired:
                    raise
                except Exception:
                    incomplete = True
                    logger.warning("A committed email could not be acknowledged. It will be retried.")
    except GmailReconnectRequired:
        incomplete = needs_reconnect = True
    except Exception as exc:
        incomplete = True
        mailbox_failed = True
        logger.error("Email intake could not read the mailbox (%s).", type(exc).__name__)

    with SessionLocal() as db:
        queued = retry_waiting(db)
        prune_log(db, settings.email_log_retention_days)
        db.commit()
    if queued:
        notify_job_queued()
    if not needs_reconnect:
        _send_replies(settings)
    if needs_reconnect:
        raise IncompletePoll("The Gmail mailbox needs to be reconnected.", error_code="gmail_reconnect")
    if incomplete:
        raise IncompletePoll("Email intake left one or more items for retry.",
                             error_code="mailbox_unavailable" if mailbox_failed else "incomplete")
    return handled


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="Check the mailbox once (default).")
    mode.add_argument("--watch", action="store_true", help="Poll continuously for local demos.")
    mode.add_argument("--scheduled", action="store_true", help="Check once from an automatic scheduler.")
    args = parser.parse_args()
    configure_logging("email-intake")
    settings = get_settings()
    if not settings.email_intake_enabled:
        logger.info("Email intake is disabled.")
        return
    trigger: PollTrigger = "automatic" if args.watch or args.scheduled else "manual"
    while True:
        try:
            poll_once(trigger=trigger, scheduled=args.scheduled)
        except IncompletePoll as exc:
            logger.warning("%s", exc)
            if not args.watch:
                raise SystemExit(1) from None
        if not args.watch:
            return
        time.sleep(min(_WATCH_SETTINGS_REFRESH_SECONDS, settings.email_poll_interval_seconds))


if __name__ == "__main__":
    main()
