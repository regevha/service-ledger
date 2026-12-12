"""Poller branches left open by earlier tests (SL-134): receipts waiting for a read, a failed poll, a commit that
fails, a Gmail reconnect during acknowledge, setup messages. No sleeping: the waits are patched."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import SecretStr
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app import email_poller, models
from app.config import get_settings
from app.services.gmail_api import GmailReconnectRequired
from tests import test_email_intake as email_helpers
from tests.test_email_intake import message, replies, service_pdf, write_mail

inbox = email_helpers.inbox
allow_sender = email_helpers.allow_sender


class Disconnected:
    def send(self, *args):
        raise OSError('synthetic disconnect')


def test_receipts_wait_only_for_reads_that_are_still_queued(client, db_session, inbox, allow_sender, monkeypatch):
    assert email_poller._receipts_waiting_for_reading() is False  # nothing at all
    sender_factory = email_poller.create_sender
    monkeypatch.setattr(email_poller, 'create_sender', lambda _: Disconnected())  # the receipt stays pending
    write_mail(inbox, 'a.eml', message(service_pdf()))
    assert email_poller.poll_once() == 1
    db_session.expire_all()
    row = db_session.scalars(select(models.IntakeMessage)).one()
    assert row.reply_status == models.IntakeReplyStatus.pending
    assert row.files[0].read_state == models.IntakeReadState.queued
    assert email_poller._receipts_waiting_for_reading() is True
    row.files[0].read_state = models.IntakeReadState.needs_person  # the read finished or stopped
    db_session.commit()
    assert email_poller._receipts_waiting_for_reading() is False
    row.files[0].read_state = models.IntakeReadState.queued
    monkeypatch.setattr(email_poller, 'create_sender', sender_factory)
    db_session.commit()
    assert email_poller.poll_once() == 0  # the retry sends the receipt
    assert email_poller._receipts_waiting_for_reading() is False
    assert len(replies(inbox)) == 1


@pytest.mark.parametrize('live', [True, False])
def test_receipts_wait_for_the_read_only_when_the_model_is_live(client, inbox, allow_sender, monkeypatch, live):
    waits = []
    monkeypatch.setattr(get_settings(), 'use_live_claude', live)
    monkeypatch.setattr(email_poller, '_wait_for_receipt_details', lambda: waits.append(1))
    write_mail(inbox, 'a.eml', message(service_pdf()))
    assert email_poller.poll_once() == 1
    assert waits == ([1] if live else [])


def test_an_unexpected_error_in_the_poll_is_recorded_and_raised(client, inbox, monkeypatch):
    def broken(settings):
        raise RuntimeError('synthetic')

    monkeypatch.setattr(email_poller, '_poll_mailbox', broken)
    with pytest.raises(RuntimeError, match='synthetic'):
        email_poller.poll_once()
    assert client.get('/email-intake/status').json()['manual_check']['error_code'] == 'poll_failed'


def test_a_failed_commit_keeps_the_message_and_the_scan_for_a_replay(client, db_session, inbox, allow_sender, monkeypatch):
    """After COMMIT has started the outcome is unknown (a broken connection can hide a success), so the staged scan
    is kept; the message stays in the inbox and the next poll decides from the database."""
    source = write_mail(inbox, 'a.eml', message(service_pdf()))
    armed = [True]

    def fail_once(session):
        if armed[0]:
            armed[0] = False
            raise OSError('synthetic: connection lost during commit')

    event.listen(Session, 'before_commit', fail_once)
    try:
        with pytest.raises(email_poller.IncompletePoll):
            email_poller.poll_once()
    finally:
        event.remove(Session, 'before_commit', fail_once)
    assert source.exists() and client.get('/email-intake/log').json()['total'] == 0
    staged = [path for path in get_settings().attachment_storage_path.rglob('*.pdf')]
    assert len(staged) == 1  # kept on purpose
    assert email_poller.poll_once() == 1  # replay
    assert not source.exists() and client.get('/email-intake/log').json()['total'] == 1
    assert len(client.get('/reports').json()) == 1


def test_a_gmail_reconnect_during_acknowledge_stops_the_poll_without_receipts(client, db_session, inbox, allow_sender, monkeypatch):
    factory = email_poller.create_mailbox

    def reconnecting(settings):
        mailbox = factory(settings)

        def acknowledge(ref):
            raise GmailReconnectRequired('synthetic')

        mailbox.acknowledge = acknowledge
        return mailbox

    monkeypatch.setattr(email_poller, 'create_mailbox', reconnecting)
    source = write_mail(inbox, 'a.eml', message(service_pdf()))
    with pytest.raises(email_poller.IncompletePoll) as caught:
        email_poller.poll_once()
    assert caught.value.error_code == 'gmail_reconnect'
    assert source.exists() and replies(inbox) == []  # nothing is sent while the mailbox must be reconnected
    assert client.get('/email-intake/status').json()['manual_check']['error_code'] == 'gmail_reconnect'


@pytest.mark.parametrize('overrides, expected', [
    ({'email_mailbox': 'imap', 'email_trusted_authserv_id': 'mx.example.org', 'email_intake_address': 'intake@example.invalid'},
     'EMAIL_INTAKE_ADDRESS'),
    ({'email_mailbox': 'imap', 'email_trusted_authserv_id': 'mx.example.org', 'email_intake_address': 'no-at-sign'},
     'EMAIL_INTAKE_ADDRESS'),
    ({'email_mailbox': 'gmail', 'email_sender': 'folder', 'email_trusted_authserv_id': 'mx.example.org'}, 'Gmail API for both'),
    ({'email_mailbox': 'folder', 'email_sender': 'gmail'}, 'Gmail API for both'),
    ({'email_mailbox': 'gmail', 'email_sender': 'gmail', 'email_trusted_authserv_id': 'mx.example.org'}, 'EMAIL_GMAIL_OAUTH'),
])
def test_setup_messages(overrides, expected):
    base = {'email_mailbox': 'folder', 'email_sender': 'folder', 'imap_intake_allowed': True, 'email_trusted_authserv_id': '',
            'email_intake_address': 'intake@example.org', 'email_username': SecretStr(''), 'email_app_password': SecretStr(''),
            'email_gmail_oauth': SecretStr('not json')}
    assert expected in email_poller.mailbox_setup_error(SimpleNamespace(**{**base, **overrides}))
