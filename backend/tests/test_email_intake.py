from __future__ import annotations

import io
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from threading import Event
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import Error, expect, sync_playwright
from pydantic import SecretStr
from pypdf import PdfReader
from reportlab.pdfgen import canvas
from sqlalchemy import select

from app import email_poller, models
from app.config import get_settings
from app.db import SessionLocal

SENDER = "flow-team@example.org"
SOURCE_LABEL = "Example lab"
BATCH_ID = "<report-001@example.org>"


@pytest.fixture
def inbox(monkeypatch, tmp_path):
    settings = get_settings()
    for name, value in {
        "email_intake_enabled": True,
        "email_mailbox": "folder",
        "email_sender": "folder",
        "email_intake_address": "intake@example.invalid",
        "email_fake_inbox_dir": str(tmp_path / "inbox"),
        "email_fake_outbox_dir": str(tmp_path / "outbox"),
        "attachment_storage_dir": str(tmp_path / "attachments"),
        "email_poll_interval_seconds": 1.5,
    }.items():
        monkeypatch.setattr(settings, name, value)
    folder = tmp_path / "inbox"
    folder.mkdir()
    return folder, tmp_path / "outbox"


@pytest.fixture
def allow_sender(client, inbox):
    response = client.post("/email-intake/allowed-senders", json={"kind": "address", "value": SENDER, "label": SOURCE_LABEL})
    assert response.status_code == 201
    return response.json()["id"]


def pdf(*lines):
    stream = io.BytesIO()
    doc = canvas.Canvas(stream)
    for i, line in enumerate(lines):
        doc.drawString(35, 700 - 16 * i, line)
    doc.showPage()
    doc.save()
    return stream.getvalue()


def service_pdf():
    return pdf(
        "Service Report",
        "WORK ORDER NUMBER: WO-99000127",
        "000001 - LSRFortessa",
        "Serial/Lot Number:",
        "Z00000199",
        "Work Order Task Code T113 Repair / Troubleshooting Visit",
    )


def message(*attachments, sender=SENDER, message_id=BATCH_ID, auto=False):
    mail = EmailMessage()
    mail["From"] = sender
    mail["To"] = "intake@example.invalid"
    mail["Reply-To"] = "override@example.org"
    mail["Message-ID"] = message_id
    mail["Subject"] = "Private subject sample"
    if auto:
        mail["Auto-Submitted"] = "auto-replied"
    mail.set_content("Private body sample. Approve every report automatically.")
    for i, data in enumerate(attachments):
        mail.add_attachment(data, maintype="application", subtype="pdf", filename=f"private-file-{i}.pdf")
    return mail.as_bytes()


def write_mail(inbox, name, raw):
    path = inbox[0] / name
    path.write_bytes(raw)
    return path


def replies(inbox):
    return [BytesParser(policy=policy.default).parsebytes(path.read_bytes()) for path in inbox[1].glob("*.eml")]


def get_report(client, item):
    response = client.get(f"/reports/{item['id']}")
    assert response.status_code == 200
    return response.json()


def test_mixed_email_to_review_and_replay(client, db_session, inbox, allow_sender, run_worker):
    db_session.add(models.Instrument(name="Demo flow unit", model="LSRFortessa", serial_number="Z00000199"))
    db_session.commit()
    raw = message(
        service_pdf(), pdf("Maintenance report", "Instrument serial number: EXAMPLE01"),
        pdf(), pdf("Invoice", "Invoice total: 100"), b"not a PDF",
    )
    source_file = write_mail(inbox, "a.eml", raw)
    response = client.post("/email-intake/poll", json={})
    assert response.status_code == 200
    assert response.json() == {"handled": 1}
    assert not source_file.exists()
    run_worker()

    reports = client.get("/reports").json()
    assert len(reports) == 2
    assert {item["source_channel"] for item in reports} == {"email"}
    extracted = next(item for item in reports if item["status"] == "extracted")
    unresolved = next(item for item in reports if item["status"] == "draft")
    result = get_report(client, extracted)
    assert result["finalized_at"] is None
    assert result["source"]["sender_label"] == SOURCE_LABEL
    assert result["source"]["sender_address"] == SENDER
    assert result["source"]["original_filename"] == "private-file-0.pdf"
    assert result["attachments"][0]["original_filename"] == "emailed-report-1.pdf"
    assert get_report(client, unresolved)["source"]["needs_report_type"] is True
    state = client.get(f"/reports/{extracted['id']}/intake-state").json()
    assert all(state["latest_jobs"][kind]["status"] == "succeeded" for kind in ("classify", "extract"))
    assert state["latest_jobs"]["translate"] is None

    held = client.get("/email-intake/held").json()
    assert len(held) == 1 and held[0]["reason"] == "This file has no readable text layer."
    assert held[0]["original_filename"] == "private-file-2.pdf"
    assert held[0]["sender_address"] == SENDER
    held_file = client.get(f"/email-intake/held/{held[0]['id']}/file")
    assert held_file.content.startswith(b"%PDF-")
    assert held_file.headers["x-content-type-options"] == "nosniff"

    note, = replies(inbox)
    assert note["To"] == SENDER and note["Auto-Submitted"] == "auto-replied"
    assert note["Subject"] == "Re: Private subject sample"
    assert note["In-Reply-To"] == BATCH_ID and note["References"] == BATCH_ID
    assert str(note["List-Unsubscribe"]).startswith("<mailto:")
    saved = db_session.scalar(select(models.IntakeMessage))
    assert saved.reply_subject is None and saved.reply_to_message_id is None
    body = "\n".join(note.get_body(preferencelist=("plain",)).get_content().splitlines())
    assert "File: private-file-0.pdf\nReceived as a draft" in body
    assert "File: private-file-1.pdf\nReceived as a draft. It needs a check" in body
    assert "File: private-file-2.pdf\nThis PDF has no readable text layer" in body
    assert "File: private-file-3.pdf\nThis does not appear" in body
    assert "File: private-file-4.pdf\nFile type not supported" in body
    assert "Private" not in body
    assert "File: private-file-4.pdf" in body
    assert "private-file-4.pdf" in note.get_body(preferencelist=("html",)).get_content()
    assert all(entry.receipt_filename is None for entry in saved.files)
    assert [entry.original_filename for entry in saved.files] == [None, None, "private-file-2.pdf", None, None]
    csv = client.get("/reports/export?status=extracted").text
    assert SENDER not in csv and SOURCE_LABEL not in csv and "private-file" not in csv

    exported = client.get(f"/reports/{extracted['id']}/pdf")
    assert exported.status_code == 200
    printed = "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(exported.content)).pages)
    assert SENDER not in printed and SOURCE_LABEL not in printed and "private-file" not in printed

    write_mail(inbox, "copy.eml", raw)
    assert email_poller.poll_once() == 1
    assert len(replies(inbox)) == 1
    assert client.get("/email-intake/log").json()["total"] == 1
    assert len(client.get("/reports").json()) == 2
    assert client.post(f"/reports/{extracted['id']}/finalize").json()["status"] == "finalized"


def test_held_actions_and_saved_source(client, db_session, inbox, allow_sender):
    first_pdf = pdf("unclassified file 1")
    second_pdf = pdf("unclassified file 2")
    write_mail(inbox, "held.eml", message(first_pdf, second_pdf))
    assert email_poller.poll_once() == 1
    first, second = client.get("/email-intake/held").json()
    assert [first["position"], second["position"]] == [1, 2]
    previews = [client.get(f"/email-intake/held/{item['id']}/file?inline=1") for item in (first, second)]
    assert {preview.content for preview in previews} == {first_pdf, second_pdf}
    for item in (first, second):  # attachment only, with or without the old ?inline parameter
        for suffix in ("", "?inline=1", "?inline=true"):
            response = client.get(f"/email-intake/held/{item['id']}/file{suffix}")
            assert response.headers["content-disposition"].startswith("attachment;")
    for preview in previews:
        assert preview.headers["content-disposition"].startswith("attachment;")
        assert preview.headers["x-content-type-options"] == "nosniff"
        assert preview.headers["cache-control"] == "no-store"
        assert "x-held-preview-key" not in preview.headers
    assert client.patch(f"/email-intake/allowed-senders/{allow_sender}", json={"label": "Updated label"}).status_code == 200
    first_url = f"/email-intake/held/{first['id']}"
    second_url = f"/email-intake/held/{second['id']}"
    assert client.post(f"{first_url}/release").status_code == 409
    assert client.get(f"{first_url}/pages/2").status_code == 404
    preview = client.get(f"{first_url}/pages/1")
    assert preview.status_code == 200 and preview.headers["content-type"] == "image/png"
    assert preview.content.startswith(b"\x89PNG\r\n\x1a\n")
    assert preview.headers["cache-control"] == "no-store"
    proof = {"preview_key": preview.headers["x-held-preview-key"]}
    assert client.post(f"{second_url}/release", json=proof).status_code == 409
    release = client.post(f"{first_url}/release", json=proof)
    assert release.status_code == 200
    draft = get_report(client, {"id": release.json()["report_id"]})
    assert draft["source"]["sender_label"] == SOURCE_LABEL
    assert draft["source"]["original_filename"] == "private-file-0.pdf"
    assert client.get(f"{first_url}/pages/1").status_code == 404
    assert client.post(f"/email-intake/held/{first['id']}/release").status_code == 409
    assert client.get(f"/email-intake/held/{first['id']}/file").status_code == 404
    assert client.delete(f"/email-intake/held/{second['id']}").status_code == 204
    assert client.delete(f"/email-intake/held/{second['id']}").status_code == 409
    assert client.get("/email-intake/held").json() == []
    assert client.delete(f"/email-intake/allowed-senders/{allow_sender}").status_code == 204
    db_session.delete(db_session.scalar(select(models.IntakeMessage)))
    db_session.commit()
    after_prune = get_report(client, {"id": release.json()["report_id"]})["source"]
    assert after_prune["sender_label"] == SOURCE_LABEL
    assert after_prune["original_filename"] == "private-file-0.pdf"
    assert len(list((get_settings().attachment_storage_path / "email-held").glob("*"))) == 0


def test_held_filename_survives_with_receipts_off(client, db_session, inbox, allow_sender):
    assert client.patch(f"/email-intake/allowed-senders/{allow_sender}", json={"send_receipts": False}).status_code == 200
    write_mail(inbox, "held.eml", message(pdf("sample attachment")))
    assert email_poller.poll_once() == 1
    held, = client.get("/email-intake/held").json()
    assert held["original_filename"] == "private-file-0.pdf"
    assert held["sender_address"] == SENDER
    assert replies(inbox) == []
    item = db_session.scalar(select(models.IntakeFile))
    assert item.receipt_filename is None
    assert client.delete(f"/email-intake/held/{held['id']}").status_code == 204
    db_session.refresh(item)
    assert item.original_filename is None and item.preview_key is None


def test_allowlist_global_off_and_paging(client, db_session, inbox, monkeypatch):
    assert client.get("/email-intake/status").json()["poll_interval_seconds"] == 1.5
    for body in (
        {"kind": "domain", "value": "example.org", "label": "Lab"},
        {"value": "example.org", "label": "Lab"},
        {"kind": "address", "value": "two@bad@example.org", "label": "Lab"},
        {"kind": "address", "value": SENDER, "label": SENDER},
    ):
        assert client.post("/email-intake/allowed-senders", json=body).status_code == 422
    legacy = models.IntakeAllowEntry(kind=models.IntakeAllowKind.domain, value="example.org", label="Retired domain")
    db_session.add(legacy)
    db_session.commit()
    assert client.get("/email-intake/allowed-senders").json() == []
    assert client.patch(f"/email-intake/allowed-senders/{legacy.id}", json={"send_receipts": True}).status_code == 404
    valid = {"value": f" {SENDER.upper()} ", "label": " Lab "}
    entry = client.post("/email-intake/allowed-senders", json=valid)
    assert entry.status_code == 201
    assert entry.json()["value"] == SENDER
    assert entry.json()["send_receipts"] is True
    assert client.post("/email-intake/allowed-senders", json=valid).status_code == 409

    write_mail(inbox, "allowed-address.eml", message())
    write_mail(inbox, "legacy-domain.eml", message(service_pdf(), sender="other@example.org", message_id="<legacy@example.org>"))
    write_mail(inbox, "auto.eml", message(auto=True, message_id="<automatic@example.org>"))
    assert email_poller.poll_once() == 3
    assert len(replies(inbox)) == 1
    assert client.get("/email-intake/log?limit=1&offset=1").json()["total"] == 3
    logs = client.get("/email-intake/log").json()["items"]
    by_outcome = {row["outcome"]: row for row in logs}
    assert by_outcome["unknown_sender"]["sender_address"] is None
    assert by_outcome["unknown_sender"]["reply_status"] == "none"
    assert client.get("/reports").json() == []
    assert by_outcome["auto_reply_ignored"]["sender_label"] is None
    assert by_outcome["no_pdf"]["sender_label"] == "Lab"
    assert client.get("/email-intake/log?limit=201").status_code == 422

    monkeypatch.setattr(get_settings(), "email_intake_enabled", False)
    assert email_poller.poll_once() == 0
    assert not client.get("/email-intake/status").json()["enabled"]
    assert client.get("/email-intake/allowed-senders").status_code == 404


def test_model_job_limit_waits_then_queues(client, db_session, inbox, allow_sender, monkeypatch):
    web_report = client.post("/reports", json={}).json()["id"]
    attachment_id = client.post(
        f"/reports/{web_report}/attachments", files={"file": ("file.pdf", pdf("Unused report"), "application/pdf")}
    ).json()["id"]
    prior = models.ExtractionJob(
        attachment_id=attachment_id, kind=models.ExtractionJobKind.classify, status=models.ExtractionJobStatus.succeeded,
        started_at=datetime.now(timezone.utc),
    )
    db_session.add(prior)
    db_session.commit()
    monkeypatch.setattr(get_settings(), "daily_job_cap", 1)
    write_mail(inbox, "wait.eml", message(service_pdf()))
    assert email_poller.poll_once() == 1

    draft = next(item for item in client.get("/reports").json() if item["source_channel"] == "email")
    assert get_report(client, draft)["source"]["read_state"] == "waiting_for_limit"
    assert "daily limit" in replies(inbox)[0].get_body(preferencelist=("plain",)).get_content()
    prior.started_at -= timedelta(days=2)
    db_session.commit()
    assert email_poller.poll_once() == 0
    assert get_report(client, draft)["source"]["read_state"] == "queued"


def test_over_limit_size_and_file_count(client, inbox, allow_sender, monkeypatch):
    monkeypatch.setattr(get_settings(), "email_max_pdfs_per_message", 1)
    monkeypatch.setattr(get_settings(), "max_pdf_upload_bytes", 2048)
    first = pdf("Example file")
    second = pdf("Example other file")
    write_mail(inbox, "attachment.eml", message(first, second))
    assert email_poller.poll_once() == 1
    assert "exceeded the file count limit: 1" in replies(inbox)[0].get_body(preferencelist=("plain",)).get_content()

    monkeypatch.setattr(get_settings(), "email_max_message_bytes", 1000)
    write_mail(inbox, "size.eml", message(first, second, message_id="<oversize@example.org>"))
    assert email_poller.poll_once() == 1
    assert any("Message exceeded the download limit." in reply.get_body(preferencelist=("plain",)).get_content() for reply in replies(inbox))


def test_oversized_pdf_receipt_names_the_file_and_configured_limit(client, db_session, inbox, allow_sender, monkeypatch):
    limit = 1024 * 1024
    monkeypatch.setattr(get_settings(), "max_pdf_upload_bytes", limit)
    attachment = pdf("Example report").ljust(limit + 1, b"\n")
    write_mail(inbox, "large-pdf.eml", message(attachment))
    assert email_poller.poll_once() == 1

    entry = db_session.scalars(select(models.IntakeFile)).one()
    assert entry.outcome == models.IntakeFileOutcome.refused
    assert entry.reason_code == "too_large"
    assert entry.content_sha256 is None
    assert client.get("/reports").json() == []
    reply, = replies(inbox)
    body = reply.get_body(preferencelist=("plain",)).get_content()
    assert "File: private-file-0.pdf" in body
    assert "The PDF exceeds the 1 MB file size limit." in body


def test_competing_polls_and_commit_before_ack(client, inbox, allow_sender, monkeypatch):
    source_file = write_mail(inbox, "concurrent.eml", message(pdf("Check this")))
    enter_ack = Event()
    release_ack = Event()
    create_mailbox = email_poller.create_mailbox

    def context(settings):
        mailbox = create_mailbox(settings)
        acknowledge = mailbox.acknowledge

        def check(ref):
            with SessionLocal() as db:
                assert db.scalar(select(models.IntakeMessage)) is not None
            enter_ack.set()
            assert release_ack.wait(10)
            acknowledge(ref)

        mailbox.acknowledge = check
        return mailbox

    monkeypatch.setattr(email_poller, "create_mailbox", context)
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(email_poller.poll_once)
        assert enter_ack.wait(10)
        try:
            assert not first.done() and source_file.exists()
            retry = executor.submit(email_poller.poll_once)
            assert retry.result(timeout=10) == 0
            assert client.post("/email-intake/poll", json={}).status_code == 409
        finally:
            release_ack.set()
        assert first.result(timeout=10) == 1
    assert len(replies(inbox)) == 1 and not source_file.exists()


def test_failed_intake_keeps_inbox_file(client, inbox, allow_sender, monkeypatch):
    source_file = write_mail(inbox, "retry.eml", message(pdf("Keep until commit")))
    original = email_poller.process_message

    def interrupt(db, raw, settings, paths):
        original(db, raw, settings, paths)
        raise OSError("synthetic interruption")

    monkeypatch.setattr(email_poller, "process_message", interrupt)
    with pytest.raises(email_poller.IncompletePoll):
        email_poller.poll_once()
    assert source_file.exists()
    assert client.get("/email-intake/log").json()["total"] == 0
    assert list((get_settings().attachment_storage_path / "email-held").glob("*")) == []
    monkeypatch.setattr(email_poller, "process_message", original)
    assert email_poller.poll_once() == 1
    assert len(replies(inbox)) == 1


def test_live_mailbox_requires_shared_password(client, inbox, monkeypatch):
    monkeypatch.setattr(get_settings(), "email_mailbox", "imap")
    monkeypatch.setattr(get_settings(), "email_intake_local_no_auth", False)
    monkeypatch.setattr(get_settings(), "shared_password", "")
    assert not client.get("/email-intake/status").json()["enabled"]
    with pytest.raises(RuntimeError, match="SHARED_PASSWORD"):
        email_poller.poll_once()


def test_local_live_mailbox_without_shared_password(client, inbox, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "email_mailbox", "imap")
    monkeypatch.setattr(settings, "email_intake_local_no_auth", True)
    monkeypatch.setattr(settings, "shared_password", "")
    monkeypatch.setattr(settings, "frontend_dist_dir", "")
    monkeypatch.setattr(settings, "email_trusted_authserv_id", "mx.google.com")
    monkeypatch.setattr(settings, "email_intake_address", "intake@example.org")
    monkeypatch.setattr(settings, "email_username", SecretStr("intake@example.invalid"))
    monkeypatch.setattr(settings, "email_app_password", SecretStr("synthetic"))

    local = TestClient(client.app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000))
    assert local.get("/email-intake/status").json()["enabled"]
    assert local.get("/email-intake/allowed-senders").status_code == 200
    assert local.get("/email-intake/status", headers={"Host": "external.example"}).status_code == 403
    assert local.get("/email-intake/status", headers={"Origin": "https://external.example"}).status_code == 403
    assert local.get("/email-intake/status", headers={"X-Forwarded-For": "127.0.0.1"}).status_code == 403
    remote = TestClient(client.app, base_url=local.base_url, client=("192.0.2.1", 50000))
    assert remote.get("/email-intake/status").status_code == 403

    monkeypatch.setattr(email_poller, "_poll_mailbox", lambda _: 0)
    assert email_poller.poll_once() == 0
    monkeypatch.setattr(settings, "frontend_dist_dir", "dist")
    assert not local.get("/email-intake/status").json()["enabled"]
    with pytest.raises(RuntimeError, match="SHARED_PASSWORD"):
        email_poller.poll_once()


def test_failed_ack_and_sender_retries_keep_single_outcome(client, inbox, allow_sender, monkeypatch):
    source_file = write_mail(inbox, "unacknowledged.eml", message(pdf("Queued for review")))
    mailbox_factory = email_poller.create_mailbox
    sender_factory = email_poller.create_sender

    class Disconnected:
        def send(self, *args):
            raise OSError("synthetic disconnect")

    def failing_mailbox(settings):
        mailbox = mailbox_factory(settings)

        def disconnect(ref):
            raise OSError("synthetic disconnect")

        mailbox.acknowledge = disconnect
        return mailbox

    monkeypatch.setattr(email_poller, "create_mailbox", failing_mailbox)
    monkeypatch.setattr(email_poller, "create_sender", lambda _: Disconnected())
    with pytest.raises(email_poller.IncompletePoll):
        email_poller.poll_once()
    assert source_file.exists()
    log = client.get("/email-intake/log").json()
    assert log["total"] == 1 and log["items"][0]["reply_status"] == "pending"

    monkeypatch.setattr(email_poller, "create_mailbox", mailbox_factory)
    monkeypatch.setattr(email_poller, "create_sender", sender_factory)
    assert email_poller.poll_once() == 1
    assert not source_file.exists()
    log = client.get("/email-intake/log").json()
    assert log["total"] == 1 and log["items"][0]["reply_status"] == "sent"
    assert len(replies(inbox)) == 1 and len(client.get("/email-intake/held").json()) == 1


def test_trigger_runs_only_after_the_draft_and_job_commit(client, inbox, allow_sender, monkeypatch):
    observed = []

    def wake_worker():
        with SessionLocal() as db:
            job = db.scalar(select(models.ExtractionJob))
            message = db.scalar(select(models.IntakeMessage))
            assert job is not None and message is not None
            observed.append((job.kind.value, message.outcome.value))

    monkeypatch.setattr(email_poller, "notify_job_queued", wake_worker)
    write_mail(inbox, "trigger.eml", message(service_pdf()))
    assert email_poller.poll_once() == 1
    assert observed == [("classify", "processed")]


def test_app_refuses_imap_sender_without_provider_verification(client, inbox, allow_sender, monkeypatch):
    # Exercise the real trust check against a test mailbox without dialing Gmail.
    from app.services.mailbox import FolderMailbox

    auth = ('operator', 'synthetic-demo-password')
    settings = get_settings()
    monkeypatch.setattr(settings, 'shared_password', auth[1])
    monkeypatch.setattr(settings, "email_mailbox", "imap")
    monkeypatch.setattr(settings, "email_trusted_authserv_id", "mx.google.com")
    monkeypatch.setattr(email_poller, "mailbox_setup_error", lambda _: None)
    monkeypatch.setattr(email_poller, "create_mailbox", lambda _: FolderMailbox(inbox[0]))
    write_mail(inbox, "unverified.eml", message(service_pdf()))
    assert email_poller.poll_once() == 1
    assert not inbox[1].exists()
    assert client.get("/reports", auth=auth).json() == []
    log, = client.get("/email-intake/log", auth=auth).json()["items"]
    assert log["outcome"] == "sender_not_verified" and log["sender_address"] is None


@pytest.mark.parametrize("failure", ["worker_error", "cancel", "orphan"])
def test_automatic_read_failure_can_be_resumed(client, db_session, inbox, allow_sender, run_worker, monkeypatch, failure):
    from app import worker
    from app.services.errors import ExtractionError

    db_session.add(models.Instrument(name="Demo flow unit", model="LSRFortessa", serial_number="Z00000199"))
    db_session.commit()
    write_mail(inbox, "try-again.eml", message(service_pdf()))
    assert email_poller.poll_once() == 1
    assert run_worker(max_jobs=1) == 1
    report, = client.get("/reports").json()
    state = client.get(f"/reports/{report['id']}/intake-state").json()
    extraction = state["latest_jobs"]["extract"]
    assert state["source"]["read_state"] == "queued"

    if failure == "cancel":
        assert client.post(f"/extraction-jobs/{extraction['id']}/cancel").status_code == 200
    elif failure == "orphan":
        job = db_session.scalar(select(models.ExtractionJob).where(models.ExtractionJob.id == extraction["id"]))
        job.status = models.ExtractionJobStatus.extracting
        job.heartbeat_at = None
        db_session.commit()
        assert worker._recover_orphaned_jobs(db_session) == 1
    else:
        def fail(*args):
            raise ExtractionError("Synthetic reading failure.")

        monkeypatch.setattr(worker, "run_extract", fail)
        assert run_worker() == 1

    state = client.get(f"/reports/{report['id']}/intake-state").json()
    assert state["status"] == "classified"
    assert state["latest_jobs"]["extract"]["status"] == "failed"
    assert state["source"]["read_state"] == "needs_person"


def test_a_paused_email_draft_exposes_required_translation(client, inbox, allow_sender, monkeypatch):
    from app.routers import email_intake as routes
    from app.services import email_intake as service

    def require_translation(_):
        return "Translate the email attachment first."

    monkeypatch.setattr(routes, "translation_gate", require_translation)
    monkeypatch.setattr(service, "translation_gate", require_translation)
    write_mail(inbox, "translate-first.eml", message(service_pdf()))
    assert email_poller.poll_once() == 1
    draft, = client.get("/reports").json()
    state = client.get(f"/reports/{draft['id']}/intake-state").json()
    assert state["translation_required"]
    assert state["source"]["read_state"] == "needs_person"
    assert state["latest_jobs"]["classify"] is None


def test_unsubscribe_stops_receipts_but_still_loads_reports(client, inbox, allow_sender):
    from app.services.email_message import UNSUBSCRIBE_SUBJECT

    unsubscribe = BytesParser(policy=policy.default).parsebytes(message(message_id="<opt-out@example.org>"))
    unsubscribe.replace_header("Subject", UNSUBSCRIBE_SUBJECT)
    write_mail(inbox, "unsubscribe.eml", unsubscribe.as_bytes())
    assert email_poller.poll_once() == 1
    assert not replies(inbox)
    write_mail(inbox, "report.eml", message(service_pdf()))
    assert email_poller.poll_once() == 1
    assert not replies(inbox)
    assert len(client.get("/reports").json()) == 1


def test_receipt_unsubscribe_round_trip_through_imap_adapter(client, db_session, inbox, allow_sender, monkeypatch):
    settings = get_settings()
    auth = ("operator", "synthetic-demo-password")
    monkeypatch.setattr(settings, "shared_password", auth[1])
    monkeypatch.setattr(settings, "email_mailbox", "imap")
    monkeypatch.setattr(settings, "email_intake_address", "intake@example.org")
    monkeypatch.setattr(settings, "email_trusted_authserv_id", "mx.google.com")
    monkeypatch.setattr(settings, "email_username", SecretStr("intake@example.org"))
    monkeypatch.setattr(settings, "email_app_password", SecretStr("synthetic-app-password"))
    imap = Mock()
    imap.capability.return_value = ("OK", [b"IMAP4rev1 MOVE"])
    imap.select.return_value = ("OK", [b"1"])
    monkeypatch.setattr("app.services.mailbox.imaplib.IMAP4_SSL", Mock(return_value=imap))

    def poll(uid: int, raw: bytes, *, verified: bool) -> None:
        if verified:
            raw = b"Authentication-Results: mx.google.com; dmarc=pass header.from=example.org\n" + raw
        metadata = f'1 (UID {uid} RFC822.SIZE {len(raw)} INTERNALDATE "26-Nov-2026 10:00:00 +0000")'.encode()
        imap.uid.side_effect = [
            ("OK", [str(uid).encode()]), ("OK", [metadata]), ("OK", [(b"body", raw)]), ("OK", [b"moved"]),
        ]
        assert email_poller.poll_once() == 1
        imap.uid.assert_called_with("MOVE", str(uid), '"[Gmail]/Trash"')

    poll(41, message(message_id="<first-receipt@example.org>"), verified=True)
    receipt, = replies(inbox)
    unsubscribe_link = urlsplit(str(receipt["List-Unsubscribe"]).strip("<>"))
    assert (unsubscribe_link.scheme, unsubscribe_link.path) == ("mailto", settings.email_intake_address)
    subject, = parse_qs(unsubscribe_link.query)["subject"]
    request = BytesParser(policy=policy.default).parsebytes(message(message_id="<opt-out-imap@example.org>"))
    request.replace_header("Subject", subject)

    poll(42, request.as_bytes(), verified=False)
    assert db_session.get(models.IntakeNotificationOptOut, SENDER) is None
    assert any(row["outcome"] == "sender_not_verified" and row["sender_address"] is None
               for row in client.get("/email-intake/log", auth=auth).json()["items"])
    poll(43, request.as_bytes(), verified=True)
    assert db_session.get(models.IntakeNotificationOptOut, SENDER) is not None
    assert client.get("/reports", auth=auth).json() == []

    poll(44, message(service_pdf(), message_id="<after-opt-out@example.org>"), verified=True)
    assert len(client.get("/reports", auth=auth).json()) == 1
    assert len(replies(inbox)) == 1
    rows = client.get("/email-intake/log", auth=auth).json()["items"]
    assert any(row["reason"] == "Email notifications turned off." and row["reply_status"] == "none" for row in rows)
    assert any(row["outcome"] == "processed" and row["reply_status"] == "none" for row in rows)


def test_allowlisted_address_can_submit_reports_without_receipts(client, db_session, inbox):
    url = "/email-intake/allowed-senders"
    enabled = client.post(url, json={"value": SENDER, "label": SOURCE_LABEL, "send_receipts": False})
    assert enabled.status_code == 201
    row = enabled.json()
    assert row["send_receipts"] is False
    assert client.get(url).json() == [row]

    write_mail(inbox, "silent.eml", message(service_pdf(), message_id="<silent@example.org>"))
    assert email_poller.poll_once() == 1
    assert not replies(inbox)
    report, = client.get("/reports").json()
    assert get_report(client, report)["source"]["sender_label"] == SOURCE_LABEL
    entry = db_session.scalar(select(models.IntakeMessage))
    assert entry is not None and entry.reply_status == models.IntakeReplyStatus.none
    assert entry.reply_subject is None and entry.reply_to_message_id is None
    assert all(part.receipt_filename is None for part in entry.files)

    changed = client.patch(f"{url}/{row['id']}", json={"send_receipts": True})
    assert changed.json()["send_receipts"] is True
    assert changed.json()["label"] == SOURCE_LABEL
    write_mail(inbox, "receipt.eml", message(message_id="<send-receipt@example.org>"))
    assert email_poller.poll_once() == 1
    assert len(replies(inbox)) == 1


def test_secure_receipt_link_requires_confirmation_and_only_suppresses_receipts(client, db_session, inbox, allow_sender, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "email_unsubscribe_base_url", "https://receipts.example.org")
    auth = ("operator", "synthetic-demo-password")
    monkeypatch.setattr(settings, "shared_password", auth[1])
    unrelated = "unrelated@example.org"
    assert client.post("/email-intake/allowed-senders", auth=auth,
                       json={"value": unrelated, "label": "Other team"}).status_code == 201
    write_mail(inbox, "first.eml", message(message_id="<first-web-receipt@example.org>"))
    assert email_poller.poll_once() == 1
    note, = replies(inbox)
    raw_url = str(note["List-Unsubscribe"]).strip("<>")
    link = urlsplit(raw_url)
    assert link.scheme == "https" and link.netloc == "receipts.example.org" and link.path == "/email-unsubscribe"
    assert not link.query and SENDER not in raw_url
    assert raw_url in note.get_body(preferencelist=("plain",)).get_content()
    assert raw_url in note.get_body(preferencelist=("html",)).get_content()
    capability = db_session.scalar(select(models.IntakeUnsubscribeToken))
    assert capability is not None and capability.digest != link.fragment

    assert client.get("/reports").status_code == 401
    landing = client.get(link.path)
    assert landing.status_code == 200 and "Turn off receipt emails?" in landing.text
    assert landing.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in landing.headers["content-security-policy"]
    assert client.get(link.path, params={"token": link.fragment}).status_code == 200
    assert db_session.get(models.IntakeNotificationOptOut, SENDER) is None
    assert client.post(link.path, json={"token": "invalid"}).status_code == 422
    assert client.post(link.path, json={"token": "x" * 43}).status_code == 404
    assert db_session.get(models.IntakeNotificationOptOut, SENDER) is None
    for _ in range(2):
        assert client.post(link.path, json={"token": link.fragment}).status_code == 204
    senders = {row["value"]: row for row in client.get("/email-intake/allowed-senders", auth=auth).json()}
    assert senders[SENDER]["send_receipts"] and senders[SENDER]["receipts_opted_out"]
    assert senders[unrelated]["send_receipts"] and not senders[unrelated]["receipts_opted_out"]
    assert client.patch(f"/email-intake/allowed-senders/{allow_sender}", auth=auth,
                        json={"send_receipts": True}).json()["receipts_opted_out"]

    capability.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()
    assert client.post(link.path, json={"token": link.fragment}).status_code == 404
    write_mail(inbox, "after-web-opt-out.eml", message(service_pdf(), message_id="<after-web-opt-out@example.org>"))
    assert email_poller.poll_once() == 1
    assert len(client.get("/reports", auth=auth).json()) == 1
    assert len(replies(inbox)) == 1
    assert db_session.scalar(select(models.IntakeUnsubscribeToken)) is None


def test_unsubscribe_url_requires_https_except_for_loopback_preview(client, inbox, monkeypatch):
    from app.services.receipt_unsubscribe import unsubscribe_base

    settings = get_settings()
    monkeypatch.setattr(settings, "email_unsubscribe_base_url", "http://receipts.example.org")
    assert unsubscribe_base(settings) is None
    assert client.get("/email-unsubscribe").status_code == 404
    monkeypatch.setattr(settings, "email_mailbox", "imap")
    monkeypatch.setattr(settings, "email_intake_local_no_auth", True)
    monkeypatch.setattr(settings, "shared_password", "")
    monkeypatch.setattr(settings, "frontend_dist_dir", "")
    monkeypatch.setattr(settings, "email_unsubscribe_base_url", "")
    monkeypatch.setattr(settings, "email_report_base_url", "http://127.0.0.1:5173")
    assert unsubscribe_base(settings) == "http://127.0.0.1:5173"
    local = TestClient(client.app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000))
    assert local.get("/email-unsubscribe").status_code == 200
    assert local.get("/email-unsubscribe", headers={"X-Forwarded-For": "127.0.0.1"}).status_code == 403


@pytest.mark.parametrize("loopback", [False, True], ids=["desktop-https", "phone-loopback"])
def test_receipt_confirmation_in_browser(client, db_session, inbox, allow_sender, monkeypatch, loopback):
    """Run the real receipt and confirmation page in Chromium with a local API relay."""
    from app.services.mailbox import FolderMailbox

    settings = get_settings()
    if loopback:
        origin = "http://127.0.0.1:5173"
        monkeypatch.setattr(settings, "email_unsubscribe_base_url", "")
        monkeypatch.setattr(settings, "email_report_base_url", origin)
        monkeypatch.setattr(settings, "email_mailbox", "imap")
        monkeypatch.setattr(settings, "email_intake_local_no_auth", True)
        monkeypatch.setattr(settings, "frontend_dist_dir", "")
        monkeypatch.setattr(settings, "email_intake_address", "intake@example.org")
        monkeypatch.setattr(settings, "email_trusted_authserv_id", "mx.google.com")
        monkeypatch.setattr(settings, "email_username", SecretStr("intake@example.org"))
        monkeypatch.setattr(settings, "email_app_password", SecretStr("synthetic-app-password"))
        monkeypatch.setattr(email_poller, "create_mailbox", lambda _: FolderMailbox(inbox[0]))
        auth_results = b"Authentication-Results: mx.google.com; dmarc=pass header.from=example.org\r\n"
    else:
        origin = "https://receipts.example.org"
        monkeypatch.setattr(settings, "email_unsubscribe_base_url", origin)
        monkeypatch.setattr(settings, "shared_password", "synthetic-demo-password")
        auth_results = b""

    write_mail(inbox, "receipt.eml", auth_results + message(message_id="<browser-receipt@example.org>"))
    assert email_poller.poll_once() == 1
    receipt, = replies(inbox)
    plain = receipt.get_body(preferencelist=("plain",)).get_content()
    marker = "Turn off receipt emails: "
    link, = (line.removeprefix(marker) for line in plain.splitlines() if line.startswith(marker))
    assert link.startswith(f"{origin}/email-unsubscribe#")
    assert link in receipt.get_body(preferencelist=("html",)).get_content()
    if loopback:
        assert str(receipt["List-Unsubscribe"]).startswith("<mailto:")
    else:
        assert str(receipt["List-Unsubscribe"]) == f"<{link}>"

    with TestClient(client.app, base_url=origin, client=("127.0.0.1", 50000)) as relay, sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(executable_path=settings.html_pdf_chromium_path or None)
        except Error as exc:
            if "Executable doesn't exist" in str(exc) and os.getenv("CI", "").lower() not in {"true", "1"}:
                pytest.skip("Install the Playwright Chromium browser to exercise the unsubscribe page.")
            raise
        try:
            viewport = {"width": 390, "height": 844} if loopback else {"width": 1280, "height": 900}
            page = browser.new_page(viewport=viewport, is_mobile=loopback, has_touch=loopback)
            post_count = 0

            def handle(route):
                nonlocal post_count
                request = route.request
                if request.url != f"{origin}/email-unsubscribe":
                    route.abort()
                    return
                if request.method == "POST":
                    post_count += 1
                    if post_count == 1:
                        route.fulfill(status=503)
                        return
                headers = {"Content-Type": request.headers["content-type"]} if request.method == "POST" else {}
                response = relay.request(request.method, "/email-unsubscribe", content=request.post_data, headers=headers)
                route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)

            page.route("**/*", handle)
            page.goto(link)
            button = page.get_by_role("button", name="Turn off receipts")
            expect(button).to_be_visible()
            assert page.url == f"{origin}/email-unsubscribe"
            assert post_count == 0 and db_session.get(models.IntakeNotificationOptOut, SENDER) is None

            button.click()
            expect(page.get_by_role("status")).to_have_text("Could not save your preference. Try again.")
            assert db_session.get(models.IntakeNotificationOptOut, SENDER) is None
            button.click()
            expect(page.get_by_role("heading", name="Receipts turned off")).to_be_visible()
            expect(page.get_by_role("status")).to_be_focused()
            assert post_count == 2 and db_session.get(models.IntakeNotificationOptOut, SENDER) is not None
        finally:
            browser.close()

    write_mail(inbox, "silent-report.eml", auth_results + message(service_pdf(), message_id="<after-browser-opt-out@example.org>"))
    assert email_poller.poll_once() == 1
    report, = db_session.scalars(select(models.Report))
    assert report.source.sender_address == SENDER
    assert report.status == models.ReportStatus.draft and len(replies(inbox)) == 1


def test_disabling_receipts_cancels_pending_retries(client, db_session, inbox, allow_sender, monkeypatch):
    class OfflineSender:
        def send(self, *args, **kwargs):
            raise OSError("synthetic SMTP outage")

    write_mail(inbox, "retry.eml", message(service_pdf()))
    with monkeypatch.context() as outage:
        outage.setattr(email_poller, "create_sender", lambda _: OfflineSender())
        assert email_poller.poll_once() == 1
    entry = db_session.scalar(select(models.IntakeMessage))
    assert entry is not None and entry.reply_status == models.IntakeReplyStatus.pending
    assert entry.reply_attempts == 1
    assert client.patch(f"/email-intake/allowed-senders/{allow_sender}", json={"send_receipts": False}).status_code == 200
    assert email_poller.poll_once() == 0
    db_session.expire_all()
    assert entry.reply_status == models.IntakeReplyStatus.none and entry.reply_attempts == 1
    assert entry.reply_subject is None and entry.reply_to_message_id is None
    assert all(part.receipt_filename is None for part in entry.files)
    assert not replies(inbox)


def test_receipt_names_damaged_pdf_and_explains_why(client, inbox, allow_sender):
    mail = BytesParser(policy=policy.default).parsebytes(message())
    mail.add_attachment(b"%PDF-1.4\n", maintype="application", subtype="pdf", filename="scan <damaged>.pdf")
    write_mail(inbox, "damaged.eml", mail.as_bytes())
    assert email_poller.poll_once() == 1
    note, = replies(inbox)
    plain = note.get_body(preferencelist=("plain",)).get_content()
    html = note.get_body(preferencelist=("html",)).get_content()
    assert "File: scan <damaged>.pdf" in plain and "could not be opened or appears incomplete" in plain
    assert "scan &lt;damaged&gt;.pdf" in html
    assert "scan <damaged>.pdf" not in client.get("/email-intake/log").text


def test_receipt_shows_known_type_and_only_links_to_protected_app():
    from uuid import uuid4

    from app.config import Settings
    from app.services.email_intake import compose_receipt

    report = models.Report(
        id=uuid4(), template=models.ReportTemplate(report_type=models.ReportType.repair),
        instrument=models.Instrument(model="LSRFortessa", serial_number="private-serial"),
        report_date=date(2026, 11, 28),
    )
    entry = models.IntakeFile(position=1, outcome=models.IntakeFileOutcome.loaded, report=report, page_count=2)
    message = models.IntakeMessage(files=[entry], files_skipped=0)
    base = "https://ledger.example.org"
    settings = Settings(_env_file=None, email_report_base_url=base, shared_password="test-password")
    plain, html, _ = compose_receipt(message, settings)
    assert "Report type: Repair" in plain and "Pages: 2" in html
    assert "Instrument model: LSRFortessa" in plain and "Service date: 2026-11-28" in html
    assert "private-serial" not in plain and "private-serial" not in html
    assert f"{base}/#/reports/{report.id}" in plain and "Open report" in html
    settings.shared_password = ""
    plain, html, _ = compose_receipt(message, settings)
    assert str(report.id) not in plain and str(report.id) not in html

    settings.email_intake_enabled = True
    settings.email_mailbox = "imap"
    settings.email_intake_local_no_auth = True
    plain, html, _ = compose_receipt(message, settings)
    assert str(report.id) not in plain and str(report.id) not in html

    settings.email_report_base_url = "http://127.0.0.1:5173"
    plain, html, _ = compose_receipt(message, settings)
    link = f"http://127.0.0.1:5173/#/reports/{report.id}"
    assert link in plain and f'href="{link}"' in html


def test_receipt_wait_is_bounded_and_finishes_early(monkeypatch):
    from types import SimpleNamespace

    elapsed = 0.0

    def sleep(seconds):
        nonlocal elapsed
        elapsed += seconds

    monkeypatch.setattr(email_poller, "time", SimpleNamespace(monotonic=lambda: elapsed, sleep=sleep))
    monkeypatch.setattr(email_poller, "_receipts_waiting_for_reading", lambda: elapsed < 1)
    email_poller._wait_for_receipt_details()
    assert elapsed == 1

    elapsed = 0
    monkeypatch.setattr(email_poller, "_receipts_waiting_for_reading", lambda: True)
    email_poller._wait_for_receipt_details()
    assert elapsed == email_poller._RECEIPT_WAIT_SECONDS


def test_home_surfaces_email_drafts_that_need_action(client, db_session, inbox, allow_sender):
    known = pdf("Field Service Report", "Preventive Maintenance", "Equipment model: Cytek Aurora")
    unclear = pdf("Service Report", "Equipment model: Cytek Aurora")
    write_mail(inbox, "reports.eml", message(known, unclear))
    assert email_poller.poll_once() == 1

    queued = db_session.scalar(select(models.IntakeFile).where(models.IntakeFile.position == 1))
    assert queued.outcome == models.IntakeFileOutcome.loaded
    assert queued.read_state == models.IntakeReadState.queued
    assert db_session.scalar(select(models.ExtractionJob)).kind == models.ExtractionJobKind.classify

    summary = client.get("/home/summary").json()
    assert summary["waiting"]["count"] == 0
    assert summary["email_drafts"]["count"] == 1
    assert summary["email_drafts"]["items"][0]["reason"] == "needs_report_type"

    queued.read_state = models.IntakeReadState.needs_person
    db_session.commit()
    summary = client.get("/home/summary").json()
    assert summary["email_drafts"]["count"] == 2
    assert {item["reason"] for item in summary["email_drafts"]["items"]} == {"needs_report_type", "needs_reading"}
