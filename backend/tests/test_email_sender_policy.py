"""Who is let in (SL-134, T2 and T4): the allow list holds addresses only, and a mailbox that can verify the sender
must have its trusted server vouch for the From address. Synthetic addresses on example.org / example.invalid."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app import email_poller, models
from app.config import get_settings
from app.services.email_intake import find_sender
from app.services.mailbox import FolderMailbox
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

OTHER = 'other-team@example.org'  # same domain as SENDER, never listed


def add_domain_row(db_session, value='example.org'):
    row = models.IntakeAllowEntry(kind=models.IntakeAllowKind.domain, value=value, label='Retired domain')
    db_session.add(row)
    db_session.commit()
    return row



# --- T4: addresses only -----------------------------------------------------------------------------------------

def test_an_address_in_a_listed_domain_is_ignored_unless_it_is_listed_itself(client, db_session, inbox, allow_sender):
    write_mail(inbox, 'listed.eml', message(service_pdf(), message_id='<listed@example.org>'))
    write_mail(inbox, 'neighbour.eml', message(pdf('Neighbour report'), sender=OTHER, message_id='<neighbour@example.org>'))
    assert email_poller.poll_once() == 2
    rows = db_session.scalars(select(models.IntakeMessage)).all()
    by_outcome = {row.outcome: row for row in rows}
    assert set(by_outcome) == {models.IntakeMessageOutcome.processed, models.IntakeMessageOutcome.unknown_sender}
    ignored = by_outcome[models.IntakeMessageOutcome.unknown_sender]
    assert ignored.sender_address is None and ignored.sender_label is None  # the address is not even kept
    assert len(client.get('/reports').json()) == 1
    assert [str(reply['To']) for reply in replies(inbox)] == [SENDER]  # the neighbour gets no answer at all


def test_a_domain_row_in_the_table_grants_nothing(client, db_session, inbox):
    add_domain_row(db_session)
    write_mail(inbox, 'neighbour.eml', message(pdf('Neighbour report'), sender=OTHER))
    assert email_poller.poll_once() == 1
    row = db_session.scalars(select(models.IntakeMessage)).one()
    assert row.outcome == models.IntakeMessageOutcome.unknown_sender
    assert client.get('/reports').json() == []
    assert not inbox[1].exists() or replies(inbox) == []
    assert db_session.scalars(select(models.IntakeFile)).all() == []


def test_a_domain_row_does_not_hide_the_address_that_is_listed(client, db_session, inbox, allow_sender):
    add_domain_row(db_session)
    write_mail(inbox, 'listed.eml', message(pdf('Listed sender report')))
    assert email_poller.poll_once() == 1
    assert db_session.scalars(select(models.IntakeMessage)).one().outcome == models.IntakeMessageOutcome.processed


def test_find_sender_matches_address_rows_only(db_session):
    add_domain_row(db_session)  # the table itself only allows a domain row to hold a bare domain
    assert find_sender(db_session, SENDER) is None
    assert find_sender(db_session, OTHER) is None
    row = models.IntakeAllowEntry(kind=models.IntakeAllowKind.address, value=SENDER, label='Listed')
    db_session.add(row)
    db_session.commit()
    assert find_sender(db_session, SENDER) is row
    assert find_sender(db_session, OTHER) is None  # an address row matches that address and no other


def test_the_api_lists_and_edits_address_entries_only(client, db_session, inbox):
    row = add_domain_row(db_session)
    assert client.get('/email-intake/allowed-senders').json() == []
    assert client.patch(f'/email-intake/allowed-senders/{row.id}', json={'send_receipts': False}).status_code == 404
    assert client.post('/email-intake/allowed-senders', json={'kind': 'domain', 'value': 'example.org', 'label': 'Lab'}).status_code == 422


# --- T2 end to end: a mailbox that can verify must have its trusted server vouch for the sender ----------------

@pytest.fixture
def verifying_mailbox(client, inbox, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, 'shared_password', 'synthetic-demo-password')
    monkeypatch.setattr(settings, 'email_mailbox', 'imap')
    monkeypatch.setattr(settings, 'email_trusted_authserv_id', 'mx.test')
    monkeypatch.setattr(email_poller, 'mailbox_setup_error', lambda _: None)
    monkeypatch.setattr(email_poller, 'create_mailbox', lambda _: FolderMailbox(inbox[0]))
    return ('operator', 'synthetic-demo-password')


def mail_with(results: list[str], **options) -> bytes:
    headers = ''.join(f'Authentication-Results: {value}\r\n' for value in results)
    return headers.encode() + message(service_pdf(), **options)


@pytest.mark.parametrize('results, outcome', [
    (['mx.test; spf=pass smtp.mailfrom=bounce@example.org'], 'processed'),
    (['mx.test; dmarc=pass header.from=example.org'], 'processed'),
    (['evil.invalid; dmarc=fail', 'mx.test; dmarc=pass header.from=example.org'], 'processed'),
    (['mx.test; spf=pass smtp.mailfrom=bounce@other.invalid'], 'sender_not_verified'),
    (['mx.test; spf=fail smtp.mailfrom=bounce@example.org'], 'sender_not_verified'),
    (['mx.test; spf=pass'], 'sender_not_verified'),
    (['evil.invalid; dmarc=pass header.from=example.org', 'mx.test; dmarc=fail'], 'sender_not_verified'),
    (['evil.invalid; dmarc=pass header.from=example.org'], 'sender_not_verified'),
    (['mx.test (dmarc=pass); dmarc=fail'], 'sender_not_verified'),
    ([], 'sender_not_verified'),
])
def test_sender_verification_decides_whether_the_message_is_read(client, db_session, inbox, allow_sender,
                                                                 verifying_mailbox, results, outcome):
    write_mail(inbox, 'mail.eml', mail_with(results))
    assert email_poller.poll_once() == 1
    row = db_session.scalars(select(models.IntakeMessage)).one()
    assert row.outcome.value == outcome
    assert len(client.get('/reports', auth=verifying_mailbox).json()) == (1 if outcome == 'processed' else 0)
    if outcome != 'processed':
        assert row.sender_address is None  # the unverified claim is not kept
        assert not inbox[1].exists()  # and not answered: it could be a forged sender
