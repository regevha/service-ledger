from io import BytesIO

from pypdf import PdfWriter

from app.services.pdf_safety import check_pdf


def pdf_bytes(*, javascript=False, encrypted=False, pages=1):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    if javascript:
        writer.add_js('app.alert("test")')
    if encrypted:
        writer.encrypt('synthetic')
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_valid_pdf_and_limits():
    data = pdf_bytes()
    assert check_pdf(data).ok
    assert check_pdf(data).page_count == 1
    assert check_pdf(data, max_bytes=1).status == 'too_large'
    assert check_pdf(b'not PDF').status == 'not_pdf'


def test_refuses_active_encrypted_empty_and_truncated_pdf():
    for data in (pdf_bytes(javascript=True), pdf_bytes(encrypted=True), pdf_bytes(pages=0), pdf_bytes()[:-50]):
        assert check_pdf(data).status == 'unsafe_pdf'


def _timed(data):
    import time
    start = time.monotonic()
    result = check_pdf(data, max_bytes=len(data) + 1)
    return result, time.monotonic() - start


def test_unterminated_streams_do_not_make_the_scan_slow():
    for eol in (b'\n', b'\r\n'):
        data = b'%PDF-1.4\n' + (b'stream' + eol) * 2_000_000 + b'%%EOF\n'
        result, seconds = _timed(data)
        assert result.status == 'unsafe_pdf'
        assert seconds < 5


def test_forbidden_names_are_found_outside_streams_only():
    import pytest

    from app.services.pdf_safety import _raw_scan, _Unsafe
    _raw_scan(b'1 0 obj\nstream\n/JavaScript\nendstream\nendobj\n')  # inside a stream: not refused
    for data in (
        b'1 0 obj << /JavaScript 2 0 R >> endobj',
        b'1 0 obj << /Java#53cript 2 0 R >> endobj',
        b'stream\nunterminated\n1 0 obj << /Launch >> endobj',
        b'stream\nbody\nendstream\n1 0 obj << /EmbeddedFile >> endobj',
    ):
        with pytest.raises(_Unsafe):
            _raw_scan(data)


def test_receipt_hint_is_linear_on_many_blank_lines():
    import time

    from app import models
    from app.services.email_intake import _receipt_type_hint
    start = time.monotonic()
    assert _receipt_type_hint('\n' * 200_000 + 'Preventive Maintenance\n') == models.ReportType.preventive_maintenance
    assert time.monotonic() - start < 5
    assert _receipt_type_hint('  Preventive Maintenance  \nrest') == models.ReportType.preventive_maintenance
