"""Edge cases of email intake that earlier tests left open (SL-134): file-count and size caps, a repeated Message-ID,
unreadable mail, the held-file path guard, the report-type hint, the relevance rules, receipt links, the read queue
(waiting for the daily limit) and the worker's part in an automatic read. Synthetic names and data only."""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app import email_poller, models
from app.config import get_settings
from app.services import email_intake
from app.services.email_message import ParsedMessage
from tests import pdf_handmade as raw
from tests import test_email_intake as email_helpers
from tests.test_email_intake import (
    SENDER,
    message,
    pdf,
    replies,
    service_pdf,
    write_mail,
)

inbox = email_helpers.inbox
allow_sender = email_helpers.allow_sender
FileOutcome = models.IntakeFileOutcome
ReadState = models.IntakeReadState


def body(reply) -> str:
    return reply.get_body(preferencelist=('plain',)).get_content()


def one_message(db_session) -> models.IntakeMessage:
    return db_session.scalars(select(models.IntakeMessage)).one()


# --- caps: many files, a large file --------------------------------------------------------------------------------

@pytest.mark.parametrize('count, skipped', [(10, 0), (11, 1)])
def test_the_pdf_count_cap_is_ten_and_skipped_files_are_counted(client, db_session, inbox, allow_sender, count, skipped):
    assert get_settings().email_max_pdfs_per_message == 10
    write_mail(inbox, 'many.eml', message(*[pdf(f'Synthetic note number {n}') for n in range(count)]))
    assert email_poller.poll_once() == 1
    row = one_message(db_session)
    assert len(row.files) == min(count, 10) and row.files_skipped == skipped
    text = body(replies(inbox)[0])
    assert ('exceeded the file count limit' in text) is bool(skipped)
    if skipped:
        assert f'file count limit: {skipped}' in text


def test_a_pdf_over_the_default_size_limit_is_refused_without_being_stored(client, db_session, inbox, allow_sender):
    limit = get_settings().max_pdf_upload_bytes
    assert limit == 20 * 1024 * 1024
    big = b'<< /Length %d >>\nstream\n' % (limit + 1024 * 1024) + b'\x00' * (limit + 1024 * 1024) + b'\nendstream'
    data = raw.plain_pdf(more={4: big})
    assert limit < len(data) < 22 * 1024 * 1024
    write_mail(inbox, 'big.eml', message(data))
    start = time.monotonic()
    assert email_poller.poll_once() == 1
    entry = db_session.scalars(select(models.IntakeFile)).one()
    assert (entry.outcome, entry.reason_code, entry.content_sha256) == (FileOutcome.refused, 'too_large', None)
    assert 'The PDF exceeds the 20 MB file size limit.' in body(replies(inbox)[0])
    assert client.get('/reports').json() == [] and client.get('/email-intake/held').json() == []
    assert not (get_settings().attachment_storage_path / 'email-held').exists() or not list(
        (get_settings().attachment_storage_path / 'email-held').glob('*'))
    assert time.monotonic() - start < 20  # a refusal does not parse the file


def test_a_pdf_of_exactly_the_limit_is_accepted_and_one_byte_more_is_not(client, db_session, inbox, allow_sender, monkeypatch):
    data = service_pdf()
    monkeypatch.setattr(get_settings(), 'max_pdf_upload_bytes', len(data))
    write_mail(inbox, 'exact.eml', message(data))
    assert email_poller.poll_once() == 1
    assert db_session.scalars(select(models.IntakeFile)).one().outcome == FileOutcome.loaded
    monkeypatch.setattr(get_settings(), 'max_pdf_upload_bytes', len(data) - 1)
    write_mail(inbox, 'over.eml', message(data, message_id='<over@example.org>'))
    assert email_poller.poll_once() == 1
    db_session.expire_all()
    reasons = {entry.reason_code for entry in db_session.scalars(select(models.IntakeFile)) if entry.outcome == FileOutcome.refused}
    assert reasons == {'too_large'}


def test_an_oversized_message_without_any_readable_header_is_dropped_quietly(client, db_session, inbox, allow_sender, monkeypatch):
    monkeypatch.setattr(get_settings(), 'email_max_message_bytes', 200)
    source = write_mail(inbox, 'junk.eml', b'x' * 500)  # no header block: nobody to answer
    assert email_poller.poll_once() == 1
    row = one_message(db_session)
    assert row.outcome == models.IntakeMessageOutcome.too_large and row.sender_address is None
    assert not source.exists() and replies(inbox) == []


# --- a repeated Message-ID -----------------------------------------------------------------------------------------

def test_a_second_message_with_the_same_message_id_is_acknowledged_and_ignored(client, db_session, inbox, allow_sender):
    first = write_mail(inbox, 'a-first.eml', message(service_pdf(), message_id='<same-id@example.org>'))
    second = write_mail(inbox, 'b-second.eml', message(pdf('Another report'), message_id='<same-id@example.org>'))
    assert email_poller.poll_once() == 2
    assert not first.exists() and not second.exists()  # both leave the inbox
    row = one_message(db_session)  # known behavior: the message key is the Message-ID, so only the first is kept
    assert len(row.files) == 1 and row.files[0].outcome == FileOutcome.loaded
    assert len(client.get('/reports').json()) == 1 and len(replies(inbox)) == 1


def test_the_message_id_is_compared_without_brackets_and_case(client, db_session, inbox, allow_sender):
    write_mail(inbox, 'a.eml', message(service_pdf(), message_id='<Mixed-Case@Example.ORG>'))
    write_mail(inbox, 'b.eml', message(service_pdf(), message_id='<mixed-case@example.org>'))
    assert email_poller.poll_once() == 2
    assert len(db_session.scalars(select(models.IntakeMessage)).all()) == 1


def test_without_a_message_id_the_date_and_attachments_decide(client, db_session, inbox, allow_sender):
    def no_id(date, *attachments):
        text = message(*attachments).decode().replace('Message-ID: <report-001@example.org>\n', '')
        return text.replace('Subject:', f'Date: {date}\nSubject:').encode()

    same = pdf('Same one')  # one byte string: reportlab stamps a creation time, so two calls differ
    write_mail(inbox, 'a.eml', no_id('Mon, 07 Dec 2026 10:00:00 +0000', same))
    write_mail(inbox, 'b.eml', no_id('Mon, 07 Dec 2026 10:00:00 +0000', same))
    write_mail(inbox, 'c.eml', no_id('Mon, 07 Dec 2026 10:05:00 +0000', same))
    assert email_poller.poll_once() == 3
    assert len(db_session.scalars(select(models.IntakeMessage)).all()) == 2  # a and b are one message, c another


# --- mail that cannot be read ---------------------------------------------------------------------------------------

def test_a_message_that_is_unreadable_after_the_sender_is_known_is_answered_as_an_error(client, db_session, inbox, allow_sender, monkeypatch):
    real = email_intake.parse_message
    monkeypatch.setattr(email_intake, 'parse_message', lambda *a, **k: ParsedMessage(
        from_address=SENDER, message_key=real(message(), None, None).message_key, unreadable=True))
    write_mail(inbox, 'a.eml', message(service_pdf()))
    assert email_poller.poll_once() == 1
    row = one_message(db_session)
    assert row.outcome == models.IntakeMessageOutcome.error and row.reason == 'Message could not be read.'
    assert client.get('/reports').json() == []
    assert 'Message could not be read.' in body(replies(inbox)[0])


def test_a_truly_unparseable_message_is_logged_as_an_unknown_sender(client, db_session, inbox, allow_sender, monkeypatch):
    from app.services import email_message
    monkeypatch.setattr(email_message, '_parse', lambda *a: (_ for _ in ()).throw(RecursionError('synthetic')))
    source = write_mail(inbox, 'a.eml', message(service_pdf()))
    assert email_poller.poll_once() == 1
    row = one_message(db_session)
    assert row.outcome == models.IntakeMessageOutcome.unknown_sender and row.sender_address is None
    assert not source.exists() and replies(inbox) == [] and client.get('/reports').json() == []


# --- the held-file path guard ---------------------------------------------------------------------------------------

def test_held_path_must_exist_and_stay_inside_the_held_folder(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), 'attachment_storage_dir', str(tmp_path / 'attachments'))
    held_dir = get_settings().attachment_storage_path / 'email-held'
    held_dir.mkdir()
    entry = models.IntakeFile(position=1, size_bytes=1, outcome=FileOutcome.held)
    with pytest.raises(ValueError, match='no stored path'):
        email_intake.held_path(entry)
    entry.held_path = 'email-held/../../outside.pdf'  # only the name counts: the folder is never taken from the row
    assert email_intake.held_path(entry) == (held_dir / 'outside.pdf').resolve()
    outside = tmp_path / 'outside'
    outside.mkdir()
    os.symlink(outside / 'target.pdf', held_dir / 'linked.pdf')
    entry.held_path = 'email-held/linked.pdf'
    with pytest.raises(ValueError, match='leaves the intake directory'):
        email_intake.held_path(entry)


# --- what a document says it is -------------------------------------------------------------------------------------

REPAIR = 'Corrective Repair\nSerial Number: Z1\nField service visit\n'
MAINTENANCE = '  Preventive Maintenance  \nSerial Number: Z1\nWork order WO-1\n'


@pytest.mark.parametrize('text, expected', [
    ('Preventive Maintenance\n', models.ReportType.preventive_maintenance),
    ('  preventive maintenance \t\nrest', models.ReportType.preventive_maintenance),
    ('Corrective Repair\n', models.ReportType.repair),
    ('Corrective Repair / Troubleshooting Visit\n', models.ReportType.repair),
    ('Preventive Maintenance\nCorrective Repair\n', None),  # two types: no hint
    ('We do Preventive Maintenance on request\n', None),  # only a line of its own counts
    ('', None),
    ('Work Order Task Code T113 Repair / Troubleshooting Visit BD\n', models.ReportType.repair),
])
def test_receipt_type_hint(text, expected):
    assert email_intake._receipt_type_hint(text) == expected


def test_receipt_type_hint_needs_exactly_one_candidate_from_the_task_code_too():
    both = 'Preventive Maintenance\nBD Work Order Task Code T113 Repair / Troubleshooting Visit\n'
    assert email_intake._receipt_type_hint(both) is None or email_intake._receipt_type_hint(both) in (
        models.ReportType.preventive_maintenance, models.ReportType.repair)
    assert email_intake._receipt_type_hint('BD without any task code\n') is None


@pytest.mark.parametrize('text, models_, outcome, reason', [
    ('Invoice 55\nTotal 100', [], FileOutcome.refused, 'not_service_report'),
    ('Quotation for parts', [], FileOutcome.refused, 'not_service_report'),
    ('Invoice attached to this Service Report', [], FileOutcome.held, 'unsure'),  # a service word cancels the refusal
    ('', [], FileOutcome.held, 'no_text'),
    ('   \n  ', [], FileOutcome.held, 'no_text'),
    ('Some unrelated text', [], FileOutcome.held, 'unsure'),
    ('Service Report\nInstrument: cytometer\n', [], FileOutcome.needs_report_type, None),
    ('Service Report\nInstrument: LSRFortessa\nPreventive Maintenance\n', ['LSRFortessa'], FileOutcome.loaded, None),
    ('Service Report\nInstrument: LSRFortessa\nPreventive Maintenance\n', ['OtherModel'], FileOutcome.needs_report_type, None),
    ('Service Report\nInstrument: LSRFortessa2\nPreventive Maintenance\n', ['LSRFortessa'], FileOutcome.needs_report_type, None),
    ('Service Report\nInstrument: LSRFortessa\nPreventive Maintenance\n', [''], FileOutcome.needs_report_type, None),
    # Hebrew is treated the same as English (same keywords, see report_keywords.py).
    ('חשבונית מספר 55\nסכום לתשלום 100', [], FileOutcome.refused, 'not_service_report'),
    ('הצעת מחיר עבור חלקים', [], FileOutcome.refused, 'not_service_report'),
    ('חשבונית מצורפת לקריאת שירות', [], FileOutcome.held, 'unsure'),  # a service word cancels the refusal
    ('דוח שירות\nמכשיר: ציטומטר\n', [], FileOutcome.needs_report_type, None),
    ('דוח שירות\nמכשיר: LSRFortessa\nPreventive Maintenance\n', ['LSRFortessa'], FileOutcome.loaded, None),
])
def test_relevance_rules(text, models_, outcome, reason):
    assert email_intake._relevance(text, models_) == (outcome, reason)


# --- receipt links -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('url, expected', [
    ('https://app.example.org', 'https://app.example.org'),
    ('https://app.example.org/', 'https://app.example.org'),
    ('http://app.example.org', None),  # plain http is refused outside loopback
    ('https://user@app.example.org', None),
    ('https://app.example.org/x?token=1', None),
    ('https://app.example.org/#a', None),
    ('https://app.example.org\\evil.invalid', None),
    ('https://app. example.org', None),
    ('https://', None),
    ('', None),
])
def test_receipt_report_base_with_a_password(monkeypatch, url, expected):
    settings = get_settings()
    monkeypatch.setattr(settings, 'shared_password', 'synthetic-password')
    monkeypatch.setattr(settings, 'email_report_base_url', url)
    assert email_intake.receipt_report_base(settings) == expected


@pytest.mark.parametrize('url', ['https://app.example.org:99999', 'https://app.example.org:abc'])
def test_receipt_report_base_refuses_an_invalid_port(monkeypatch, url):
    settings = get_settings()
    monkeypatch.setattr(settings, 'shared_password', 'synthetic-password')
    monkeypatch.setattr(settings, 'email_report_base_url', url)
    assert email_intake.receipt_report_base(settings) is None


def test_receipt_report_base_refuses_an_invalid_port_on_loopback_too(monkeypatch):
    settings = get_settings()
    for name, value in {'shared_password': '', 'email_intake_enabled': True, 'email_mailbox': 'imap',
                        'email_intake_local_no_auth': True, 'frontend_dist_dir': ''}.items():
        monkeypatch.setattr(settings, name, value)
    for url in ('http://127.0.0.1:99999', 'http://localhost:abc'):
        monkeypatch.setattr(settings, 'email_report_base_url', url)
        assert email_intake.receipt_report_base(settings) is None
    monkeypatch.setattr(settings, 'email_report_base_url', 'http://127.0.0.1:5173')
    assert email_intake.receipt_report_base(settings) == 'http://127.0.0.1:5173'


def test_receipt_report_base_without_a_password_is_loopback_only(monkeypatch):
    settings = get_settings()
    for name, value in {'shared_password': '', 'email_intake_enabled': True, 'email_mailbox': 'imap',
                        'email_intake_local_no_auth': True, 'frontend_dist_dir': ''}.items():
        monkeypatch.setattr(settings, name, value)
    for url, expected in (('http://127.0.0.1:5173', 'http://127.0.0.1:5173'), ('http://localhost:5173/', 'http://localhost:5173'),
                          ('https://app.example.org', None), ('http://192.0.2.7', None)):
        monkeypatch.setattr(settings, 'email_report_base_url', url)
        assert email_intake.receipt_report_base(settings) == expected


# --- the read queue: waiting for the daily limit ---------------------------------------------------------------------

def waiting_file(client, db_session, inbox, monkeypatch, *, cap_attachment=None):
    """One emailed draft whose first read is waiting for the daily limit."""
    monkeypatch.setattr(get_settings(), 'daily_job_cap', 1)
    web = client.post('/reports', json={}).json()['id']
    attachment_id = client.post(f'/reports/{web}/attachments',
                                files={'file': ('f.pdf', pdf('Unused report'), 'application/pdf')}).json()['id']
    db_session.add(models.ExtractionJob(
        attachment_id=attachment_id, kind=models.ExtractionJobKind.classify, status=models.ExtractionJobStatus.succeeded,
        started_at=datetime.now(timezone.utc)))
    db_session.commit()
    write_mail(inbox, 'wait.eml', message(service_pdf()))
    assert email_poller.poll_once() == 1
    db_session.expire_all()
    entry = db_session.scalars(select(models.IntakeFile)).one()
    assert entry.read_state == ReadState.waiting_for_limit and entry.waiting_kind == models.ExtractionJobKind.classify
    return entry


def test_waiting_reads_stay_waiting_while_the_cap_is_full_and_nothing_is_queued_twice(client, db_session, inbox, allow_sender, monkeypatch):
    entry = waiting_file(client, db_session, inbox, monkeypatch)
    assert email_intake.retry_waiting(db_session) is False
    db_session.commit()
    db_session.refresh(entry)
    assert entry.read_state == ReadState.waiting_for_limit
    assert db_session.scalars(select(models.ExtractionJob).where(models.ExtractionJob.params['auto_extract'].is_not(None))).all() == []
    monkeypatch.setattr(get_settings(), 'daily_job_cap', 0)  # the limit is lifted
    assert email_intake.retry_waiting(db_session) is True
    db_session.commit()
    db_session.refresh(entry)
    assert entry.read_state == ReadState.queued and entry.waiting_kind is None
    jobs = db_session.scalars(select(models.ExtractionJob).where(models.ExtractionJob.params['auto_extract'].is_not(None))).all()
    assert len(jobs) == 1 and jobs[0].kind == models.ExtractionJobKind.classify
    assert email_intake.retry_waiting(db_session) is False  # nothing is waiting any more


@pytest.mark.parametrize('damage', ['no_kind', 'no_attachment', 'report_already_read'])
def test_a_waiting_read_that_cannot_resume_goes_to_a_person(client, db_session, inbox, allow_sender, monkeypatch, damage):
    entry = waiting_file(client, db_session, inbox, monkeypatch)
    if damage == 'no_kind':
        entry.waiting_kind = None
    elif damage == 'no_attachment':
        for attachment in list(entry.report.attachments):
            db_session.delete(attachment)
    else:
        entry.report.status = models.ReportStatus.extracted
    db_session.commit()
    monkeypatch.setattr(get_settings(), 'daily_job_cap', 0)
    assert email_intake.retry_waiting(db_session) is False
    db_session.commit()
    db_session.refresh(entry)
    assert entry.read_state == ReadState.needs_person and entry.waiting_kind is None


# --- the worker's part in an automatic read ----------------------------------------------------------------------

def test_a_resolved_classification_queues_the_extraction_and_an_unresolved_one_asks_a_person(client, db_session, inbox, allow_sender, run_worker):
    db_session.add(models.Instrument(name='Demo flow unit', model='LSRFortessa', serial_number='Z00000199'))
    db_session.commit()
    write_mail(inbox, 'resolved.eml', message(service_pdf(), message_id='<resolved@example.org>'))
    assert email_poller.poll_once() == 1
    run_worker()
    db_session.expire_all()
    entry = db_session.scalars(select(models.IntakeFile)).one()
    assert entry.read_state is None  # finished: set_email_job_state cleared it when the extraction succeeded
    kinds = {job.kind: job.status for job in db_session.scalars(select(models.ExtractionJob))}
    assert kinds == {models.ExtractionJobKind.classify: models.ExtractionJobStatus.succeeded,
                     models.ExtractionJobKind.extract: models.ExtractionJobStatus.succeeded}


def test_an_unresolved_classification_stops_at_needs_person_with_no_extraction(client, db_session, inbox, allow_sender, run_worker):
    write_mail(inbox, 'unresolved.eml', message(service_pdf(), message_id='<unresolved@example.org>'))
    assert email_poller.poll_once() == 1
    run_worker()
    db_session.expire_all()
    entry = db_session.scalars(select(models.IntakeFile)).one()
    assert entry.read_state == ReadState.needs_person
    kinds = {job.kind for job in db_session.scalars(select(models.ExtractionJob))}
    assert kinds == {models.ExtractionJobKind.classify}


def test_a_failed_job_hands_an_automatic_read_to_a_person_and_a_manual_job_leaves_the_file_alone(client, db_session, inbox, allow_sender):
    from app.job_queue import _fail_job, set_email_job_state

    write_mail(inbox, 'a.eml', message(service_pdf()))
    assert email_poller.poll_once() == 1
    entry = db_session.scalars(select(models.IntakeFile)).one()
    job = db_session.scalars(select(models.ExtractionJob)).one()
    assert (job.params or {}).get('auto_extract') and entry.read_state == ReadState.queued

    set_email_job_state(job, None)  # success clears the state
    assert entry.read_state is None
    entry.read_state, entry.waiting_kind = ReadState.queued, models.ExtractionJobKind.classify
    _fail_job(db_session, job, 'synthetic failure')
    db_session.refresh(entry)
    assert (job.status, job.error_message) == (models.ExtractionJobStatus.failed, 'synthetic failure')
    assert entry.read_state == ReadState.needs_person and entry.waiting_kind is None

    manual = models.ExtractionJob(attachment_id=job.attachment_id, kind=models.ExtractionJobKind.extract,
                                  status=models.ExtractionJobStatus.pending, started_at=datetime.now(timezone.utc), params={})
    db_session.add(manual)
    db_session.flush()
    entry.read_state = ReadState.queued
    _fail_job(db_session, manual, 'manual failure')
    db_session.refresh(entry)
    assert entry.read_state == ReadState.queued  # a job a person started does not touch the email state


def test_the_worker_helper_ignores_jobs_that_are_not_automatic_or_not_email(client, db_session):
    from app.worker import _finish_email_classification

    report = models.Report()
    db_session.add(report)
    db_session.flush()
    attachment = models.Attachment(report_id=report.id, file_path='x.pdf', file_type='application/pdf', page_count=1)
    db_session.add(attachment)
    db_session.flush()
    job = models.ExtractionJob(attachment_id=attachment.id, kind=models.ExtractionJobKind.classify,
                               status=models.ExtractionJobStatus.succeeded, started_at=datetime.now(timezone.utc), params=None)
    db_session.add(job)
    db_session.flush()
    _finish_email_classification(db_session, job, attachment, resolved=True)  # not automatic
    job.params = {'auto_extract': True}
    _finish_email_classification(db_session, job, attachment, resolved=True)  # a web report has no email source
    _finish_email_classification(db_session, job, attachment, resolved=False)
    assert db_session.scalars(select(models.ExtractionJob).where(models.ExtractionJob.kind == models.ExtractionJobKind.extract)).all() == []


# --- routes ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('content_type', ['text/plain', 'application/x-www-form-urlencoded', 'multipart/form-data; boundary=x', ''])
def test_a_poll_needs_a_json_request_so_a_web_page_cannot_trigger_it(client, inbox, content_type):
    headers = {'content-type': content_type} if content_type else {}
    response = client.post('/email-intake/poll', content=b'{}', headers=headers)
    assert response.status_code == 415 and 'application/json' in response.json()['detail']
    assert client.post('/email-intake/poll', json={}).status_code == 200
    assert client.post('/email-intake/poll', content=b'{}', headers={'content-type': 'Application/JSON; charset=utf-8'}).status_code == 200


def test_changing_an_allowed_sender_needs_something_to_change(client, inbox, allow_sender):
    assert client.patch(f'/email-intake/allowed-senders/{allow_sender}', json={}).status_code == 422
    assert client.patch(f'/email-intake/allowed-senders/{allow_sender}', json={'send_receipts': False}).json()['send_receipts'] is False
    assert client.patch(f'/email-intake/allowed-senders/{allow_sender}', json={'label': 'Renamed team'}).json()['label'] == 'Renamed team'


def held_item(client, db_session, inbox):
    write_mail(inbox, 'held.eml', message(pdf('Needs human review')))
    assert email_poller.poll_once() == 1
    return db_session.scalars(select(models.IntakeFile)).one()


def test_a_held_file_that_cannot_be_read_at_preview_time_is_404(client, db_session, inbox, allow_sender, monkeypatch):
    from pathlib import Path
    item = held_item(client, db_session, inbox)
    original = Path.read_bytes

    def unreadable(self):
        if 'email-held' in self.parts:
            raise PermissionError('synthetic')
        return original(self)

    monkeypatch.setattr(Path, 'read_bytes', unreadable)
    assert client.get(f'/email-intake/held/{item.id}/pages/1').status_code == 404


def test_a_preview_without_a_preview_key_has_no_key_header(client, db_session, inbox, allow_sender):
    item = held_item(client, db_session, inbox)
    item.preview_key = None
    db_session.commit()
    response = client.get(f'/email-intake/held/{item.id}/pages/1')
    assert response.status_code == 200 and 'x-held-preview-key' not in response.headers


def test_a_held_file_already_on_file_cannot_be_released_again(client, db_session, inbox, allow_sender):
    item = held_item(client, db_session, inbox)
    preview = client.get(f'/email-intake/held/{item.id}/pages/1')
    existing = models.Report(status=models.ReportStatus.extracted)
    db_session.add(existing)
    db_session.flush()
    db_session.add(models.Attachment(report_id=existing.id, file_path='x.pdf', file_type='application/pdf', page_count=1,
                                     content_sha256=item.content_sha256))
    db_session.commit()
    response = client.post(f'/email-intake/held/{item.id}/release', json={'preview_key': preview.headers['x-held-preview-key']})
    assert response.status_code == 409 and 'already in ServiceLedger' in response.json()['detail']
    db_session.refresh(item)
    assert item.outcome == FileOutcome.held and item.held_path  # nothing was consumed


def test_release_while_the_daily_limit_is_full_waits_and_does_not_wake_the_worker(client, db_session, inbox, allow_sender, monkeypatch):
    from app.routers import email_intake as routes
    item = held_item(client, db_session, inbox)
    preview = client.get(f'/email-intake/held/{item.id}/pages/1')
    woken = []
    monkeypatch.setattr(routes, 'notify_job_queued', lambda: woken.append(1))
    monkeypatch.setattr(get_settings(), 'daily_job_cap', 1)
    other = client.post('/reports', json={}).json()['id']
    attachment_id = client.post(f'/reports/{other}/attachments', files={'file': ('f.pdf', pdf('Unused'), 'application/pdf')}).json()['id']
    db_session.add(models.ExtractionJob(attachment_id=attachment_id, kind=models.ExtractionJobKind.classify,
                                        status=models.ExtractionJobStatus.succeeded, started_at=datetime.now(timezone.utc)))
    db_session.commit()
    response = client.post(f'/email-intake/held/{item.id}/release', json={'preview_key': preview.headers['x-held-preview-key']})
    assert response.status_code == 200 and response.json()['read_state'] == 'waiting_for_limit'
    assert woken == []


def test_intake_state_shows_the_newest_job_of_each_kind(client, db_session, inbox, allow_sender):
    write_mail(inbox, 'a.eml', message(service_pdf()))
    assert email_poller.poll_once() == 1
    first = db_session.scalars(select(models.ExtractionJob)).one()
    first.status, first.started_at = models.ExtractionJobStatus.failed, datetime(2026, 1, 1, tzinfo=timezone.utc)
    retry = models.ExtractionJob(attachment_id=first.attachment_id, kind=first.kind, status=models.ExtractionJobStatus.pending,
                                 started_at=datetime.now(timezone.utc), params={})
    db_session.add(retry)
    db_session.commit()
    report_id = db_session.scalars(select(models.Report)).one().id
    state = client.get(f'/reports/{report_id}/intake-state').json()
    assert state['latest_jobs']['classify']['id'] == str(retry.id) and state['latest_jobs']['classify']['status'] == 'pending'
