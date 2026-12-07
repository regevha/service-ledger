"""A failing write must not leave a partial file behind (SL-134, T6). The storage helper is shared by the web
upload and email intake, so both entry points are tested. Synthetic data only."""
from __future__ import annotations

import errno
import logging
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import email_poller, models
from app.config import get_settings
from app.main import app
from app.services import attachment_storage, email_intake
from app.services.documents import PDF
from tests import test_email_intake as email_helpers
from tests.test_email_intake import message, pdf, replies, service_pdf, write_mail

inbox = email_helpers.inbox
allow_sender = email_helpers.allow_sender


@pytest.fixture
def storage(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), 'attachment_storage_dir', str(tmp_path / 'attachments'))
    return tmp_path / 'attachments'


@pytest.fixture
def report_id(db_session):
    report = models.Report()
    db_session.add(report)
    db_session.commit()
    return report.id


def stored_files(storage: Path):
    return sorted(path for path in storage.rglob('*') if path.is_file())


class Failures(list):
    """The paths whose write failed; set `active = False` to let writes through again."""

    active = True


def failing_write(monkeypatch, *, partial: bool, error: OSError | None = None):
    """Make writing a stored PDF fail, after `partial` bytes reached the disk or before anything did."""
    original = Path.write_bytes
    calls = Failures()

    def write_bytes(self, data):
        if not calls.active or self.suffix != '.pdf' or 'email-held' in self.parts:
            return original(self, data)
        calls.append(self)
        if partial:
            original(self, data[: len(data) // 2])
        raise error or OSError(errno.ENOSPC, 'synthetic: no space left on device')

    monkeypatch.setattr(Path, 'write_bytes', write_bytes)
    return calls


@pytest.mark.parametrize('partial', [True, False])
def test_a_failed_write_removes_the_partial_file_and_raises(db_session, storage, report_id, monkeypatch, partial):
    calls = failing_write(monkeypatch, partial=partial)
    with pytest.raises(OSError) as caught:
        attachment_storage.store_attachment(db_session, report_id, service_pdf(), PDF, 'scan.pdf', pdf_pages=1, pdf_text='x')
    assert caught.value.errno == errno.ENOSPC  # the original error, not a replacement
    assert len(calls) == 1 and not calls[0].exists()
    assert stored_files(storage) == []
    assert not db_session.new  # no Attachment row was added to the transaction
    assert db_session.scalar(select(func.count()).select_from(models.Attachment)) == 0


def test_a_successful_write_keeps_the_file_and_adds_the_row(db_session, storage, report_id):
    data = service_pdf()
    attachment, path = attachment_storage.store_attachment(db_session, report_id, data, PDF, 'scan.pdf', pdf_pages=1, pdf_text='x')
    assert path.read_bytes() == data
    assert attachment in db_session.new and attachment.file_path == str(path)
    assert stored_files(storage) == [path]


def test_web_upload_that_cannot_be_written_leaves_nothing_and_can_be_retried(client, db_session, storage, monkeypatch):
    report = client.post('/reports', json={}).json()['id']
    calls = failing_write(monkeypatch, partial=True)
    with TestClient(app, raise_server_exceptions=False) as quiet:
        response = quiet.post(f'/reports/{report}/attachments', files={'file': ('scan.pdf', service_pdf(), 'application/pdf')})
    assert response.status_code == 500
    assert len(calls) == 1 and not calls[0].exists()
    assert stored_files(storage) == []
    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(models.Attachment)) == 0
    calls.active = False
    retry = client.post(f'/reports/{report}/attachments', files={'file': ('scan.pdf', service_pdf(), 'application/pdf')})
    assert retry.status_code in (200, 201)
    assert len(stored_files(storage)) == 1


def test_email_intake_that_cannot_write_keeps_the_message_and_leaves_no_partial_file(client, db_session, inbox, allow_sender,
                                                                                    monkeypatch):
    source = write_mail(inbox, 'mail.eml', message(service_pdf()))
    calls = failing_write(monkeypatch, partial=True)
    with pytest.raises(email_poller.IncompletePoll):
        email_poller.poll_once()
    assert calls and all(not call.exists() for call in calls)
    assert source.exists()  # not acknowledged: the next poll retries it
    assert client.get('/email-intake/log').json()['total'] == 0
    assert client.get('/reports').json() == []
    assert replies(inbox) == []
    calls.active = False
    assert email_poller.poll_once() == 1
    assert len(client.get('/reports').json()) == 1


def test_staged_files_that_cannot_be_removed_are_logged_not_raised(tmp_path, monkeypatch, caplog):
    kept = tmp_path / 'kept.pdf'
    kept.write_bytes(b'x')
    gone = tmp_path / 'gone.pdf'
    original = Path.unlink

    def unlink(self, missing_ok=False):
        if self.name == 'kept.pdf':
            raise PermissionError('synthetic')
        return original(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, 'unlink', unlink)
    with caplog.at_level(logging.WARNING, logger=email_intake.logger.name):
        email_intake.clean_paths([kept, gone, tmp_path / 'never-existed.pdf'])
    assert 'Could not remove a staged email intake file.' in caplog.text
    assert str(tmp_path) not in caplog.text  # no path in the log line
    assert kept.exists() and not gone.exists()


def test_a_second_report_gets_its_own_folder_and_names_stay_unique(db_session, storage):
    first, second = models.Report(), models.Report()
    db_session.add_all([first, second])
    db_session.commit()
    _, one = attachment_storage.store_attachment(db_session, first.id, pdf('One'), PDF, 'same.pdf', pdf_pages=1, pdf_text='x')
    _, two = attachment_storage.store_attachment(db_session, second.id, pdf('One'), PDF, 'same.pdf', pdf_pages=1, pdf_text='x')
    assert one.parent != two.parent and one.name != two.name
    assert uuid.UUID(one.stem) != uuid.UUID(two.stem)
