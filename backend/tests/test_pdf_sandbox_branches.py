"""Small failure branches of the PDF sandbox runner (SL-134): a child that cannot start, PNG shape checks, kill helper."""
from __future__ import annotations

import struct
import sys
import zlib

import pytest

from app.services import pdf_sandbox
from app.services.pdf_sandbox import check_and_read_pdf
from tests.test_pdf_safety import pdf_bytes

linux_only = pytest.mark.skipif(sys.platform != 'linux', reason='the PDF sandbox needs Linux')


def png(width, height, *, signature=True, trailer=True, ihdr=True):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))

    header = chunk(b'IHDR' if ihdr else b'XXXX', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
    body = chunk(b'IDAT', zlib.compress(b'\x00\x00\x00\x00'))
    end = chunk(b'IEND', b'') if trailer else b'\x00' * 12
    return (b'\x89PNG\r\n\x1a\n' if signature else b'NOTAPNG!') + header + body + end


@pytest.mark.parametrize('error', [OSError('synthetic: no such file'), ValueError('synthetic: embedded null')])
@linux_only
def test_a_child_that_cannot_be_started_is_check_failed_not_accepted(monkeypatch, error):
    def refuse(*args, **kwargs):
        raise error

    monkeypatch.setattr(pdf_sandbox.subprocess, 'Popen', refuse)
    result = check_and_read_pdf(pdf_bytes(), 20 * 1024 * 1024)
    assert result.status == 'check_failed' and not result.ok


@pytest.mark.parametrize('data, ok', [
    (png(10, 10), True),
    (png(1, 1), True),
    (png(0, 10), False),
    (png(10, 0), False),
    (png(10_000, 10_000), False),  # more pixels than allowed
    (png(10, 10, signature=False), False),
    (png(10, 10, trailer=False), False),
    (png(10, 10, ihdr=False), False),
    (b'\x89PNG\r\n\x1a\n', False),
    (b'', False),
])
def test_png_shape_check(data, ok):
    assert pdf_sandbox._looks_like_png(data, 1_000_000) is ok


def test_kill_does_nothing_for_a_child_that_was_already_reaped_and_survives_errors(monkeypatch):
    class Done:
        returncode = 0
        pid = 1

        def kill(self):
            raise AssertionError('a reaped pid may belong to someone else now')

    pdf_sandbox._kill(Done())

    class Running:
        returncode = None
        pid = 2**22 + 7  # no such process

        def kill(self):
            raise ProcessLookupError

    pdf_sandbox._kill(Running())  # both kill paths fail quietly
