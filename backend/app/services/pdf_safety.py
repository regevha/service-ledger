"""Structural check of a PDF that arrived from outside (email intake).

A PDF from an email is hostile until proven otherwise. `check_pdf` decides, from
the bytes alone, whether the file may be kept and later opened by the reading
step. It never raises, whatever the input, and it never logs or returns text
taken from the file.

It refuses (AC-06, AC-07, AC-08):

* a file that does not start with the PDF magic bytes (`not_pdf`);
* a file over the shared PDF size limit (`too_large`);
* an encrypted, damaged or unreadable file, or one with no pages, or with more
  objects or pages than a service report ever has (`unsafe_pdf`);
* a file that carries JavaScript, a launch action, an embedded file, rich
  media or an XFA form (`unsafe_pdf`), or an /OpenAction that is not a plain
  jump to a page.

The check is a belt and braces pair. The object walk resolves every object
the file declares, including those packed in compressed object streams, and
looks at dictionary keys and name values. The raw scan reads the bytes outside
streams, with `#xx` name escapes decoded, and catches what the walk cannot
see. Neither runs the file's content, and `pypdfium2` (native code) is not
used here.

`PdfVerdict.detail` is a fixed internal code for tests and DEBUG logs. It is
not for the sender: the reply only says "could not be accepted" (AC-08).
"""
from __future__ import annotations

import io
import logging
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Literal

from pypdf import PdfReader
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    IndirectObject,
    NameObject,
    StreamObject,
)

from app.config import get_settings

logger = logging.getLogger("app.services.pdf_safety")

PdfStatus = Literal["ok", "not_pdf", "too_large", "unsafe_pdf"]

# The file must start with these bytes. A header after leading junk is a
# common way to hide a polyglot file, so it is refused.
PDF_MAGIC = b"%PDF-"

# A service report has a handful of pages and a few hundred objects. Anything
# far beyond that is refused rather than parsed (a time and memory bound).
MAX_PAGES = 200
MAX_OBJECTS = 50_000
MAX_WALK_DEPTH = 40
# Wall-clock budget for the whole structural check, in seconds.
TIME_BUDGET_SECONDS = 10.0
# A complete file ends with %%EOF. Some writers add a little trailing data.
EOF_WINDOW = 2048

# Names that make a PDF unsafe wherever they appear as a key or a name value.
FORBIDDEN_NAMES = frozenset(
    {
        "/JavaScript",
        "/JS",
        "/Launch",
        "/EmbeddedFile",
        "/EmbeddedFiles",
        "/EF",
        "/FileAttachment",
        "/RichMedia",
        "/XFA",
        "/GoToE",
    }
)
# Actions that may be an /OpenAction. Everything else (URI, SubmitForm,
# Named, ImportData, ...) is refused. A bare destination array is fine.
SAFE_OPEN_ACTIONS = frozenset({"/GoTo"})

# A name ends at PDF white space (NUL, TAB, LF, FF, CR, SP) or a delimiter. `\s` covers every white-space
# byte but NUL, which a viewer treats as white space and which pypdf keeps inside the name token.
_NAME_END = rb"(?=[\s\x00()<>\[\]{}/%]|$)"
_RAW_FORBIDDEN = re.compile(
    rb"/(?:JavaScript|JS|Launch|EmbeddedFiles?|EF|FileAttachment|RichMedia|XFA|GoToE)"
    + _NAME_END
)
_STREAM_START = re.compile(rb"stream\r?\n")
_HEX_ESCAPE = re.compile(rb"#([0-9A-Fa-f]{2})")


@dataclass(frozen=True)
class PdfVerdict:
    """Result of `check_pdf`. `page_count` is set only when `status == "ok"`."""

    status: PdfStatus
    page_count: int | None = None
    detail: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def _name(value: Any) -> str:
    """A name as a viewer reads it. NUL is PDF white space, so it ends a name, but pypdf keeps it inside the token
    and glues the next characters on (`/EF<NUL>5`). The name is cut at the first NUL."""
    return str(value).split("\x00", 1)[0]


class _DictionaryDamage(logging.Handler):
    """Notes that pypdf gave up on part of a dictionary in this thread.

    In non-strict mode pypdf logs a warning from `pypdf.generic._data_structures` and carries on with the
    entries read so far (or with the first of two equal keys). The rest of the dictionary is then invisible to
    the walk, while a lenient viewer may still read it, so the file is refused instead (`damaged_object`)."""

    LOGGER = "pypdf.generic._data_structures"

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.thread = threading.get_ident()
        self.hit = False
        self._logger = logging.getLogger(self.LOGGER)
        self._level = self._logger.level

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread == self.thread:  # a check running in another thread is not ours
            self.hit = True

    def __enter__(self) -> "_DictionaryDamage":
        if self._logger.getEffectiveLevel() > logging.WARNING:
            self._logger.setLevel(logging.WARNING)
        self._logger.addHandler(self)
        return self

    def __exit__(self, *exc: object) -> None:
        self._logger.removeHandler(self)
        self._logger.setLevel(self._level)


class _Unsafe(Exception):
    """Internal: carries a fixed detail code."""


def check_pdf(data: bytes, max_bytes: int | None = None) -> PdfVerdict:
    """Decide whether `data` is a safe, readable PDF. Never raises."""
    try:
        return _check(data, max_bytes)
    except _Unsafe as exc:
        logger.debug("pdf refused: %s", exc)
        return PdfVerdict("unsafe_pdf", None, str(exc))
    except Exception as exc:  # noqa: BLE001 - hostile input must not escape
        logger.debug("pdf unreadable: %s", type(exc).__name__)
        return PdfVerdict("unsafe_pdf", None, "unreadable")


def _check(data: bytes, max_bytes: int | None) -> PdfVerdict:
    if not isinstance(data, (bytes, bytearray)) or bytes(data[:5]) != PDF_MAGIC:
        return PdfVerdict("not_pdf", None, "bad_magic")
    limit = max_bytes if max_bytes is not None else get_settings().max_pdf_upload_bytes
    if len(data) > limit:
        return PdfVerdict("too_large", None, "over_limit")
    data = bytes(data)
    deadline = time.monotonic() + TIME_BUDGET_SECONDS

    if b"%%EOF" not in data[-EOF_WINDOW:]:
        raise _Unsafe("truncated")
    _raw_scan(data)

    with _DictionaryDamage() as damage:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted or "/Encrypt" in reader.trailer:
            raise _Unsafe("encrypted")

        _walk_all_objects(reader, deadline)

        pages = len(reader.pages)
        if pages < 1:
            raise _Unsafe("no_pages")
        if pages > MAX_PAGES:
            raise _Unsafe("too_many_pages")
        first = reader.pages[0]
        if not isinstance(first, DictionaryObject):
            raise _Unsafe("unreadable_page")
    if damage.hit:
        raise _Unsafe("damaged_object")
    return PdfVerdict("ok", pages, None)


def _strip_streams(data: bytes) -> bytes:
    """Remove `stream<EOL> ... endstream` spans in one linear pass.

    A regex with a lazy `.*?` rescans to the end of the file for every `stream`
    that has no `endstream`, which is quadratic and cannot be interrupted.
    Here, when no `endstream` follows, no later `stream` can match either, so
    the rest of the file is kept (the same result as the regex)."""
    parts: list[bytes] = []
    pos = 0
    while True:
        start = _STREAM_START.search(data, pos)
        if start is None:
            break
        end = data.find(b"endstream", start.end())
        if end < 0:
            break
        parts.append(data[pos:start.start()])
        pos = end + len(b"endstream")
    parts.append(data[pos:])
    return b"".join(parts)


def _raw_scan(data: bytes) -> None:
    """Look for forbidden names in the bytes outside streams (escapes decoded)."""
    outside = _strip_streams(data)
    decoded = _HEX_ESCAPE.sub(lambda m: bytes([int(m.group(1), 16)]), outside)
    if _RAW_FORBIDDEN.search(decoded):
        raise _Unsafe("forbidden_name")


def _object_numbers(reader: PdfReader) -> list[int]:
    numbers: set[int] = set()
    for table in reader.xref.values():
        numbers.update(int(n) for n in table)
    numbers.update(int(n) for n in reader.xref_objStm)
    if len(numbers) > MAX_OBJECTS:
        raise _Unsafe("too_many_objects")
    return sorted(numbers)


def _walk_all_objects(reader: PdfReader, deadline: float) -> None:
    seen: set[int] = set()
    roots: list[Any] = [reader.trailer]
    for number in _object_numbers(reader):
        if time.monotonic() > deadline:
            raise _Unsafe("too_slow")
        try:
            roots.append(IndirectObject(number, 0, reader).get_object())
        except Exception:  # noqa: BLE001 - one bad object: the file is damaged
            raise _Unsafe("damaged_object") from None
    for root in roots:
        _walk(root, 0, seen, deadline)


def _walk(node: Any, depth: int, seen: set[int], deadline: float) -> None:
    if depth > MAX_WALK_DEPTH:
        raise _Unsafe("too_deep")
    if time.monotonic() > deadline:
        raise _Unsafe("too_slow")
    if isinstance(node, IndirectObject):
        # Targets are visited as roots of their own; do not chase (loops).
        if node.idnum in seen:
            return
        seen.add(node.idnum)
        try:
            node = node.get_object()
        except Exception:  # noqa: BLE001
            raise _Unsafe("damaged_object") from None
    if isinstance(node, NameObject):
        if _name(node) in FORBIDDEN_NAMES:
            raise _Unsafe("forbidden_name")
        return
    if isinstance(node, ArrayObject):
        for item in node:
            _walk(item, depth + 1, seen, deadline)
        return
    if isinstance(node, DictionaryObject):  # includes StreamObject
        is_stream = isinstance(node, StreamObject)
        for key, value in node.items():
            name = _name(key)
            if name in FORBIDDEN_NAMES:
                raise _Unsafe("forbidden_name")
            if is_stream and name == "/Type" and _name(value) == "/EmbeddedFile":
                raise _Unsafe("forbidden_name")
            if name == "/OpenAction":
                _check_open_action(value)
            _walk(value, depth + 1, seen, deadline)


def _check_open_action(value: Any) -> None:
    resolved = value.get_object() if isinstance(value, IndirectObject) else value
    if isinstance(resolved, ArrayObject):
        return  # a plain destination: "open at this page"
    if isinstance(resolved, DictionaryObject):
        actions = [_name(value) for key, value in resolved.items() if _name(key) == "/S"]
        if actions and all(action in SAFE_OPEN_ACTIONS for action in actions):
            return
    raise _Unsafe("open_action")
