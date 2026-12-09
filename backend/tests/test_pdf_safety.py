import time
from io import BytesIO

import pytest
from pypdf import PdfWriter

from app.services import pdf_safety
from app.services.pdf_safety import check_pdf
from tests import pdf_handmade as raw


def pdf_bytes(*, javascript=False, encrypted=False, pages=1):
    """A synthetic PDF. The JavaScript file is written by hand: `PdfWriter.add_js` is gone in pypdf 7.0."""
    if javascript:
        return raw.javascript_pdf()
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    if encrypted:
        writer.encrypt('synthetic')
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def verdict(data, max_bytes=None):
    if max_bytes is None:
        max_bytes = len(data) + 1 if hasattr(data, '__len__') else 1024
    result = check_pdf(data, max_bytes=max_bytes)
    return result.status, result.detail


UNSAFE = 'unsafe_pdf'
OPEN = b'/OpenAction '


def _many_pages(count):
    kids = b' '.join(b'%d 0 R' % n for n in range(3, 3 + count))
    objects = {1: b'<< /Type /Catalog /Pages 2 0 R >>', 2: b'<< /Type /Pages /Kids [' + kids + b'] /Count %d >>' % count}
    objects.update({n: b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 9 9] >>' for n in range(3, 3 + count)})
    return raw.build(objects)


def _many_objects():
    return raw.plain_pdf(more={n: b'<< /K 1 >>' for n in range(4, 50_100)})


def _deep(levels):
    return raw.plain_pdf(more={4: b'[' * levels + b']' * levels}, catalog_extra=b'/Deep 4 0 R')


# --- every refusal: status AND detail code (AC-1) --------------------------------------------------------------

def test_a_valid_file_is_accepted_with_its_page_count():
    assert check_pdf(pdf_bytes()).ok
    assert check_pdf(pdf_bytes()).page_count == 1
    assert check_pdf(pdf_bytes(pages=3)).page_count == 3
    assert check_pdf(raw.plain_pdf()).page_count == 1
    assert check_pdf(raw.with_object_stream({4: b'<< /K 1 >>'})).page_count == 1
    assert check_pdf(bytearray(pdf_bytes())).ok


def test_size_and_magic_limits_have_their_own_status_and_detail():
    data = pdf_bytes()
    assert verdict(data, max_bytes=1) == ('too_large', 'over_limit')
    assert verdict(data, max_bytes=len(data)) == ('ok', None)  # the limit itself is allowed
    assert verdict(data, max_bytes=len(data) - 1) == ('too_large', 'over_limit')
    assert verdict(b'not PDF') == ('not_pdf', 'bad_magic')
    assert verdict(b'\n' + data) == ('not_pdf', 'bad_magic')  # junk before the header hides a polyglot
    assert verdict(None) == ('not_pdf', 'bad_magic')
    assert verdict('%PDF-1.4 as text') == ('not_pdf', 'bad_magic')
    assert verdict(b'') == ('not_pdf', 'bad_magic')


UNSAFE_FILES = {
    'javascript_names_tree': (raw.javascript_pdf(), 'forbidden_name'),
    'javascript_open_action': (raw.plain_pdf(OPEN + b'4 0 R', more={4: b'<< /S /JavaScript /JS (x) >>'}), 'forbidden_name'),
    'javascript_page_action': (raw.plain_pdf(page_extra=b'/AA << /O 4 0 R >>', more={4: b'<< /S /JS /JS (x) >>'}), 'forbidden_name'),
    'launch': (raw.plain_pdf(OPEN + b'<< /S /Launch /F (x.exe) >>'), 'forbidden_name'),
    'rich_media': (raw.plain_pdf(page_extra=b'/RichMedia << /Type /Example >>'), 'forbidden_name'),
    'xfa': (raw.plain_pdf(b'/AcroForm << /XFA [(x)] >>'), 'forbidden_name'),
    'embedded_files_tree': (raw.plain_pdf(b'/Names << /EmbeddedFiles << /Names [] >> >>'), 'forbidden_name'),
    'file_attachment_annotation': (raw.plain_pdf(page_extra=b'/Annots [<< /Subtype /FileAttachment >>]'), 'forbidden_name'),
    'goto_embedded': (raw.plain_pdf(OPEN + b'<< /S /GoToE /D [0 /Fit] >>'), 'forbidden_name'),
    'escaped_name': (raw.plain_pdf(b'/Names << /Java#53cript 4 0 R >>', more={4: b'<< >>'}), 'forbidden_name'),
    'encrypted': (pdf_bytes(encrypted=True), 'encrypted'),
    'no_pages': (pdf_bytes(pages=0), 'no_pages'),
    'truncated': (pdf_bytes()[:-50], 'truncated'),
    'missing_eof_marker': (pdf_bytes().rstrip()[:-5], 'truncated'),
    'too_many_pages': (_many_pages(201), 'too_many_pages'),
    'too_many_objects': (_many_objects(), 'too_many_objects'),
    'junk_after_header': (b'%PDF-1.4\n' + bytes(range(256)) * 12 + b'\n%%EOF\n', 'unreadable'),
}


@pytest.mark.parametrize('name', sorted(UNSAFE_FILES))
def test_every_refusal_has_status_and_detail(name):
    data, detail = UNSAFE_FILES[name]
    assert verdict(data) == (UNSAFE, detail)


def test_the_page_limit_is_exactly_200():
    assert check_pdf(_many_pages(200)).page_count == 200
    assert verdict(_many_pages(201)) == (UNSAFE, 'too_many_pages')


def test_the_object_limit_is_applied_before_walking():
    assert verdict(raw.plain_pdf(more={n: b'<< /K 1 >>' for n in range(4, 40)})) == ('ok', None)
    assert verdict(_many_objects()) == (UNSAFE, 'too_many_objects')


# --- T5: JavaScript is refused whichever way it is written (no pypdf add_js) ------------------------------------

def test_the_handwritten_files_are_valid_apart_from_what_each_case_adds():
    """Control: the same builder without the active part is accepted, so the refusals above are about it."""
    assert verdict(raw.plain_pdf()) == ('ok', None)
    assert verdict(raw.plain_pdf(b'/Names << /Dests << /Names [] >> >>')) == ('ok', None)
    assert verdict(raw.plain_pdf(OPEN + b'[3 0 R /Fit]')) == ('ok', None)


def test_javascript_helper_makes_a_parseable_file_that_is_refused_for_javascript_only():
    data = pdf_bytes(javascript=True)
    assert data.startswith(b'%PDF-') and b'/JavaScript' in data
    assert verdict(data) == (UNSAFE, 'forbidden_name')
    harmless = data.replace(b'/JavaScript', b'/Javascrip_').replace(b'/JS', b'/JX')
    assert verdict(harmless) == ('ok', None)  # the two names are what is refused


# --- T3: /OpenAction may only jump to a page --------------------------------------------------------------------

SAFE_OPEN_ACTIONS = {
    'destination_array': OPEN + b'[3 0 R /Fit]',
    'goto_action': OPEN + b'<< /S /GoTo /D [3 0 R /Fit] >>',
    'goto_without_destination': OPEN + b'<< /S /GoTo >>',
}
UNSAFE_OPEN_ACTIONS = {
    'uri': b'<< /S /URI /URI (https://example.invalid/) >>',
    'submit_form': b'<< /S /SubmitForm /F (https://example.invalid/post) /Flags 4 >>',
    'import_data': b'<< /S /ImportData /F (data.fdf) >>',
    'named': b'<< /S /Named /N /Print >>',
    'goto_remote': b'<< /S /GoToR /F (other.pdf) /D [0 /Fit] >>',
    'rendition': b'<< /S /Rendition /OP 0 >>',
    'set_ocg_state': b'<< /S /SetOCGState /State [/OFF] >>',
    'no_action_type': b'<< /D [3 0 R /Fit] >>',
    'a_number': b'7',
    'a_string': b'(jump)',
    'null': b'null',
}


@pytest.mark.parametrize('name', sorted(SAFE_OPEN_ACTIONS))
def test_open_actions_that_only_jump_are_accepted(name):
    assert verdict(raw.plain_pdf(SAFE_OPEN_ACTIONS[name])) == ('ok', None)


@pytest.mark.parametrize('name', sorted(UNSAFE_OPEN_ACTIONS))
def test_every_other_open_action_is_refused_direct_or_indirect(name):
    action = UNSAFE_OPEN_ACTIONS[name]
    assert verdict(raw.plain_pdf(OPEN + action)) == (UNSAFE, 'open_action')
    assert verdict(raw.plain_pdf(OPEN + b'4 0 R', more={4: action})) == (UNSAFE, 'open_action')


def test_an_indirect_open_action_that_only_jumps_is_accepted():
    assert verdict(raw.plain_pdf(OPEN + b'4 0 R', more={4: b'<< /S /GoTo /D [3 0 R /Fit] >>'})) == ('ok', None)
    assert verdict(raw.plain_pdf(OPEN + b'4 0 R', more={4: b'[3 0 R /Fit]'})) == ('ok', None)


# --- the walk is a second line: it sees what the raw scan cannot ---------------------------------------------------

def test_names_inside_an_object_stream_are_found_by_the_walk_not_the_raw_scan():
    def inside(body, **where):
        return raw.with_object_stream({4: body}, **where)

    java_script = b'<< /S /JavaScript /JS (x) >>'
    assert verdict(inside(java_script, page_extra=b'/AA 4 0 R')) == (UNSAFE, 'forbidden_name')  # name as a value
    assert verdict(inside(b'<< /JS (x) >>', page_extra=b'/AA 4 0 R')) == (UNSAFE, 'forbidden_name')  # name as a key
    assert verdict(inside(b'<< /Type /EmbeddedFile >>')) == (UNSAFE, 'forbidden_name')
    assert verdict(inside(b'<< /Launch 1 >>', catalog_extra=b'/Extra 4 0 R')) == (UNSAFE, 'forbidden_name')
    assert verdict(inside(java_script, catalog_extra=OPEN + b'4 0 R')) == (UNSAFE, 'open_action')
    pdf_safety._raw_scan(inside(java_script, page_extra=b'/AA 4 0 R'))  # the raw scan alone passes these files


def _nul_hidden_javascript():
    action = b'<< /S /JavaScript\x00/JS\x00(app.alert\\(1\\)) >>'
    return raw.plain_pdf(page_extra=b'/AA << /O 4 0 R >>', more={4: action})


def test_a_nul_after_a_name_is_seen_by_the_raw_scan():
    """PDF white space includes NUL; the raw scan ends a name at NUL as well as at the other white space."""
    with pytest.raises(pdf_safety._Unsafe):
        pdf_safety._raw_scan(_nul_hidden_javascript())


def test_javascript_hidden_behind_nul_bytes_is_refused():
    assert verdict(_nul_hidden_javascript()) == (UNSAFE, 'forbidden_name')


def test_embedded_file_stream_hidden_behind_a_nul_byte_is_refused():
    embedded = b'<< /Type /EmbeddedFile\x00/Length 0 >>\nstream\n\nendstream'
    assert verdict(raw.plain_pdf(page_extra=b'/AA 4 0 R', more={4: embedded})) == (UNSAFE, 'forbidden_name')


@pytest.mark.parametrize('white', [b'\x00', b'\t', b'\n', b'\x0c', b'\r', b' ', b'\x00\x00', b'\x00 \x00'])
def test_every_white_space_byte_ends_a_forbidden_name_in_the_raw_scan(white):
    for name in (b'/JavaScript', b'/JS', b'/EmbeddedFile', b'/Launch', b'/EF'):
        with pytest.raises(pdf_safety._Unsafe):
            pdf_safety._raw_scan(b'1 0 obj << /S ' + name + white + b'/X (y) >> endobj')
        assert verdict(raw.plain_pdf(page_extra=b'/AA 4 0 R', more={4: b'<< /K ' + name + white + b'>>'})) == (
            UNSAFE, 'forbidden_name')


@pytest.mark.parametrize('escape', [b'#00', b'#20', b'#09'])
def test_an_escaped_white_space_byte_after_a_forbidden_name_is_refused(escape):
    data = raw.plain_pdf(page_extra=b'/AA 4 0 R', more={4: b'<< /S /JavaScript' + escape + b' /K 1 >>'})
    assert verdict(data) == (UNSAFE, 'forbidden_name')


def test_a_hex_escaped_forbidden_name_is_refused_by_the_raw_scan_and_the_walk():
    data = raw.plain_pdf(page_extra=b'/AA 4 0 R', more={4: b'<< /S /Java#53cript /#4aS (x) >>'})
    assert verdict(data) == (UNSAFE, 'forbidden_name')
    inside = raw.with_object_stream({4: b'<< /S /Java#53cript >>'}, page_extra=b'/AA 4 0 R')
    assert verdict(inside) == (UNSAFE, 'forbidden_name')


@pytest.mark.parametrize('body', [
    b'<< /S /JavaScript\x00/JS\x00(x) >>',  # name value and key, NUL terminated
    b'<< /JS\x00(x) >>',
    b'<< /Type /EmbeddedFile\x00 /Length 0 >>',
    b'<< /Launch\x00 1 >>',
])
def test_nul_terminated_names_inside_an_object_stream_are_refused_by_the_walk(body):
    data = raw.with_object_stream({4: body}, page_extra=b'/AA 4 0 R')
    pdf_safety._raw_scan(data)  # the raw scan cannot see inside the object stream; the walk must
    assert verdict(data) == (UNSAFE, 'forbidden_name')


@pytest.mark.parametrize('body', [
    b'<< /K 1 /EF\x005 0 R >>',  # pypdf glues the NUL and the next token: /EF<NUL>5
    b'<< /K /EmbeddedFiles\x00true >>',
    b'<< /S /JavaScript\x001 >>',
    b'<< /S /JavaScript\x0012 >>',
    b'<< /JS\x007 0 R >>',
    b'<< /K [/JavaScript\x001] >>',
    b'[/JavaScript\x001]',
    b'<< /K /EmbeddedFile\x00x >>',
    b'<< /Launch\x00true 1 >>',
])
def test_a_nul_glued_to_the_next_token_is_cut_at_the_first_nul_in_the_walk(body):
    data = raw.with_object_stream({4: body}, page_extra=b'/AA 4 0 R')
    status, detail = verdict(data)
    # a NUL glued to a number leaves a dictionary pypdf calls damaged (`/EF<NUL>5 0 R` reads as key, 0, then "R")
    assert status == UNSAFE and detail in ('forbidden_name', 'damaged_object')
    assert verdict(raw.plain_pdf(page_extra=b'/AA 4 0 R', more={4: body})) == (UNSAFE, 'forbidden_name')


@pytest.mark.parametrize('body', [
    b'<< /EmbeddedFiles\x00true >>',  # a key with no value: pypdf logs, keeps the entries read so far
    b'<< /K 1 /EF\x00true >>',
    b'<< 1 2 /K 1 >>',  # a key that is not a name
    b'<< /Type /Plain /Type /EmbeddedFile >>',  # equal keys: pypdf keeps the first, a viewer may take the last
])
def test_a_dictionary_pypdf_cannot_parse_is_refused_as_a_damaged_object(body):
    inside = raw.with_object_stream({4: body}, page_extra=b'/AA 4 0 R')
    assert verdict(inside) == (UNSAFE, 'damaged_object')
    assert verdict(raw.plain_pdf(page_extra=b'/AA 4 0 R', more={4: body}))[0] == UNSAFE


def test_a_well_formed_object_stream_with_several_objects_is_still_accepted():
    inner = {4: b'<< /K 1 /L [1 2 (three)] >>', 5: b'<< /Nested << /A /B /C 4 0 R >> >>', 6: b'[ /Fit 3 0 R ]',
             7: b'<< /Plain /Name#20With#20Space /Num -1.5 >>'}
    data = raw.with_object_stream(inner, catalog_extra=b'/Extra 5 0 R /More 7 0 R', page_extra=b'/Annots 6 0 R')
    assert verdict(data) == ('ok', None)


def test_a_damaged_object_is_refused_even_when_nothing_else_is_wrong():
    """pypdf warns about a damaged dictionary and goes on; the check treats that as a refusal, with a fixed detail."""
    data = raw.plain_pdf(more={4: b'<< /K 1 /Broken >>'}, catalog_extra=b'/Extra 4 0 R')
    assert verdict(data) == (UNSAFE, 'damaged_object')


@pytest.mark.parametrize('disable', ['logger.disabled', 'logging.disable', 'level'])
def test_logging_configuration_cannot_change_the_verdict_on_a_damaged_dictionary(monkeypatch, disable):
    import logging
    logger = logging.getLogger('pypdf.generic._data_structures')
    if disable == 'logger.disabled':
        monkeypatch.setattr(logger, 'disabled', True)
    elif disable == 'level':
        monkeypatch.setattr(logger, 'level', logging.CRITICAL)
    else:
        logging.disable(logging.CRITICAL)
    try:
        for body in (b'<< /K 1 /Broken >>', b'<< /Type /Plain /Type /Other >>', b'<< 1 2 /K 1 >>'):
            data = raw.plain_pdf(more={4: body}, catalog_extra=b'/Extra 4 0 R')
            assert verdict(data) == (UNSAFE, 'damaged_object')
            inside = raw.with_object_stream({4: body}, catalog_extra=b'/Extra 4 0 R')
            assert verdict(inside) == (UNSAFE, 'damaged_object')
        assert check_pdf(raw.plain_pdf()).ok
    finally:
        logging.disable(logging.NOTSET)


def test_check_pdf_gives_the_right_verdicts_when_run_in_two_threads_at_once():
    from concurrent.futures import ThreadPoolExecutor
    good = raw.plain_pdf()
    good_objstm = raw.with_object_stream({4: b'<< /K 1 >>'})
    bad = raw.with_object_stream({4: b'<< /K 1 /Broken >>'}, catalog_extra=b'/Extra 4 0 R')
    script = raw.plain_pdf(page_extra=b'/AA 4 0 R', more={4: b'<< /S /JavaScript /JS (x) >>'})
    cases = [(good, 'ok'), (bad, 'unsafe_pdf'), (good_objstm, 'ok'), (script, 'unsafe_pdf')] * 40
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda case: (check_pdf(case[0], max_bytes=10 ** 6).status, case[1]), cases))
    assert all(got == want for got, want in results)


def test_a_stream_without_length_or_without_endstream_stays_refused_under_strict_reading():
    """Both were already refused before the strict re-read (the object loop raises); pinned so that stays true."""
    no_length = raw.plain_pdf(more={4: b'<< >>\nstream\nabc\nendstream'}, catalog_extra=b'/Extra 4 0 R')
    no_end = raw.plain_pdf(more={4: b'<< /Length 3 >>\nstream\nabc\n'}, catalog_extra=b'/Extra 4 0 R')
    assert verdict(no_length) == (UNSAFE, 'damaged_object')
    assert verdict(no_end) == (UNSAFE, 'damaged_object')


def test_a_type_that_is_a_reference_to_the_embedded_file_name_is_refused():
    data = raw.plain_pdf(page_extra=b'/AA 4 0 R', more={4: b'<< /Type 5 0 R /Length 0 >>\nstream\n\nendstream', 5: b'/Embedded#46ile'})
    assert verdict(data) == (UNSAFE, 'forbidden_name')
    inside = raw.with_object_stream({4: b'/EmbeddedFile'}, page_extra=b'/AA << /X 4 0 R >>')
    assert verdict(inside) == (UNSAFE, 'forbidden_name')


def test_an_open_action_with_a_nul_after_the_subtype_key_is_read_as_the_key():
    goto = verdict(raw.with_object_stream({4: b'<< /S\x00 /GoTo /D [3 0 R /Fit] >>'}, catalog_extra=OPEN + b'4 0 R'))
    assert goto == ('ok', None)
    uri = verdict(raw.with_object_stream({4: b'<< /S\x00 /URI /URI (x) >>'}, catalog_extra=OPEN + b'4 0 R'))
    assert uri == (UNSAFE, 'open_action')
    both = verdict(raw.with_object_stream({4: b'<< /S /GoTo /S\x00 /URI >>'}, catalog_extra=OPEN + b'4 0 R'))
    assert both == (UNSAFE, 'open_action')


def test_a_nul_in_an_open_action_subtype_is_read_as_the_name_before_it():
    data = raw.with_object_stream({4: b'<< /S /GoTo\x00x /D [3 0 R /Fit] >>'}, catalog_extra=OPEN + b'4 0 R')
    assert verdict(data) == ('ok', None)  # /GoTo is the name a viewer reads, so it is a plain jump


def test_embedded_file_stream_is_refused_by_the_walk_when_the_raw_scan_cannot_see_it():
    """A stream dictionary whose /Type is /EmbeddedFile, inside an object stream: only the walk can refuse it."""
    stream_dict = b'<< /Type /EmbeddedFile /Length 0 >>'
    assert verdict(raw.with_object_stream({4: stream_dict}, page_extra=b'/AA 4 0 R')) == (UNSAFE, 'forbidden_name')
    data = raw.plain_pdf(page_extra=b'/AA 4 0 R', more={4: b'<< /Type /EmbeddedFile /Length 0 >>\nstream\n\nendstream'})
    assert verdict(data) == (UNSAFE, 'forbidden_name')


def test_forbidden_names_are_found_outside_streams_only():
    pdf_safety._raw_scan(b'1 0 obj\nstream\n/JavaScript\nendstream\nendobj\n')  # inside a stream: not refused
    for data in (
        b'1 0 obj << /JavaScript 2 0 R >> endobj',
        b'1 0 obj << /Java#53cript 2 0 R >> endobj',
        b'stream\nunterminated\n1 0 obj << /Launch >> endobj',
        b'stream\nbody\nendstream\n1 0 obj << /EmbeddedFile >> endobj',
    ):
        with pytest.raises(pdf_safety._Unsafe):
            pdf_safety._raw_scan(data)


def test_a_longer_name_is_not_a_forbidden_name():
    pdf_safety._raw_scan(b'<< /JavaScriptFree 1 /JSON 2 /EFFECT 3 >>')


# --- bounds of the walk: depth, time, damaged objects ----------------------------------------------------------

def test_deep_nesting_is_refused_at_the_depth_limit():
    limit = pdf_safety.MAX_WALK_DEPTH
    assert verdict(_deep(10)) == ('ok', None)
    assert verdict(_deep(limit + 10)) == (UNSAFE, 'too_deep')


class _FakeClock:
    """A monotonic clock that jumps past any deadline after `quiet_calls` readings. No sleeping."""

    def __init__(self, quiet_calls):
        self.calls = 0
        self.quiet_calls = quiet_calls

    def __call__(self):
        self.calls += 1
        return 0.0 if self.calls <= self.quiet_calls else 1e9


def test_time_budget_stops_the_object_loop(monkeypatch):
    monkeypatch.setattr(pdf_safety.time, 'monotonic', _FakeClock(quiet_calls=1))  # deadline taken, then expired
    assert verdict(pdf_bytes()) == (UNSAFE, 'too_slow')


def test_time_budget_stops_the_walk_itself(monkeypatch):
    data = raw.plain_pdf()
    objects = 3  # catalog, page tree, page
    monkeypatch.setattr(pdf_safety.time, 'monotonic', _FakeClock(quiet_calls=1 + objects))
    assert verdict(data) == (UNSAFE, 'too_slow')


def test_the_time_budget_is_a_constant_in_seconds():
    assert 0 < pdf_safety.TIME_BUDGET_SECONDS <= 30


def test_an_object_that_cannot_be_read_marks_the_file_damaged(monkeypatch):
    original = pdf_safety.IndirectObject.get_object

    def failing(self):
        if self.idnum == 4:
            raise ValueError('synthetic damage')
        return original(self)

    monkeypatch.setattr(pdf_safety.IndirectObject, 'get_object', failing)
    assert verdict(raw.plain_pdf(more={4: b'<< /K 1 >>'})) == (UNSAFE, 'damaged_object')


def test_a_reference_that_cannot_be_followed_in_the_walk_is_damaged():
    class Reader:
        def get_object(self, reference):
            raise ValueError('synthetic damage')

    with pytest.raises(pdf_safety._Unsafe) as caught:
        pdf_safety._walk(pdf_safety.IndirectObject(9, 0, Reader()), 0, set(), time.monotonic() + 60)
    assert caught.value.args == ('damaged_object',)


def test_a_reference_loop_is_visited_once_and_does_not_hang():
    looping = raw.plain_pdf(b'/Loop 4 0 R', more={4: b'<< /Back 5 0 R >>', 5: b'<< /Again 4 0 R >>'})
    assert verdict(looping) == ('ok', None)


def test_the_first_page_must_be_a_dictionary(monkeypatch):
    class Pages:
        def __len__(self):
            return 1

        def __getitem__(self, index):
            return 'not a dictionary'

    monkeypatch.setattr(pdf_safety.PdfReader, 'pages', property(lambda self: Pages()))
    assert verdict(pdf_bytes()) == (UNSAFE, 'unreadable_page')


def test_check_pdf_never_raises(monkeypatch):
    def broken(*args, **kwargs):
        raise MemoryError('synthetic')

    monkeypatch.setattr(pdf_safety, 'PdfReader', broken)
    assert verdict(pdf_bytes()) == (UNSAFE, 'unreadable')


# --- time: large and slow files -----------------------------------------------------------------------------------

def _timed(data):
    start = time.monotonic()
    result = check_pdf(data, max_bytes=len(data) + 1)
    return result, time.monotonic() - start


def test_unterminated_streams_do_not_make_the_scan_slow():
    for eol in (b'\n', b'\r\n'):
        data = b'%PDF-1.4\n' + (b'stream' + eol) * 2_000_000 + b'%%EOF\n'
        result, seconds = _timed(data)
        assert (result.status, result.detail) == (UNSAFE, 'unreadable')
        assert seconds < 5


def test_a_large_file_of_padding_is_checked_quickly():
    big = b'<< /Length 8388608 >>\nstream\n' + b'\x00' * (8 * 1024 * 1024) + b'\nendstream'
    result, seconds = _timed(raw.plain_pdf(more={4: big}))
    assert result.ok and seconds < 5


def test_receipt_hint_is_linear_on_many_blank_lines():
    from app import models
    from app.services.email_intake import _receipt_type_hint
    start = time.monotonic()
    assert _receipt_type_hint('\n' * 200_000 + 'Preventive Maintenance\n') == models.ReportType.preventive_maintenance
    assert time.monotonic() - start < 5
    assert _receipt_type_hint('  Preventive Maintenance  \nrest') == models.ReportType.preventive_maintenance


def test_the_walk_refuses_an_embedded_file_stream_object_directly():
    from pypdf.generic import DecodedStreamObject, NameObject
    stream = DecodedStreamObject()
    stream[NameObject('/Type')] = NameObject('/EmbeddedFile')
    with pytest.raises(pdf_safety._Unsafe) as caught:
        pdf_safety._walk(stream, 0, set(), time.monotonic() + 60)
    assert caught.value.args == ('forbidden_name',)
    stream[NameObject('/Type')] = NameObject('/XObject')
    pdf_safety._walk(stream, 0, set(), time.monotonic() + 60)
