"""Error and fallback branches of the mailbox adapters (SL-134). IMAP is a MagicMock; folders are tmp_path."""
from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest

from app.config import Settings
from app.services import mailbox as mailbox_module
from app.services.gmail_api import GmailMailbox
from app.services.mailbox import FolderMailbox, ImapMailbox, create_mailbox

METADATA = b'1 (UID 41 RFC822.SIZE 6 INTERNALDATE "26-Nov-2026 10:00:00 +0000")'


def settings(**kwargs):
    return Settings(_env_file=None, **kwargs)


def imap_client(capability=b'IMAP4rev1 MOVE'):
    client = MagicMock()
    client.capability.return_value = ('OK', [capability])
    client.select.return_value = ('OK', [b'1'])
    return client


def connect(client, **options):
    """An entered ImapMailbox on `client`; the caller closes it."""
    patcher = patch('app.services.mailbox.imaplib.IMAP4_SSL', return_value=client)
    patcher.start()
    box = ImapMailbox(settings(**options), max_messages=5)
    box.__enter__()
    patcher.stop()
    return box


# --- folder ---------------------------------------------------------------------------------------------------

def test_folder_skips_links_directories_and_other_extensions(tmp_path):
    (tmp_path / 'real.eml').write_bytes(b'From: a@example.invalid\n\n')
    (tmp_path / 'notes.txt').write_bytes(b'ignored')
    (tmp_path / 'folder.eml').mkdir()
    outside = tmp_path.parent / f'{tmp_path.name}-outside.eml'
    outside.write_bytes(b'secret outside the inbox')
    os.symlink(outside, tmp_path / 'link.eml')
    with FolderMailbox(tmp_path) as box:
        refs = [message.ref for message in box.fetch()]
        assert refs == ['real.eml']
        with pytest.raises(KeyError):
            box.acknowledge('link.eml')  # never yielded, so never deletable
    assert outside.exists() and (tmp_path / 'link.eml').is_symlink()


def test_folder_oversize_without_a_header_block_has_no_headers(tmp_path):
    (tmp_path / 'a.eml').write_bytes(b'x' * 300)  # no blank line at all
    (tmp_path / 'b.eml').write_bytes(b'From: a@example.invalid\r\n\r\n' + b'x' * 300)
    with FolderMailbox(tmp_path, max_message_bytes=100) as box:
        first, second = list(box.fetch())
    assert first.raw is None and first.headers is None
    assert second.raw is None and second.headers == b'From: a@example.invalid\r\n\r\n'


def test_folder_creates_a_missing_directory_and_acknowledging_twice_fails(tmp_path):
    target = tmp_path / 'not-yet' / 'inbox'
    with FolderMailbox(target) as box:
        assert target.is_dir() and list(box.fetch()) == []
    (target / 'a.eml').write_bytes(b'From: a@example.invalid\n\n')
    with FolderMailbox(target) as box:
        message, = list(box.fetch())
        box.acknowledge(message.ref)
        with pytest.raises(KeyError):
            box.acknowledge(message.ref)


@pytest.mark.parametrize('data, expected', [
    (b'From: a@example.invalid\r\n\r\nbody', b'From: a@example.invalid\r\n\r\n'),
    (b'From: a@example.invalid\n\nbody', b'From: a@example.invalid\n\n'),
    (b'From: a@example.invalid\nTo: x', None),  # a header block that is not closed is not exposed
    (b'', None),
    (b'x' * 70000 + b'\r\n\r\n', None),  # the separator lies beyond the 64 KiB window
])
def test_header_snapshot_is_only_a_complete_block(data, expected):
    assert mailbox_module._headers(data) == expected


# --- IMAP -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('failure', ['connect', 'login', 'capability', 'select', 'select_not_ok'])
def test_imap_connection_failures_are_one_generic_error_and_log_out(failure):
    client = imap_client()
    if failure == 'login':
        client.login.side_effect = OSError('synthetic-secret-detail')
    if failure == 'capability':
        client.capability.return_value = ('NO', [b'denied'])
    if failure == 'select':
        client.select.side_effect = OSError('synthetic')
    if failure == 'select_not_ok':
        client.select.return_value = ('NO', [b'no such folder'])
    connection = patch('app.services.mailbox.imaplib.IMAP4_SSL', return_value=client)
    if failure == 'connect':
        connection = patch('app.services.mailbox.imaplib.IMAP4_SSL', side_effect=OSError('synthetic-secret-detail'))
    with connection:
        with pytest.raises(RuntimeError, match='^mailbox connection failed$') as caught:
            with ImapMailbox(settings(email_username='synthetic', email_app_password='synthetic-secret')):
                pass
    assert 'secret' not in str(caught.value) and caught.value.__cause__ is None
    if failure != 'connect':
        client.logout.assert_called_once()


def test_a_logout_that_fails_is_swallowed():
    client = imap_client()
    client.logout.side_effect = OSError('synthetic')
    with patch('app.services.mailbox.imaplib.IMAP4_SSL', return_value=client):
        with ImapMailbox(settings()):
            pass
    box = ImapMailbox(settings())
    box.__exit__()  # never entered: nothing to close


def test_fetch_and_acknowledge_need_an_entered_mailbox():
    box = ImapMailbox(settings())
    with pytest.raises(RuntimeError, match='enter mailbox context'):
        list(box.fetch())
    with pytest.raises(ValueError, match='not fetched'):
        box.acknowledge('1')


@pytest.mark.parametrize('answers, message', [
    ([('NO', [b'busy'])], 'mailbox operation failed'),
    ([('OK', [b'41; rm']),], 'invalid mailbox UID'),
    ([('OK', [b'41']), ('OK', [b'1 (UID 41)'])], 'missing mailbox metadata'),  # no size, no date
    ([('OK', [b'41']), ('OK', [b'1 (RFC822.SIZE 6)'])], 'missing mailbox metadata'),
    ([('OK', [b'41']), ('OK', [METADATA]), ('OK', [(b'a', b'one'), (b'b', b'two')])], 'missing mailbox payload'),
    ([('OK', [b'41']), ('OK', [METADATA]), ('OK', [b'no literal'])], 'missing mailbox payload'),
    ([('OK', [b'41']), ('NO', [])], 'mailbox operation failed'),
])
def test_fetch_failures_are_errors_not_partial_messages(answers, message):
    client = imap_client()
    client.uid.side_effect = answers
    box = connect(client)
    with pytest.raises(RuntimeError, match=message):
        list(box.fetch())


def test_a_listing_with_no_messages_is_empty():
    client = imap_client()
    client.uid.side_effect = [('OK', [None])]
    assert list(connect(client).fetch()) == []


def test_a_payload_over_the_limit_falls_back_to_the_header_snapshot():
    client = imap_client()
    client.uid.side_effect = [('OK', [b'41']), ('OK', [METADATA]), ('OK', [(b'body', b'x' * 11)]),
                              ('OK', [(b'head', b'From: a@example.invalid\r\n\r\n')])]
    box = connect(client, email_max_message_bytes=10)
    box.settings.email_max_message_bytes = 10
    message, = list(box.fetch())
    assert message.raw is None and message.headers == b'From: a@example.invalid\r\n\r\n'


def test_headers_stay_empty_when_the_header_fetch_has_no_single_literal():
    client = imap_client()
    big = b'1 (UID 41 RFC822.SIZE 99999 INTERNALDATE "26-Nov-2026 10:00:00 +0000")'
    client.uid.side_effect = [('OK', [b'41']), ('OK', [big]), ('OK', [b'nothing'])]
    box = connect(client)
    box.settings.email_max_message_bytes = 10
    message, = list(box.fetch())
    assert message.raw is None and message.headers is None and message.ref == '41'


@pytest.mark.parametrize('folder', ['', 'Papierkorb ä', 'Tr\x07sh', 'Trash\nINBOX'])
def test_an_unusable_trash_folder_is_refused_before_anything_is_moved(folder):
    client = imap_client()
    client.uid.side_effect = [('OK', [b'41']), ('OK', [METADATA]), ('OK', [(b'body', b'hello!')])]
    box = connect(client, email_imap_trash_folder=folder)
    message, = list(box.fetch())
    with pytest.raises(ValueError, match='invalid mailbox Trash folder'):
        box.acknowledge(message.ref)
    assert [call.args[0] for call in client.uid.call_args_list] == ['search', 'fetch', 'fetch']  # no MOVE or COPY


def test_the_trash_folder_name_is_quoted_so_it_cannot_inject_arguments():
    client = imap_client()
    client.uid.side_effect = [('OK', [b'41']), ('OK', [METADATA]), ('OK', [(b'body', b'hello!')]), ('OK', [])]
    box = connect(client, email_imap_trash_folder='A "B" \\ C')
    message, = list(box.fetch())
    box.acknowledge(message.ref)
    assert client.uid.call_args_list[-1].args == ('MOVE', '41', r'"A \"B\" \\ C"')


@pytest.mark.parametrize('capability, failing_step', [
    (b'IMAP4rev1 MOVE', 'MOVE'),
    (b'IMAP4rev1 UIDPLUS', 'COPY'),
    (b'IMAP4rev1 UIDPLUS', 'STORE'),
    (b'IMAP4rev1 UIDPLUS', 'EXPUNGE'),
])
def test_a_failing_acknowledge_step_keeps_the_message_for_a_retry(capability, failing_step):
    client = imap_client(capability)
    fetch_answers = [('OK', [b'41']), ('OK', [METADATA]), ('OK', [(b'body', b'hello!')])]

    def uid(command, *args):
        if fetch_answers:
            return fetch_answers.pop(0)
        return ('NO', []) if command == failing_step else ('OK', [])

    client.uid.side_effect = uid
    box = connect(client)
    message, = list(box.fetch())
    with pytest.raises(RuntimeError, match='mailbox operation failed'):
        box.acknowledge(message.ref)
    failing_step_was_fixed = True
    client.uid.side_effect = lambda command, *args: ('OK', [])
    assert failing_step_was_fixed
    box.acknowledge(message.ref)  # the reference survived the failure, so the retry is possible
    with pytest.raises(ValueError, match='not fetched'):
        box.acknowledge(message.ref)


def test_a_failed_expunge_never_expunges_the_whole_mailbox():
    client = imap_client(b'IMAP4rev1 UIDPLUS')
    client.uid.side_effect = [('OK', [b'41']), ('OK', [METADATA]), ('OK', [(b'body', b'hello!')]),
                              ('OK', []), ('OK', []), ('NO', [])]
    box = connect(client)
    message, = list(box.fetch())
    with pytest.raises(RuntimeError):
        box.acknowledge(message.ref)
    client.expunge.assert_not_called()  # only the targeted UID EXPUNGE was tried


# --- factory ---------------------------------------------------------------------------------------------------

def test_create_mailbox_picks_the_adapter_from_the_setting(tmp_path, monkeypatch):
    assert isinstance(create_mailbox(settings(email_mailbox='folder', email_fake_inbox_dir=str(tmp_path))), FolderMailbox)
    assert isinstance(create_mailbox(settings(email_mailbox='imap')), ImapMailbox)
    gmail = settings(email_mailbox='gmail', email_intake_address='intake@example.org', email_gmail_oauth=(
        '{"client_id": "a", "client_secret": "b", "refresh_token": "c", "mailbox": "intake@example.org"}'))
    assert isinstance(create_mailbox(gmail), GmailMailbox)
