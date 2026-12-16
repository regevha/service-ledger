"""Unsubscribe links for email receipts (SL-134): base URL validation, token life cycle. Synthetic addresses only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app import models
from app.config import Settings
from app.services import receipt_unsubscribe as unsubscribe

ADDRESS = 'flow-team@example.org'


def hosted(url, **kwargs):
    """A hosted deployment: a shared password is set, so only an https base is allowed."""
    return Settings(_env_file=None, email_intake_enabled=True, shared_password='synthetic-password',
                    email_unsubscribe_base_url=url, **kwargs)


def local(url='', report_url='', **kwargs):
    """A local preview: no password, no built frontend, so loopback http is allowed."""
    return Settings(_env_file=None, email_intake_enabled=True, email_mailbox='imap', email_intake_local_no_auth=True,
                    shared_password='', frontend_dist_dir='', email_unsubscribe_base_url=url,
                    email_report_base_url=report_url, **kwargs)


@pytest.mark.parametrize('url, expected', [
    ('https://receipts.example.org', 'https://receipts.example.org'),
    ('https://receipts.example.org/', 'https://receipts.example.org'),
    ('  https://receipts.example.org  ', 'https://receipts.example.org'),
    ('https://receipts.example.org:8443', 'https://receipts.example.org:8443'),
    ('http://receipts.example.org', None),  # plain http only for loopback preview
    ('ftp://receipts.example.org', None),
    ('receipts.example.org', None),  # no scheme, so no hostname
    ('https://', None),
    ('', None),
    ('https://user@receipts.example.org', None),  # userinfo
    ('https://user:pw@receipts.example.org', None),
    ('https://receipts.example.org/path', None),  # a path would change where the token lands
    ('https://receipts.example.org/?a=1', None),
    ('https://receipts.example.org/#frag', None),
    ('https://receipts.example.org:99999', None),  # invalid port
    ('https://receipts.example.org:abc', None),
    ('https://receipts.example.org\\evil.invalid', None),
    ('https://receipts.example.org evil.invalid', None),
    ('https://receipts.example.org\tx', None),
    ('https://[::1', None),  # urlsplit itself refuses it
])
def test_hosted_base_url_validation(url, expected):
    assert unsubscribe.unsubscribe_base(hosted(url)) == expected


def test_nothing_is_offered_while_intake_is_off():
    off = Settings(_env_file=None, email_intake_enabled=False, shared_password='synthetic-password',
                   email_unsubscribe_base_url='https://receipts.example.org')
    assert unsubscribe.unsubscribe_base(off) is None


@pytest.mark.parametrize('url, expected', [
    ('http://127.0.0.1:5173', 'http://127.0.0.1:5173'),
    ('http://localhost:5173/', 'http://localhost:5173'),
    ('https://localhost', 'https://localhost'),
    ('http://[::1]:5173', 'http://[::1]:5173'),
    ('http://receipts.example.org', None),  # not loopback
    ('https://receipts.example.org', None),  # in preview mode only loopback is allowed
    ('http://127.0.0.1.evil.invalid', None),
    ('ftp://127.0.0.1', None),
])
def test_local_preview_allows_loopback_only(url, expected):
    assert unsubscribe.unsubscribe_base(local(url)) == expected


def test_local_preview_falls_back_to_the_report_base_but_hosted_does_not():
    assert unsubscribe.unsubscribe_base(local('', 'http://127.0.0.1:5173')) == 'http://127.0.0.1:5173'
    assert unsubscribe.unsubscribe_base(local('', '')) is None
    assert unsubscribe.unsubscribe_base(hosted('', email_report_base_url='https://app.example.org')) is None


def test_issue_link_keeps_the_token_in_the_fragment_and_stores_only_its_digest(db_session):
    settings = hosted('https://receipts.example.org')
    link = unsubscribe.issue_link(db_session, ADDRESS, settings)
    db_session.commit()
    base, token = link.split('#')
    assert base == 'https://receipts.example.org' + unsubscribe.UNSUBSCRIBE_PATH
    row = db_session.scalars(select(models.IntakeUnsubscribeToken)).one()
    assert row.address == ADDRESS and row.digest != token and token not in row.digest
    assert row.digest == unsubscribe._digest(token)
    other = unsubscribe.issue_link(db_session, ADDRESS, settings)
    assert other.split('#')[1] != token  # every link is new
    assert unsubscribe.issue_link(db_session, ADDRESS, hosted('http://receipts.example.org')) is None
    db_session.commit()
    assert len(db_session.scalars(select(models.IntakeUnsubscribeToken)).all()) == 2


def test_confirm_suppresses_receipts_for_a_valid_token_only(db_session):
    link = unsubscribe.issue_link(db_session, ADDRESS, hosted('https://receipts.example.org'))
    db_session.commit()
    token = link.split('#')[1]
    assert unsubscribe.confirm(db_session, 'not-a-known-token') is False
    assert db_session.scalars(select(models.IntakeNotificationOptOut)).all() == []
    assert unsubscribe.confirm(db_session, token) is True
    assert [row.address for row in db_session.scalars(select(models.IntakeNotificationOptOut))] == [ADDRESS]
    assert unsubscribe.confirm(db_session, token) is True  # confirming again changes nothing
    assert len(db_session.scalars(select(models.IntakeNotificationOptOut)).all()) == 1


def test_an_expired_token_does_nothing_and_pruning_removes_only_expired_rows(db_session):
    first = unsubscribe.issue_link(db_session, ADDRESS, hosted('https://receipts.example.org'))
    second = unsubscribe.issue_link(db_session, 'other-team@example.org', hosted('https://receipts.example.org'))
    db_session.commit()
    expired_token, live_token = first.split('#')[1], second.split('#')[1]
    expired = db_session.get(models.IntakeUnsubscribeToken, unsubscribe._digest(expired_token))
    expired.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()
    assert unsubscribe.confirm(db_session, expired_token) is False
    assert db_session.scalars(select(models.IntakeNotificationOptOut)).all() == []
    unsubscribe.prune_expired(db_session)
    db_session.commit()
    remaining = db_session.scalars(select(models.IntakeUnsubscribeToken)).all()
    assert [row.digest for row in remaining] == [unsubscribe._digest(live_token)]
    assert unsubscribe.confirm(db_session, live_token) is True


def test_link_lifetime_is_ninety_days(db_session):
    unsubscribe.issue_link(db_session, ADDRESS, hosted('https://receipts.example.org'))
    db_session.commit()
    row = db_session.scalars(select(models.IntakeUnsubscribeToken)).one()
    left = row.expires_at - datetime.now(timezone.utc)
    assert timedelta(days=89, hours=23) < left <= timedelta(days=90)
