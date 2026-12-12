"""Hand-written PDF bytes for the safety tests (synthetic content only).

Nothing here calls pypdf. The JavaScript and open-action cases used to be built with
`PdfWriter.add_js`, which pypdf 7.0 removed (PR #358 bumps to 7.0.1); writing the bytes by hand keeps those
cases testing JavaScript whatever pypdf version CI installs. `plain_pdf` gives a valid one-page file whose
cross-reference table is correct, so a refusal in a test is about the one thing the test added.
"""
from __future__ import annotations

HEADER = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"


def _stream(body: bytes, extra: bytes = b"") -> bytes:
    return b"<< /Length %d %s>>\nstream\n" % (len(body), extra) + body + b"\nendstream"


def base_objects(catalog_extra: bytes = b"", page_extra: bytes = b"") -> dict[int, bytes]:
    """Catalog (1), page tree (2) and one blank page (3)."""
    return {
        1: b"<< /Type /Catalog /Pages 2 0 R " + catalog_extra + b" >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] " + page_extra + b" >>",
    }


def build(objects: dict[int, bytes], trailer_extra: bytes = b"") -> bytes:
    """A classic file with a correct xref table. Object numbers 1..max; gaps become free entries."""
    out = bytearray(HEADER)
    offsets: dict[int, int] = {}
    for number in sorted(objects):
        offsets[number] = len(out)
        out += b"%d 0 obj\n" % number + objects[number] + b"\nendobj\n"
    size = max(objects) + 1
    xref_at = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % size
    for number in range(1, size):
        if number in offsets:
            out += b"%010d 00000 n \n" % offsets[number]
        else:
            out += b"0000000000 00000 f \n"
    out += b"trailer\n<< /Size %d /Root 1 0 R %s>>\nstartxref\n%d\n%%%%EOF\n" % (size, trailer_extra, xref_at)
    return bytes(out)


def plain_pdf(catalog_extra: bytes = b"", page_extra: bytes = b"", more: dict[int, bytes] | None = None) -> bytes:
    """One blank page. `more` adds objects numbered 4 and up."""
    objects = base_objects(catalog_extra, page_extra)
    objects.update(more or {})
    return build(objects)


def with_object_stream(inner: dict[int, bytes], catalog_extra: bytes = b"", page_extra: bytes = b"") -> bytes:
    """Like `plain_pdf`, but the objects in `inner` (numbers 4 and up) sit in a compressed-style object stream
    and the file ends with a cross-reference stream. The raw byte scan of `check_pdf` cannot read them (they
    are inside a stream); only the object walk can, which is what these files are for."""
    top = base_objects(catalog_extra, page_extra)
    numbers = sorted(inner)
    assert numbers[0] >= 4
    stream_number = max(numbers) + 1
    xref_number = stream_number + 1
    pairs, bodies, position = [], b"", 0
    for number in numbers:
        pairs.append(b"%d %d" % (number, position))
        bodies += inner[number] + b"\n"
        position = len(bodies)
    header = b" ".join(pairs) + b"\n"
    objstm = _stream(header + bodies, b"/Type /ObjStm /N %d /First %d " % (len(numbers), len(header)))

    out = bytearray(HEADER)
    offsets: dict[int, int] = {}
    for number, body in list(top.items()) + [(stream_number, objstm)]:
        offsets[number] = len(out)
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    offsets[xref_number] = len(out)
    rows = bytearray(b"\x00" + (0).to_bytes(4, "big") + (0xFFFF).to_bytes(2, "big"))
    for number in range(1, xref_number + 1):
        if number in inner:
            rows += b"\x02" + stream_number.to_bytes(4, "big") + numbers.index(number).to_bytes(2, "big")
        else:
            rows += b"\x01" + offsets[number].to_bytes(4, "big") + (0).to_bytes(2, "big")
    xref = _stream(bytes(rows), b"/Type /XRef /Size %d /W [1 4 2] /Root 1 0 R " % (xref_number + 1))
    out += b"%d 0 obj\n" % xref_number + xref + b"\nendobj\n"
    out += b"startxref\n%d\n%%%%EOF\n" % offsets[xref_number]
    return bytes(out)


def javascript_pdf() -> bytes:
    """A page document whose catalog carries a /Names /JavaScript tree with one script."""
    script = b"<< /S /JavaScript /JS (app.alert\\(1\\)) >>"
    return plain_pdf(
        catalog_extra=b"/Names << /JavaScript << /Names [(init) 4 0 R] >> >>",
        more={4: script},
    )
