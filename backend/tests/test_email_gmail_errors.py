"""Error branches of the Gmail client (SL-134, T7): scope errors, oversized responses, token refresh failures,
401/403/429/5xx, malformed JSON, and what the message-level calls do with a bad answer. The transport is httpx's
MockTransport; no network, synthetic credentials and message ids only."""
from __future__ import annotations

import base64
import json

import httpx
import pytest
from pydantic import SecretStr

from app.services import gmail_api
from app.services.gmail_api import (
    GMAIL_SCOPE,
    GmailClient,
    GmailMailbox,
    GmailReconnectRequired,
    GmailResponseTooLarge,
)
from tests.test_email_gmail_api import MAILBOX, SENDER, gmail_settings

gmail_settings = gmail_settings  # fixture, imported from the first Gmail test file
REAL_CLIENT = httpx.Client  # taken before any test patches it, so a test can install a second transport


def gmail_transport(monkeypatch, handler):
    monkeypatch.setattr(gmail_api.httpx, 'Client', lambda **options: REAL_CLIENT(transport=httpx.MockTransport(handler), **options))

SCOPE_ERROR_LIST = {'error': {'errors': [{'reason': 'insufficientPermissions'}]}}
SCOPE_ERROR_DETAILS = {'error': {'details': [{'reason': 'ACCESS_TOKEN_SCOPE_INSUFFICIENT'}]}}
RATE_LIMIT = {'error': {'errors': [{'reason': 'rateLimitExceeded'}], 'details': [{'reason': 'RATE_LIMIT_EXCEEDED'}]}}


class Google:
    """A scripted Google: token and profile answers that succeed unless overridden, an `api` answer for the rest."""

    def __init__(self, *, token=None, profile=None, api=None):
        self.token = token or (lambda request: httpx.Response(200, json={'access_token': 'synthetic-access', 'expires_in': 3600}))
        self.profile = profile or (lambda request: httpx.Response(200, json={'emailAddress': MAILBOX}))
        self.api = api or (lambda request: httpx.Response(200, json={}))
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        if request.url.host == 'oauth2.googleapis.com':
            return self.token(request)
        if request.url.path.endswith('/profile'):
            return self.profile(request)
        return self.api(request)

    def calls(self, kind):
        return [r for r in self.requests if (r.url.host == 'oauth2.googleapis.com') == (kind == 'token')
                and r.url.path.endswith('/profile') == (kind == 'profile')]


def client_for(settings, monkeypatch, **script):
    google = Google(**script)
    gmail_transport(monkeypatch, google)
    return GmailClient(settings), google


def failed(client, path='/messages', **kwargs):
    with pytest.raises(RuntimeError) as caught:
        client.request('GET', path, **kwargs)
    assert type(caught.value) is RuntimeError  # the generic failure, not a reconnect or too-large signal
    assert str(caught.value) == 'Gmail API request failed.'
    assert caught.value.__cause__ is None  # the provider's text never travels with the error
    return caught.value


def reconnect(client, path='/messages'):
    with pytest.raises(GmailReconnectRequired):
        client.request('GET', path)


# --- token refresh -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize('status, error', [
    (400, 'invalid_grant'), (400, 'invalid_client'), (400, 'unauthorized_client'), (400, 'invalid_scope'),
    (401, 'invalid_client'), (401, 'invalid_grant'),
])
def test_a_refused_refresh_token_asks_for_reconnection(gmail_settings, monkeypatch, status, error):
    client, google = client_for(gmail_settings, monkeypatch, token=lambda r: httpx.Response(status, json={'error': error}))
    reconnect(client)
    assert len(google.calls('token')) == 1 and google.calls('profile') == []


@pytest.mark.parametrize('response', [
    httpx.Response(400, json={'error': 'invalid_request'}),
    httpx.Response(400, json={'error': 'invalid_grant'}.get('missing', 'x')),
    httpx.Response(400, text='<html>bad gateway</html>'),
    httpx.Response(401, json={}),
    httpx.Response(429, json={'error': 'rate_limit_exceeded'}),
    httpx.Response(500, text='oops'),
    httpx.Response(503, json={'error': 'temporarily_unavailable'}),
    httpx.Response(200, text='not json at all'),
    httpx.Response(200, json=['not', 'an', 'object']),
    httpx.Response(200, json={'expires_in': 3600}),  # no access token
])
def test_other_refresh_failures_are_a_plain_failure_not_a_reconnection(gmail_settings, monkeypatch, response):
    client, google = client_for(gmail_settings, monkeypatch, token=lambda r: response)
    failed(client)
    assert google.calls('profile') == []  # nothing was asked of Gmail with a token that was never issued


@pytest.mark.parametrize('lifetime', [None, 'soon', [3600]])
def test_a_token_answer_without_a_usable_lifetime_is_a_plain_failure(gmail_settings, monkeypatch, lifetime):
    body = {'access_token': 'synthetic-access', 'expires_in': lifetime}
    if lifetime is None:
        del body['expires_in']
    client, google = client_for(gmail_settings, monkeypatch, token=lambda r: httpx.Response(200, json=body))
    failed(client)
    assert [r for r in google.requests if '/messages' in r.url.path] == []  # the unusable token was never used


def test_a_network_error_is_a_plain_failure(gmail_settings, monkeypatch):
    def down(request):
        raise httpx.ConnectError('synthetic: connection refused', request=request)

    client, _ = client_for(gmail_settings, monkeypatch, token=down)
    failed(client)
    client, _ = client_for(gmail_settings, monkeypatch, api=lambda r: (_ for _ in ()).throw(httpx.ReadTimeout('slow', request=r)))
    failed(client)


@pytest.mark.parametrize('scope, needs_reconnect', [
    (GMAIL_SCOPE, False),
    (None, False),  # a token answer without a scope field is taken as the requested scope
    ('https://www.googleapis.com/auth/gmail.readonly', True),
    (GMAIL_SCOPE + ' https://www.googleapis.com/auth/gmail.send', True),  # more than asked for is refused too
    ('', True),
])
def test_the_token_must_carry_exactly_the_modify_scope(gmail_settings, monkeypatch, scope, needs_reconnect):
    body = {'access_token': 'synthetic-access', 'expires_in': 3600}
    if scope is not None:
        body['scope'] = scope
    client, _ = client_for(gmail_settings, monkeypatch, token=lambda r: httpx.Response(200, json=body))
    if needs_reconnect:
        reconnect(client)
    else:
        assert client.request('GET', '/messages') == {}


@pytest.mark.parametrize('response, expected', [
    (httpx.Response(401, json={}), 'reconnect'),
    (httpx.Response(403, json=SCOPE_ERROR_LIST), 'reconnect'),
    (httpx.Response(403, json=SCOPE_ERROR_DETAILS), 'reconnect'),
    (httpx.Response(403, json=RATE_LIMIT), 'failure'),
    (httpx.Response(403, text='forbidden'), 'failure'),
    (httpx.Response(429, json={}), 'failure'),
    (httpx.Response(500, json={}), 'failure'),
    (httpx.Response(200, json={}), 'failure'),  # no address in the profile
    (httpx.Response(200, json={'emailAddress': None}), 'failure'),
    (httpx.Response(200, text='not json'), 'failure'),
    (httpx.Response(200, json={'emailAddress': 'other@example.org'}), 'reconnect'),  # wrong mailbox
])
def test_profile_check_failures(gmail_settings, monkeypatch, response, expected):
    client, google = client_for(gmail_settings, monkeypatch, profile=lambda r: response)
    if expected == 'reconnect':
        reconnect(client)
    else:
        failed(client)
    assert [r.url.path for r in google.requests if '/messages' in r.url.path] == []  # the inbox was never read


def test_the_profile_address_is_compared_ignoring_case(gmail_settings, monkeypatch):
    client, _ = client_for(gmail_settings, monkeypatch, profile=lambda r: httpx.Response(200, json={'emailAddress': MAILBOX.upper()}))
    assert client.request('GET', '/messages') == {}


def test_a_token_that_is_about_to_expire_is_renewed_on_the_next_call(gmail_settings, monkeypatch):
    client, google = client_for(gmail_settings, monkeypatch, token=lambda r: httpx.Response(
        200, json={'access_token': 'synthetic-access', 'expires_in': 30}))  # inside the one minute safety margin
    client.request('GET', '/messages')
    client.request('GET', '/messages')
    assert len(google.calls('token')) == 2
    longer, google = client_for(gmail_settings, monkeypatch)
    longer.request('GET', '/messages')
    longer.request('GET', '/messages')
    assert len(google.calls('token')) == 1


# --- answers to an API call --------------------------------------------------------------------------------------

def test_a_second_unauthorized_answer_asks_for_reconnection_after_one_renewal(gmail_settings, monkeypatch):
    client, google = client_for(gmail_settings, monkeypatch, api=lambda r: httpx.Response(401, json={}))
    reconnect(client)
    assert len(google.calls('token')) == 2  # the first token, and one renewal; not a loop


@pytest.mark.parametrize('body', [SCOPE_ERROR_LIST, SCOPE_ERROR_DETAILS])
def test_a_scope_error_asks_for_reconnection(gmail_settings, monkeypatch, body):
    client, _ = client_for(gmail_settings, monkeypatch, api=lambda r: httpx.Response(403, json=body))
    reconnect(client)


@pytest.mark.parametrize('response', [
    httpx.Response(403, json=RATE_LIMIT),
    httpx.Response(403, text='<html>forbidden</html>'),
    httpx.Response(403, content=b''),
    httpx.Response(403, json={'error': 'a string, not an object'}),
    httpx.Response(403, json={'error': {'errors': 'not a list'}}),
    httpx.Response(403, json={'error': {'errors': [{'reason': 'insufficientPermissions'}][0]}}),
    httpx.Response(404, json={}),
    httpx.Response(429, json={'error': {'status': 'RESOURCE_EXHAUSTED'}}, headers={'Retry-After': '30'}),
    httpx.Response(500, text='backend error'),
    httpx.Response(502, text=''),
    httpx.Response(503, json={'error': {'status': 'UNAVAILABLE'}}),
    httpx.Response(302, headers={'Location': 'https://elsewhere.invalid/steal'}),
    httpx.Response(200, text='{"truncated":'),
    httpx.Response(200, text='not json'),
    httpx.Response(200, json=['a', 'list']),
    httpx.Response(200, json='a string'),
    httpx.Response(200, json=7),
])
def test_other_http_and_body_errors_are_a_plain_failure_without_retry(gmail_settings, monkeypatch, response):
    client, google = client_for(gmail_settings, monkeypatch, api=lambda r: response)
    failed(client)
    api_calls = [r for r in google.requests if r.url.host == 'gmail.googleapis.com' and not r.url.path.endswith('/profile')]
    assert len(api_calls) == 1  # no automatic retry on 403, 429, 5xx or a bad body
    assert all(r.url.host != 'elsewhere.invalid' for r in google.requests)  # a redirect is never followed


def test_an_empty_answer_is_an_empty_object(gmail_settings, monkeypatch):
    client, _ = client_for(gmail_settings, monkeypatch, api=lambda r: httpx.Response(200, content=b''))
    assert client.request('POST', '/messages/ab/trash') == {}


def test_a_response_over_the_limit_is_cut_off_and_reported_as_too_large(gmail_settings, monkeypatch):
    body = json.dumps({'raw': 'A' * 5000})
    client, _ = client_for(gmail_settings, monkeypatch, api=lambda r: httpx.Response(200, text=body))
    with pytest.raises(GmailResponseTooLarge):
        client.request('GET', '/messages/ab', limit=1000)
    assert client.request('GET', '/messages/ab', limit=len(body)) == {'raw': 'A' * 5000}  # exactly the limit is allowed


def test_errors_never_carry_tokens_or_provider_text(gmail_settings, monkeypatch):
    secret_text = 'synthetic-secret-text-from-provider'
    client, _ = client_for(gmail_settings, monkeypatch, api=lambda r: httpx.Response(500, json={'error': secret_text}))
    error = failed(client)
    assert secret_text not in repr(error) and 'synthetic-access' not in repr(error)
    assert 'synthetic-refresh' not in repr(client.credentials) and 'synthetic-secret' not in repr(client.credentials)


# --- credentials -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('payload', [
    'not json', '[]', '{}', '"text"', 'null',
    json.dumps({'client_id': 'a', 'client_secret': 'b', 'refresh_token': 'c'}),  # no mailbox
    json.dumps({'client_id': ' ', 'client_secret': 'b', 'refresh_token': 'c', 'mailbox': MAILBOX}),
    json.dumps({'client_id': 'a', 'client_secret': ' ', 'refresh_token': 'c', 'mailbox': MAILBOX}),
    json.dumps({'client_id': 'a', 'client_secret': 'b', 'refresh_token': '', 'mailbox': MAILBOX}),
    json.dumps({'client_id': 'a', 'client_secret': 'b', 'refresh_token': 'c', 'mailbox': 'other@example.org'}),
])
def test_bad_credentials_are_refused_without_echoing_them(gmail_settings, monkeypatch, payload):
    monkeypatch.setattr(gmail_settings, 'email_gmail_oauth', SecretStr(payload))
    with pytest.raises(ValueError) as caught:
        GmailClient(gmail_settings)
    assert caught.value.__cause__ is None and 'synthetic' not in str(caught.value) and payload[:20] not in str(caught.value)


def test_the_mailbox_address_in_the_credentials_is_compared_ignoring_case(gmail_settings, monkeypatch):
    payload = json.dumps({'client_id': 'a', 'client_secret': 'b', 'refresh_token': 'c', 'mailbox': f' {MAILBOX.upper()} '})
    monkeypatch.setattr(gmail_settings, 'email_gmail_oauth', SecretStr(payload))
    assert GmailClient(gmail_settings).credentials.mailbox.strip().casefold() == MAILBOX


# --- the mailbox: what a bad answer does to a message ------------------------------------------------------------

def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip('=')


def inbox_of(entries, *, metadata=None, raw=None, trash=None):
    """A Google whose INBOX lists `entries`; `metadata` and `raw` give the answers for format=metadata / format=raw."""
    def api(request):
        path = request.url.path
        if path.endswith('/trash'):
            return (trash or (lambda r: httpx.Response(200, json={})))(request)
        if path.endswith('/messages'):
            return httpx.Response(200, json={'messages': entries})
        which = metadata if request.url.params['format'] == 'metadata' else raw
        return which(request)
    return api


def good_metadata(size=100, labels=('INBOX',), headers=()):
    return lambda r: httpx.Response(200, json={
        'internalDate': '1760000000000', 'sizeEstimate': size, 'labelIds': list(labels),
        'payload': {'headers': [{'name': n, 'value': v} for n, v in headers]},
    })


def fetch_all(settings, monkeypatch, entries, **script):
    google = Google(api=inbox_of(entries, **script))
    gmail_transport(monkeypatch, google)
    mailbox = GmailMailbox(settings).__enter__()  # stays entered: the tests acknowledge afterwards
    return list(mailbox.fetch()), mailbox, google


@pytest.mark.parametrize('entry', [
    {'id': '../etc', 'threadId': 'ac'}, {'id': 'AB', 'threadId': 'ac'}, {'id': 'ab', 'threadId': 'AC'},
    {'id': 'a' * 65, 'threadId': 'ac'}, {'id': '', 'threadId': 'ac'}, {'id': 'ab', 'threadId': 'a/b'},
    {'id': 'ab?x=1', 'threadId': 'ac'},
])
def test_a_message_or_thread_id_that_is_not_hex_is_refused_before_any_request_uses_it(gmail_settings, monkeypatch, entry):
    google = Google(api=inbox_of([entry], metadata=good_metadata(), raw=lambda r: httpx.Response(200, json={'raw': ''})))
    gmail_transport(monkeypatch, google)
    with GmailMailbox(gmail_settings) as mailbox, pytest.raises(RuntimeError, match='Invalid Gmail message identifier'):
        list(mailbox.fetch())
    assert not [r for r in google.requests if '/messages/' in r.url.path]


def test_a_message_that_left_the_inbox_is_skipped(gmail_settings, monkeypatch):
    items, mailbox, google = fetch_all(gmail_settings, monkeypatch, [{'id': 'ab', 'threadId': 'ac'}],
                                       metadata=good_metadata(labels=('TRASH',)), raw=lambda r: pytest.fail('raw fetched'))
    assert items == []
    with pytest.raises(ValueError, match='not fetched'):
        mailbox.acknowledge('ab')


def test_a_listing_without_messages_is_empty_and_at_most_max_messages_are_read(gmail_settings, monkeypatch):
    items, _, _ = fetch_all(gmail_settings, monkeypatch, [], metadata=good_metadata())
    assert items == []
    entries = [{'id': f'{n:x}', 'threadId': 'ac'} for n in range(30)]
    items, _, _ = fetch_all(gmail_settings, monkeypatch, entries, metadata=good_metadata(),
                            raw=lambda r: httpx.Response(200, json={'raw': b64(b'From: a@example.org\r\n\r\n')}))
    assert len(items) == 20


def test_a_raw_answer_over_the_response_limit_gives_headers_only(gmail_settings, monkeypatch):
    monkeypatch.setattr(gmail_settings, 'email_max_message_bytes', 1000)
    items, _, _ = fetch_all(
        gmail_settings, monkeypatch, [{'id': 'ab', 'threadId': 'ac'}],
        metadata=good_metadata(size=900, headers=[('From', SENDER)]),
        raw=lambda r: httpx.Response(200, json={'raw': 'A' * 20_000}),  # the estimate was low; the answer is huge
    )
    item, = items
    assert item.raw is None and item.headers == f'From: {SENDER}\r\n\r\n'.encode() and item.thread_id == 'ac'


def test_a_raw_message_that_decodes_larger_than_the_limit_gives_headers_only(gmail_settings, monkeypatch):
    monkeypatch.setattr(gmail_settings, 'email_max_message_bytes', 1000)
    items, _, _ = fetch_all(
        gmail_settings, monkeypatch, [{'id': 'ab', 'threadId': 'ac'}],
        metadata=good_metadata(size=10, headers=[('From', SENDER)]),
        raw=lambda r: httpx.Response(200, json={'raw': b64(b'x' * 1001)}),
    )
    assert items[0].raw is None and items[0].headers is not None
    items, _, _ = fetch_all(
        gmail_settings, monkeypatch, [{'id': 'ab', 'threadId': 'ac'}],
        metadata=good_metadata(size=10), raw=lambda r: httpx.Response(200, json={'raw': b64(b'x' * 1000)}))
    assert items[0].raw == b'x' * 1000  # exactly the limit is allowed


@pytest.mark.parametrize('raw', ['!!!not-base64!!!', 'a b c', 'ab\ncd', 'éééé'])
def test_raw_message_that_is_not_base64_is_a_failure(gmail_settings, monkeypatch, raw):
    google = Google(api=inbox_of([{'id': 'ab', 'threadId': 'ac'}], metadata=good_metadata(),
                                  raw=lambda r: httpx.Response(200, json={'raw': raw})))
    gmail_transport(monkeypatch, google)
    with GmailMailbox(gmail_settings) as mailbox, pytest.raises(RuntimeError, match='Invalid Gmail message encoding'):
        list(mailbox.fetch())


def test_a_raw_answer_without_the_raw_field_is_a_failure(gmail_settings, monkeypatch):
    google = Google(api=inbox_of([{'id': 'ab', 'threadId': 'ac'}], metadata=good_metadata(), raw=lambda r: httpx.Response(200, json={})))
    gmail_transport(monkeypatch, google)
    with GmailMailbox(gmail_settings) as mailbox, pytest.raises(KeyError):
        list(mailbox.fetch())


@pytest.mark.parametrize('headers, expected', [
    ([('From', SENDER), ('Subject', 'Report')], b'From: ' + SENDER.encode() + b'\r\nSubject: Report\r\n\r\n'),
    ([('Subject', 'folded\r\n  value')], b'Subject: folded value\r\n\r\n'),  # folding is undone, order kept
    ([('From', SENDER), ('Bad Name', 'x')], None),  # a name that is not a token
    ([('From', 'a@example.org\r\nAuthentication-Results: mx; dmarc=pass')], None),  # a fabricated header line
    ([('X-Bad', 'line\nbreak')], None),
    ([('', 'x')], None),
    ([], b'\r\n\r\n'),  # no headers at all: an empty block, which carries no sender
])
def test_metadata_headers_keep_order_and_refuse_injected_lines(headers, expected):
    metadata = {'payload': {'headers': [{'name': n, 'value': v} for n, v in headers]}}
    assert gmail_api._metadata_headers(metadata) == expected


def test_scope_error_detection_ignores_everything_else():
    assert gmail_api._scope_error(json.dumps(SCOPE_ERROR_LIST).encode())
    assert gmail_api._scope_error(json.dumps(SCOPE_ERROR_DETAILS).encode())
    for content in (b'', b'not json', b'[]', b'{}', b'{"error": 1}', b'{"error": {"errors": 5}}', b'{"error": {"errors": [5]}}',
                    json.dumps(RATE_LIMIT).encode()):
        assert not gmail_api._scope_error(content)


def test_a_failed_trash_keeps_the_message_for_a_retry(gmail_settings, monkeypatch):
    answers = iter([httpx.Response(503, json={}), httpx.Response(200, json={})])
    items, mailbox, google = fetch_all(
        gmail_settings, monkeypatch, [{'id': 'ab', 'threadId': 'ac'}], metadata=good_metadata(),
        raw=lambda r: httpx.Response(200, json={'raw': b64(b'From: a@example.org\r\n\r\n')}),
        trash=lambda r: next(answers))
    with pytest.raises(RuntimeError, match='Gmail API request failed'):
        mailbox.acknowledge(items[0].ref)
    mailbox.acknowledge(items[0].ref)  # the retry works: the reference was not forgotten
    with pytest.raises(ValueError, match='not fetched'):
        mailbox.acknowledge(items[0].ref)  # and a handled message cannot be acknowledged twice
    trashed = [r for r in google.requests if r.url.path.endswith('/trash')]
    assert len(trashed) == 2 and all(r.method == 'POST' and r.url.path.endswith('/messages/ab/trash') for r in trashed)


def test_entering_the_mailbox_again_forgets_earlier_messages(gmail_settings, monkeypatch):
    items, mailbox, _ = fetch_all(gmail_settings, monkeypatch, [{'id': 'ab', 'threadId': 'ac'}], metadata=good_metadata(),
                                  raw=lambda r: httpx.Response(200, json={'raw': b64(b'From: a@example.org\r\n\r\n')}))
    with mailbox:
        with pytest.raises(ValueError, match='not fetched'):
            mailbox.acknowledge(items[0].ref)
