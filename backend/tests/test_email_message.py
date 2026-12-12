from email.message import EmailMessage

import pytest

from app.services import email_message
from app.services.email_message import (
    MAX_ADDRESS_LENGTH,
    MAX_PARTS,
    authentication_verdict,
    parse_message,
)


def test_synthetic_message_attachments_and_stable_key():
    msg = EmailMessage()
    msg['From'] = 'Synthetic <sender@example.invalid>'
    msg['Message-ID'] = '<stable@example.invalid>'
    msg.set_content('ignored private body')
    msg.add_attachment(b'%PDF-fake', maintype='application', subtype='pdf', filename='private.pdf')
    parsed = parse_message(msg.as_bytes())
    assert parsed.from_address == 'sender@example.invalid'
    assert parsed.attachments[0].data == b'%PDF-fake'
    assert parsed.message_key == parse_message(msg.as_bytes()).message_key
    assert parsed.sender_verified is None
    assert 'private' not in repr(parsed)


def test_rejects_large_ambiguous_and_automatic_mail():
    assert parse_message(b'x' * 5, max_message_bytes=4).too_large
    assert parse_message(None).unreadable
    assert parse_message(b'From: a@example.invalid, b@example.invalid\n\n').from_address is None
    assert parse_message(b'Auto-Submitted: auto-replied\n\n').is_auto_reply
    assert parse_message(b'Return-Path: <>\n\n').is_auto_reply


def test_trusted_authentication_only_and_topmost_result():
    assert authentication_verdict(['mx.test; dmarc=pass'], 'mx.test', 'a@example.invalid')
    assert not authentication_verdict(['evil; dmarc=pass'], 'mx.test', 'a@example.invalid')
    assert not authentication_verdict(['mx.test; dmarc=fail', 'mx.test; dmarc=pass'], 'mx.test', 'a@example.invalid')
    assert not authentication_verdict(['mx.test; dkim=pass header.d=evil.invalid'], 'mx.test', 'a@example.invalid')


# --- T2: who may a message claim to come from (SL-134) -----------------------------------------------------------

FROM = 'a@example.org'
TRUSTED = 'mx.test'


def verdict(*headers, address=FROM):
    return authentication_verdict(list(headers), TRUSTED, address)


@pytest.mark.parametrize('header, expected', [
    # SPF pass, domain of smtp.mailfrom equals / is a parent of the From domain
    ('mx.test; spf=pass smtp.mailfrom=bounce@example.org', True),
    ('mx.test; spf=pass smtp.mailfrom=bounce@example.org smtp.helo=mail.other.invalid', True),
    ('mx.test; spf=pass smtp.mailfrom="bounce@example.org"', True),
    ('mx.test; spf=pass smtp.mailfrom=example.org', True),
    ('mx.test; SPF=PASS SMTP.MAILFROM=Bounce@Example.ORG', True),
    # SPF pass for a different domain: a pass that is not aligned proves nothing about the From address
    ('mx.test; spf=pass smtp.mailfrom=bounce@other.invalid', False),
    ('mx.test; spf=pass smtp.mailfrom=bounce@notexample.org', False),
    ('mx.test; spf=pass smtp.mailfrom=bounce@example.org.evil.invalid', False),
    ('mx.test; spf=pass smtp.mailfrom=bounce@sub.example.org', False),  # child of the From domain, not a parent
    ('mx.test; spf=pass smtp.mailfrom=bounce@org', False),  # a bare top-level domain is never aligned
    # SPF that did not pass
    ('mx.test; spf=fail smtp.mailfrom=bounce@example.org', False),
    ('mx.test; spf=softfail smtp.mailfrom=bounce@example.org', False),
    ('mx.test; spf=neutral smtp.mailfrom=bounce@example.org', False),
    ('mx.test; spf=none smtp.mailfrom=bounce@example.org', False),
    ('mx.test; spf=temperror smtp.mailfrom=bounce@example.org', False),
    # SPF pass without smtp.mailfrom (only the HELO name was checked)
    ('mx.test; spf=pass', False),
    ('mx.test; spf=pass smtp.helo=example.org', False),
    ('mx.test; spf=pass smtp.mailfrom=', False),
    # other methods
    ('mx.test; dmarc=pass header.from=example.org', True),
    ('mx.test; dkim=pass header.d=example.org', True),
    ('mx.test; dkim=pass header.d=other.invalid', False),
    ('mx.test; dkim=pass', False),
    ('mx.test; arc=pass header.d=example.org', False),
    ('mx.test; auth=pass smtp.auth=a@example.org', False),
    ('mx.test; none', False),
    ('mx.test', False),
    ('', False),
])
def test_sender_verification_by_method(header, expected):
    assert verdict(header) is expected


def test_one_passing_method_is_enough_and_a_failing_one_does_not_cancel_it():
    assert verdict('mx.test; spf=fail smtp.mailfrom=x@example.org; dkim=pass header.d=example.org')
    assert verdict('mx.test; dkim=fail header.d=example.org; spf=pass smtp.mailfrom=b@example.org')
    assert not verdict('mx.test; dkim=fail header.d=example.org; spf=softfail smtp.mailfrom=b@example.org')


def test_spf_alignment_follows_the_from_domain_of_the_message():
    header = 'mx.test; spf=pass smtp.mailfrom=bounce@example.org'
    assert verdict(header, address='a@mail.example.org')  # relaxed alignment: parent domain
    assert not verdict(header, address='a@example.com')
    assert not verdict(header, address='a@evilexample.org')


def test_only_the_trusted_servers_results_count_even_when_another_one_is_above():
    passing, failing = 'evil.invalid; dmarc=pass header.from=example.org', 'evil.invalid; dmarc=fail'
    trusted_fail, trusted_pass = 'mx.test; dmarc=fail', 'mx.test; dmarc=pass'
    assert not verdict(passing, trusted_fail)  # a forged pass above the real fail
    assert verdict(failing, trusted_pass)  # a foreign fail above the real pass changes nothing
    assert not verdict(passing)  # nobody trusted wrote a header
    assert not verdict(passing, 'other.invalid; spf=pass smtp.mailfrom=b@example.org')
    assert verdict(passing, trusted_pass, failing)
    assert not verdict(trusted_fail, trusted_pass, passing)  # the topmost trusted one decides


@pytest.mark.parametrize('header, expected', [
    ('mx.test (dmarc=pass); dmarc=fail', False),  # a comment cannot supply a result
    ('mx.test; dmarc=fail (dmarc=pass)', False),
    ('mx.test; dmarc=fail (x; dmarc=pass)', False),  # nor can a ';' inside a comment start a clause
    ('mx.test; dmarc=fail (google.com: domain of b@example.org designates 1.2.3.4 as permitted sender)', False),
    ('mx.test (v=1 comment); dmarc=pass (policy=none)', True),  # comments around a real result are ignored
    ('mx.test; spf=pass (domain of b@example.org) smtp.mailfrom=b@example.org', True),
    ('mx.test 1; dmarc=pass', True),  # authserv-id with a version number
    ('MX.TEST; dmarc=pass', True),
    ('(c) mx.test; dmarc=pass', True),  # a leading comment is white space, the id is still mx.test
])
def test_authentication_results_with_comments(header, expected):
    assert verdict(header) is expected


def test_a_nested_comment_cannot_start_a_forged_clause():
    assert not verdict('mx.test; dmarc=fail (a (b) ; dmarc=pass)')


@pytest.mark.parametrize('header, expected', [
    ('mx.test; dmarc=fail (a (b (c) ) ; dmarc=pass)', False),  # deeper nesting
    ('mx.test; dmarc=fail (a (b) c (d) ; dmarc=pass)', False),  # several nested comments
    ('mx.test; dmarc=fail (a \\) ; dmarc=pass)', False),  # an escaped ")" does not close the comment
    ('mx.test; dmarc=fail (a \\( ; dmarc=pass)', False),  # an escaped "(" does not open one
    ('mx.test; dmarc=fail (a \\\\) ; dmarc=pass', True),  # an escaped backslash, then the real close: the clause after it is real
    ('mx.test; dmarc=pass (a (b) c)', True),  # a nested comment around a real pass is ignored
    ('mx.test; dmarc=pass (a \\) b)', True),
    ('mx.test; dmarc=fail (a (b ; dmarc=pass', False),  # unbalanced: still open at the end
    ('mx.test; dmarc=pass (a (b)', False),  # fails closed even though a pass is visible
    ('mx.test; dmarc=pass) ; dmarc=pass', False),  # a stray ")"
    ('mx.test; dmarc=pass (a \\)', False),  # the only ")" is escaped, so the comment never closes
    ('mx.test; dmarc=fail header.i="a;b"; dmarc=pass', True),  # a ";" inside a quoted string is not a separator
    ('mx.test; dmarc=fail header.i="x; dmarc=pass"', False),
    ('mx.test; dmarc=fail header.i="x; dmarc=pass', False),  # an open quote fails closed
])
def test_comment_edge_cases_nesting_escapes_and_unbalanced(header, expected):
    assert verdict(header) is expected


def test_an_unbalanced_header_stops_the_search_it_does_not_fall_through_to_a_lower_header():
    assert not verdict('mx.test; dmarc=pass (open', 'mx.test; dmarc=pass')


def test_verification_state_reaches_the_parsed_message():
    def parsed(*headers, sender='From: a@example.org', trusted=TRUSTED):
        raw = '\n'.join([*headers, sender]) + '\n\nbody\n'
        return parse_message(raw.encode(), trusted_authserv_id=trusted)

    assert parsed('Authentication-Results: mx.test; spf=pass smtp.mailfrom=b@example.org').sender_verified is True
    assert parsed('Authentication-Results: mx.test; spf=pass smtp.mailfrom=b@other.invalid').sender_verified is False
    assert parsed('Authentication-Results: mx.test; spf=fail smtp.mailfrom=b@example.org').sender_verified is False
    assert parsed('X-Other: 1').sender_verified is False
    assert parsed('Authentication-Results: mx.test; dmarc=pass', trusted=None).sender_verified is None  # no check possible
    # the header of a second server above the trusted one is ignored, whatever it says
    assert parsed('Authentication-Results: evil.invalid; dmarc=pass',
                  'Authentication-Results: mx.test; dmarc=fail').sender_verified is False
    assert parsed('Authentication-Results: evil.invalid; dmarc=fail',
                  'Authentication-Results: mx.test; dmarc=pass').sender_verified is True
    # without a single valid From address there is nobody to vouch for
    assert parsed('Authentication-Results: mx.test; dmarc=pass', sender='Subject: none').sender_verified is False


@pytest.mark.parametrize('headers, expected', [
    (['From: A@Example.ORG'], 'a@example.org'),
    (['From: "Lab, Team" <a@example.org>'], 'a@example.org'),
    (['From: a@example.org', 'From: a@example.org'], 'a@example.org'),  # the same address twice is one sender
    (['From: a@example.org', 'From: b@example.org'], None),  # two From headers: nobody
    (['From: a@example.org, b@example.org'], None),
    (['From: a@example.org', 'From: A@EXAMPLE.ORG'], 'a@example.org'),
    (['From: a@localhost'], None),  # no dot in the domain
    (['From: "x@example.org" <a@example.invalid>'], 'a@example.invalid'),  # the display name is not the sender
    (['From: ' + 'x' * MAX_ADDRESS_LENGTH + '@example.org'], None),
    (['From: a b@example.org'], None),
    (['From: <>'], None),
    (['Subject: no sender'], None),
])
def test_exactly_one_valid_from_address(headers, expected):
    assert parse_message(('\n'.join(headers) + '\n\nbody\n').encode()).from_address == expected


def test_reply_to_and_sender_headers_never_name_the_sender():
    raw = b'From: a@example.org\nReply-To: b@example.org\nSender: c@example.org\nCc: d@example.org\n\nbody\n'
    assert parse_message(raw).from_address == 'a@example.org'


# --- the parser's own bounds and branches ---------------------------------------------------------------------

def test_a_message_the_parser_cannot_read_comes_back_unreadable(monkeypatch):
    def broken(*args):
        raise RecursionError('synthetic')

    monkeypatch.setattr(email_message, '_parse', broken)
    result = parse_message(b'From: a@example.org\n\n')
    assert result.unreadable and result.from_address is None and not result.message_key


def test_a_header_that_cannot_be_rendered_is_skipped():
    class Unprintable:
        def __str__(self):
            raise ValueError('synthetic')

    class Message:
        def get_all(self, name, default):
            return [Unprintable(), 'second']

    assert email_message._headers(Message(), 'Subject') == ['second']


@pytest.mark.parametrize('line', ['Precedence: bulk', 'Precedence: LIST', 'Precedence: junk', 'Auto-Submitted: auto-generated',
                                 'Return-Path: < >'])
def test_automatic_mail_is_recognized(line):
    assert parse_message((line + '\n\nbody\n').encode()).is_auto_reply


@pytest.mark.parametrize('line', ['Precedence: first-class', 'Auto-Submitted: no', 'Return-Path: <a@example.org>'])
def test_ordinary_mail_is_not_automatic(line):
    assert not parse_message((line + '\nFrom: a@example.org\n\nbody\n').encode()).is_auto_reply


def test_an_attached_message_is_one_non_pdf_attachment_and_is_not_opened():
    inner = EmailMessage()
    inner['From'] = 'inner@example.org'
    inner.set_content('inner body')
    inner.add_attachment(b'%PDF-1.4 inner', maintype='application', subtype='pdf', filename='inner.pdf')
    outer = EmailMessage()
    outer['From'] = FROM
    outer.set_content('outer body')
    outer.add_attachment(inner)
    outer.add_attachment(b'%PDF-1.4 outer', maintype='application', subtype='pdf', filename='outer.pdf')
    attachments = parse_message(outer.as_bytes()).attachments
    assert [(a.position, a.declared_type) for a in attachments] == [(1, 'message/rfc822'), (2, 'application/pdf')]
    assert attachments[0].data == b''  # not opened
    assert b'%PDF-1.4 inner' not in b''.join(a.data for a in attachments)


def test_the_part_limit_stops_the_walk_and_says_so():
    outer = EmailMessage()
    outer['From'] = FROM
    outer.set_content('body')
    for number in range(MAX_PARTS + 5):
        outer.add_attachment(b'x', maintype='application', subtype='octet-stream', filename=f'f{number}.bin')
    result = parse_message(outer.as_bytes())
    assert result.parts_limit_reached
    assert len(result.attachments) < MAX_PARTS
    assert not parse_message(b'From: a@example.org\n\nbody\n').parts_limit_reached


@pytest.mark.parametrize('header, expected', [
    # quoted text cannot inject a property; the real signer is evil.invalid, the From domain is example.org
    ('mx.test; dkim=pass header.i="a header.d=example.org "@evil.invalid header.s=s', False),
    ('mx.test; spf=pass smtp.mailfrom="a smtp.mailfrom=y@example.org "@evil.invalid', False),
    ('mx.test; dkim=pass header.i=@evil.invalid reason="header.d=example.org"', False),
    ('mx.test; dkim=pass header.d=evil.invalid header.d=example.org', False),  # the first occurrence counts
    # legitimate quoted text still works
    ('mx.test; dkim=pass reason="good signature; header.d=other.invalid" header.d=example.org', True),
    ('mx.test; dkim=pass header.i="@example.org" header.d="example.org"', True),
    ('mx.test; spf=pass smtp.mailfrom="bounce"@example.org', True),
    ('mx.test; spf=pass smtp.mailfrom="a b"@evil.invalid', False),
])
def test_quoted_text_cannot_inject_a_property(header, expected):
    assert verdict(header) is expected


def test_an_unbalanced_header_of_an_untrusted_server_is_skipped_not_fatal():
    good = 'mx.test; dmarc=pass'
    assert verdict('evil.invalid; dmarc=fail (open', good)  # untrusted and malformed: ignored
    assert verdict('evil.invalid; dmarc=fail "open', good)
    assert verdict('evil.invalid; dmarc=fail )', good)
    assert not verdict('mx.test; dmarc=pass (open', good)  # trusted and malformed: fails closed
    assert not verdict('mx.test; dmarc=pass )', good)
