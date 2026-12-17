"""Page context for checking extracted fields against their source."""
from __future__ import annotations

import io
import json
import math
import re
import subprocess
import sys
from datetime import date
from pathlib import Path
from threading import BoundedSemaphore
from time import monotonic
from typing import Literal, NamedTuple

import pypdfium2 as pdfium
from PIL import Image, ImageOps

from app.schemas import (
    REPORT_DATE_KEY,
    ExcerptPageOut,
    FieldExcerptOut,
    FieldExcerptPairOut,
    FieldLocationOut,
    RectOut,
)
from app.services.date_evidence import date_excerpt
from app.services.field_locator import FieldToLocate, Located, _scalar_text, _variants
from app.services.narrative_evidence import narrative_excerpts
from app.services.page_text import MAX_WORDS_PER_PAGE, PDFIUM_LOCK, WordBox

_LABEL_ALIASES = {
    "serial number": ("מס סידורי", "Serial/Lot Number"),
    "service date": ("תאריך", "Visit date"),
    "labor hours": ("שעות עבודה",),
    "travel hours": ("שעות נסיעה",),
    "fault description": ("Subject",),
    "instrument": ("סוג המכשיר",),
    "start": ("משעה",),
    "end": ("עד שעה",),
}
_TRANSLATED_LABELS = {
    REPORT_DATE_KEY: ("Visit date", "תאריך השירות", "תאריך שירות", "תאריך הביקור", "תאריך ביקור"),
    "fault_description": ("Subject", "תיאור התקלה", "תאור התקלה"),
    "service_description": ("Subject", "תיאור השירות", "תאור השירות"),
    "work_performed": ("Solution comments", "תיאור התיקון", "תאור התיקון", "תיאור העבודה", "עבודה שבוצעה", "פעולות שבוצעו"),
    "root_cause": ("Cause", "סיבת התקלה"),
    "components_replaced": ("Parts Used", "Parts replaced", "חלקים שהוחלפו", "חלפים שהוחלפו"),
    "serial_number": ("מס סידורי", "מספר סידורי", "מספר מכשיר", "Serial/Lot Number"),
    "labor_hours": ("Labor", "שעות עבודה", "סה״כ שעות עבודה"),
    "travel_hours": ("שעות נסיעה", "סה״כ שעות נסיעה"),
}
_SECTION_FIELDS = frozenset({"fault_description", "service_description", "work_performed", "components_replaced"})
_OCR_MAX_PAGES = 2
_OCR_TIMEOUT = 6.0
_OCR_MAX_EDGE = 1900
_OCR_MAX_PIXELS = 25_000_000
_OCR_SLOT = BoundedSemaphore()
_OCR_SCRIPT = Path(__file__).parents[2] / "scripts" / "excerpt_ocr.ps1"


class LabelHit(NamedTuple):
    page: int
    words: list[WordBox]
    rtl: bool


def _around(rects: list[RectOut] | list[WordBox], width: float, height: float, pad_x: float, pad_y: float) -> RectOut:
    left, top = min(r.x for r in rects), min(r.y for r in rects)
    right, bottom = max(r.x + r.w for r in rects), max(r.y + r.h for r in rects)
    w = min(1, max(width, right - left + pad_x))
    h = min(1, max(height, bottom - top + pad_y))
    return RectOut(x=min(1 - w, max(0, (left + right - w) / 2)),
                   y=min(1 - h, max(0, (top + bottom - h) / 2)), w=w, h=h)


def _valid_rect(rect: RectOut | WordBox) -> bool:
    x, y, w, h = rect.x, rect.y, rect.w, rect.h
    return (
        all(math.isfinite(n) for n in (x, y, w, h))
        and 0 <= x < 1 and 0 <= y < 1 and w > 0 and h > 0
        and x + w <= 1.001 and y + h <= 1.001
    )


def position_excerpt(location: FieldLocationOut | None, page_count: int) -> FieldExcerptOut | None:
    if (
        location is None
        or location.ambiguous
        or not 1 <= location.page <= page_count
        or not location.rects
        or not all(_valid_rect(r) for r in location.rects)
    ):
        return None
    kind: Literal["model", "template", "value"] = "value"
    if location.source == "model":
        kind = "model"
    elif location.source == "template":
        kind = "template"
    elif location.matches > 1:
        # The highlight locator can select a word from repeated values using partial labels.
        # A standalone value crop needs a unique match when no complete label was found.
        return None
    return FieldExcerptOut(page=location.page, crop=_around(location.rects, .58, .105, .17, .07), kind=kind)


def _tokens(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


def _label_hits(
    parts_by_page: dict[int, list[tuple[str, WordBox]]], label: str, *, source_aliases: tuple[str, ...] | None = None,
) -> list[LabelHit]:
    hits: dict[tuple[int, tuple[WordBox, ...]], LabelHit] = {}
    aliases = _LABEL_ALIASES.get(label.casefold(), ()) if source_aliases is None else source_aliases
    for alias in (label, *aliases):
        key = _tokens(alias)
        if not key:
            continue
        rtl = bool(re.search("[א-ת]", alias))
        orders = [key]
        if rtl:
            orders.append(key[::-1])
            if source_aliases is not None:
                # PDF generators also store each Hebrew word in visual order.
                visual = [token[::-1] if re.fullmatch("[א-ת]+", token) else token for token in key]
                orders.extend((visual, visual[::-1]))
        for page, parts in parts_by_page.items():
            for i, (first, _) in enumerate(parts):
                if not any(first == order[0] for order in orders):
                    continue
                run = parts[i:i + len(key)]
                words = [word for _, word in run]
                if (
                    [token for token, _ in run] in orders
                    and max(w.y for w in words) - min(w.y for w in words) <= .008
                    and all(abs(a.x - b.x) <= .14 for a, b in zip(words, words[1:]))
                ):
                    unique_words = tuple(dict.fromkeys(words))
                    hits[(page, unique_words)] = LabelHit(page, list(unique_words), rtl)
        if hits and alias == label and source_aliases is None:
            break
    return list(hits.values())


def _section_pairs(words: list[WordBox], hits: list[LabelHit], field: str) -> list[FieldExcerptPairOut]:
    pairs: dict[str, FieldExcerptPairOut] = {}
    for hit in sorted(hits, key=lambda h: min(w.y for w in h.words)):
        y = min(w.y for w in hit.words)
        headings = [w for w in words if .018 < y - w.y < .065 and w.text.upper() in {"LABOR", "TRAVEL"} and w.x < .3]
        left = min(w.x for w in hit.words)
        if len(headings) != 1 or left < .45:
            return []
        title = headings[0]
        left = min(.68, left - .02)
        pairs[title.text.upper()] = FieldExcerptPairOut(
            title=_around([title], .16, .036, .025, .012),
            cell=RectOut(x=left, y=y - .01, w=min(1 - left, .36), h=min(1 - y + .01, .068)),
        )
    if len(pairs) != 2:
        return []
    # Only separate the evidence when both headings are unambiguous. The
    # extracted number and the physical order of the rows are not reliable.
    heading = {"labor_hours": "LABOR", "travel_hours": "TRAVEL"}.get(field)
    return [pairs[heading]] if heading else list(pairs.values())


def _comparison(hits: list[LabelHit], pages: dict[int, list[WordBox]], field: str) -> FieldExcerptOut | None:
    first = hits[0]
    if len(hits) != 2 or hits[1].page != first.page:
        return None
    second = hits[1]
    boxes = first.words + second.words
    top = max(0, min(b.y for b in boxes) - .065)
    bottom = min(1, max(b.y + b.h for b in boxes) + .055)
    if (
        bottom - top > .28
        or abs(min(w.y for w in first.words) - min(w.y for w in second.words)) < .018
        or abs(min(w.x for w in first.words) - min(w.x for w in second.words)) >= .04
    ):
        return None
    excerpt = FieldExcerptOut(page=first.page, crop=RectOut(x=0, y=top, w=1, h=bottom - top), kind="comparison")
    pairs = _section_pairs(pages[first.page], hits, field)
    if len(pairs) == 1:
        pair = pairs[0]
        excerpt.kind = "label"
        excerpt.crop = _around([pair.title, pair.cell], 0, 0, .01, .01)
    if pairs:
        excerpt.pairs = pairs
    return excerpt


def _label_excerpt(hit: LabelHit, location: FieldLocationOut | None) -> FieldExcerptOut:
    x0, x1 = min(b.x for b in hit.words), max(b.x + b.w for b in hit.words)
    y = sum(b.y + b.h / 2 for b in hit.words) / len(hit.words)
    left = max(0, x0 - (.34 if hit.rtl else .035))
    right = min(1, x1 + (.035 if hit.rtl else .34))
    # Include distant values only when they line up with the label's row and reading direction.
    if location and location.source == "text" and location.page == hit.page and not location.ambiguous:
        for box in location.rects:
            if _valid_rect(box) and abs(box.y + box.h / 2 - y) <= .012:
                if hit.rtl and box.x < x0:
                    left = max(0, min(left, box.x - .025))
                elif not hit.rtl and box.x > x1:
                    right = min(1, max(right, box.x + box.w + .025))
    h = .085
    if [token for word in hit.words for token in _tokens(word.text)] == ["subject"]:
        # The repair form prints the description below the subject.
        y += .012
        h = .06
    crop = RectOut(x=left, y=min(1 - h, max(0, y - h / 2)), w=right - left, h=h)
    return FieldExcerptOut(page=hit.page, crop=crop, kind="label")


def _render_ocr_page(path: Path, page: int) -> bytes:
    with PDFIUM_LOCK:
        with pdfium.PdfDocument(str(path)) as pdf:
            pdf.init_forms()
            pdf_page = pdf[page - 1]
            width, height = pdf_page.get_size()
            if min(width, height) <= 0 or not math.isfinite(max(width, height)):
                raise ValueError("Invalid page dimensions")
            scale = _OCR_MAX_EDGE / max(width, height)
            image = pdf_page.render(scale=scale, may_draw_forms=True).to_pil().convert("RGB")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _render_ocr_image(path: Path) -> bytes:
    with Image.open(path) as source:
        if source.width * source.height > _OCR_MAX_PIXELS:
            raise ValueError("Image is too large for excerpt OCR")
        image = ImageOps.exif_transpose(source).convert("RGB")
        image.thumbnail((_OCR_MAX_EDGE, _OCR_MAX_EDGE))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()


def _scan_words(path: Path, page_count: int) -> dict[int, list[WordBox]]:
    return _scan_original_words(path, range(1, page_count + 1))


def _scan_original_words(path: Path, page_numbers: list[int] | range, *, image: bool = False) -> dict[int, list[WordBox]]:
    if sys.platform != "win32" or not 1 <= len(page_numbers) <= _OCR_MAX_PAGES or not _OCR_SCRIPT.is_file():
        return {}
    if not _OCR_SLOT.acquire(blocking=False):
        return {}
    try:
        pages = {}
        deadline = monotonic() + _OCR_TIMEOUT
        for page in page_numbers:
            if monotonic() >= deadline:
                return {}
            png = _render_ocr_image(path) if image else _render_ocr_page(path, page)
            remaining = deadline - monotonic()
            if remaining <= 0:
                return {}
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(_OCR_SCRIPT)],
                input=png, capture_output=True, check=True, timeout=remaining,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            words = [WordBox(**word) for word in json.loads(result.stdout)[:MAX_WORDS_PER_PAGE]]
            pages[page] = [word for word in words if _valid_rect(word)]
        return pages
    except (OSError, subprocess.SubprocessError, TypeError, ValueError, Image.DecompressionBombError, pdfium.PdfiumError):
        return {}
    finally:
        _OCR_SLOT.release()


def _ocr_value_excerpt(pages: dict[int, list[WordBox]], value: object) -> FieldExcerptOut | None:
    text = _scalar_text(value)
    if text is None:
        return None
    # Single short numbers match too easily. Keep leading zeros in identifiers.
    variants = {v[0].casefold() for v in _variants(text) if len(v) == 1 and len(v[0]) >= 5}
    matches = [(page, w) for page, words in pages.items() for w in words if w.text.strip(".,:;").casefold() in variants]
    if len(matches) != 1:
        return None
    page, word = matches[0]
    return FieldExcerptOut(page=page, crop=_around([word], .68, .09, .32, .055), kind="ocr")


def _invariant_tokens(item: FieldToLocate) -> set[str]:
    value = _scalar_text(item.value)
    if value is None:
        return set()
    if item.name == REPORT_DATE_KEY:
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            return set()
        # Hebrew forms use day/month order. Never try the ambiguous US variant.
        return {value} | {
            separator.join((day, month, year))
            for separator in ("/", ".", "-")
            for day in (str(parsed.day), f"{parsed.day:02d}")
            for month in (str(parsed.month), f"{parsed.month:02d}")
            for year in (str(parsed.year), f"{parsed.year % 100:02d}")
        }
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./-]{3,}[A-Za-z0-9]", value) and any(c.isdigit() for c in value):
        # Short totals, decimal quantities, and translated prose are unreliable anchors.
        if any(c.isalpha() for c in value) or value.isdigit():
            return {value.casefold()}
    return set()


def _center_y(word: WordBox) -> float:
    return word.y + word.h / 2


def _heading_y(hit: LabelHit) -> float:
    return sum(map(_center_y, hit.words)) / len(hit.words)


def _translated_label_crop(hit: LabelHit, words: list[WordBox], next_heading: float, *, section: bool) -> RectOut:
    center = _heading_y(hit)
    tolerance = max(.007, min(.015, max(word.h for word in hit.words) * .8))
    selected = [word for word in words if word in hit.words or abs(_center_y(word) - center) <= tolerance]
    if section:
        stop = min(next_heading - tolerance, center + .11)
        previous_row = center
        after = sorted(words, key=_center_y)
        row = [word for word in after if center + tolerance < _center_y(word) < stop]
        for word in row:
            current_y = _center_y(word)
            if current_y - previous_row > .035:
                break
            selected.append(word)
            previous_row = current_y
    return _around(selected, .20, .024, .035, .013)


def build_translation_excerpts(
    path: Path, located: Located, wanted: list[FieldToLocate], ignored_pages: list, *, image: bool,
) -> dict[str, FieldExcerptOut]:
    """Verify translated fields with text and coordinates from the original pages."""
    ignored = {
        row["page"] for row in ignored_pages if isinstance(row, dict) and type(row.get("page")) is int
    }
    if image:
        pages = {} if 1 in ignored else _scan_original_words(path, [1], image=True)
        scans = set(pages)
    else:
        if located.page_count - len(located.pages) > len(ignored):
            return {}  # The PDF locator caps how many pages it reads.
        page_numbers = [page for page in range(1, located.page_count + 1) if page not in ignored]
        if any(page not in located.pages for page in page_numbers):
            return {}
        scans = {page for page in page_numbers if not located.pages[page]}
        pages = {page: located.pages[page] for page in page_numbers if page not in scans}
        if scans:
            pages.update(_scan_original_words(path, sorted(scans)))
        if any(not pages.get(page) for page in page_numbers):
            return {}  # There could be a second occurrence on a page we could not read.

    if any(len(words) >= MAX_WORDS_PER_PAGE for words in pages.values()):
        return {}  # Text on a page may have been truncated.
    pages = {page: [word for word in words if _valid_rect(word)] for page, words in pages.items()}
    parts = {page: [(token, w) for w in words for token in _tokens(w.text)]
             for page, words in pages.items()}
    hits_by_name = {
        item.name: _label_hits(parts, item.label.replace("_", " "), source_aliases=_TRANSLATED_LABELS.get(item.name, ()))
        for item in wanted
    }
    other_labels = tuple(alias for name, aliases in _TRANSLATED_LABELS.items() if name not in hits_by_name for alias in aliases)
    headings = _label_hits(parts, "", source_aliases=other_labels)
    for hits in hits_by_name.values():
        headings.extend(hits)
    headings_by_page: dict[int, list[float]] = {}
    for heading in headings:
        headings_by_page.setdefault(heading.page, []).append(_heading_y(heading))
    excerpts = {}
    for item in wanted:
        hits = hits_by_name[item.name]
        # Two aliases may cover the same heading, such as "work hours" and "total work hours".
        hits = [hit for hit in hits if not any(
            hit.page == other.page and set(hit.words) < set(other.words) for other in hits
        )]
        if len(hits) > 1:
            continue
        if hits:
            hit = hits[0]
            center = _heading_y(hit)
            next_heading = min((y for y in headings_by_page[hit.page] if y > center + .015), default=1)
            crop = _translated_label_crop(hit, pages[hit.page], next_heading, section=item.name in _SECTION_FIELDS)
            excerpts[item.name] = FieldExcerptOut(page=hit.page, crop=crop, kind="ocr" if hit.page in scans else "label")
            continue
        tokens = _invariant_tokens(item)
        if not tokens:
            continue
        matches = [(page, w) for page, words in pages.items() for w in words
                   if w.text.strip(".,:;()[]").casefold() in tokens]
        if len(matches) > 1 and item.name == REPORT_DATE_KEY:
            ranked = date_excerpt(pages, item.value)
            if ranked and ranked.kind == "timesheet":
                if ranked.page in scans:
                    ranked.kind = "ocr"
                excerpts[item.name] = ranked
        elif len(matches) == 1:
            page, word = matches[0]
            excerpts[item.name] = FieldExcerptOut(
                page=page, crop=_around([word], .26, .024, .055, .013), kind="ocr" if page in scans else "value",
            )
    return excerpts


def _time_columns(words: list[WordBox], pair: FieldExcerptPairOut) -> FieldExcerptPairOut | None:
    """Keep the date and rounded hours aligned, including every travel row."""
    title, cell = pair.title, pair.cell
    starts = [w for w in words if w.text.lower() == "start" and w.x < .3 and abs(w.y - cell.y - .01) < .01]
    if len(starts) != 1:
        return None
    start = starts[0]
    row_dates = sorted((w for w in words if abs(w.x - start.x) < .02 and w.y > start.y + .01
                        and re.fullmatch(r"\d{1,2}[./-]\d{1,2}[./-]\d{4}", w.text)), key=lambda w: w.y)
    bottom = start.y
    for row in row_dates:
        if row.y - bottom > .045:
            break
        bottom = row.y + row.h
    if bottom == start.y:
        return None
    left = max(0, start.x - .016)
    right = min((w.x for w in words if w.x >= cell.x and abs(w.y - start.y) < .01), default=1) - .016
    width = min(.22, 1 - right, right - left)
    height = min(1, bottom + .012) - title.y
    if width < .16 or height <= 0:
        return None
    return FieldExcerptPairOut(
        title=RectOut(x=left, y=title.y, w=width, h=height),
        cell=RectOut(x=right, y=title.y, w=width, h=height),
    )


def build_excerpts(
    path: Path, located: Located, wanted: list[FieldToLocate], locations: dict[str, FieldLocationOut],
) -> dict[str, FieldExcerptOut]:
    excerpts = {}
    for name, location in locations.items():
        excerpt = position_excerpt(location, located.page_count)
        if excerpt and (excerpt.kind != "value" or len(located.pages) == located.page_count):
            excerpts[name] = excerpt

    ocr = not located.has_text
    if ocr:
        if all(item.name in excerpts for item in wanted):
            return excerpts
        pages = _scan_words(path, located.page_count)
    elif len(located.pages) == located.page_count:
        pages = located.pages
    else:
        return excerpts

    parts = {page: [(token, w) for w in words if _valid_rect(w) for token in _tokens(w.text)]
             for page, words in pages.items()}
    for item in wanted:
        if ocr and item.name in excerpts:
            continue
        if not ocr and item.name == REPORT_DATE_KEY and item.value:
            date_view = date_excerpt(pages, item.value)
            if date_view:
                if date_view.kind != "value" or item.name not in excerpts:
                    excerpts[item.name] = date_view
            elif not locations.get(item.name) or locations[item.name].source == "text":
                excerpts.pop(item.name, None)
            continue
        if not ocr and item.name in {"work_performed", "fault_description", "service_description"} and item.value:
            crops = narrative_excerpts(pages, item.name, item.value, item.label)
            if crops:
                view = crops[0]
                if len(crops) > 1:
                    view.continuation = [ExcerptPageOut(page=c.page, crop=c.crop) for c in crops[1:]]
                excerpts[item.name] = view
            # A heading on its own cannot substantiate the extracted paragraph.
            continue
        # The seeded templates use machine names when no printed label was supplied.
        hits = _label_hits(parts, item.label.replace("_", " "))
        if not hits and item.name in {"labor_hours", "travel_hours"}:
            # A generic total alone cannot distinguish labor from travel.
            totals = _label_hits(parts, "Total rounded hours")
            if totals:
                excerpts.pop(item.name, None)
                comparison = _comparison(totals, pages, item.name)
                if comparison and comparison.pairs:
                    excerpts[item.name] = comparison
                continue
        if len(hits) > 1:
            # A repeated label can contradict a unique value elsewhere in the document.
            excerpts.pop(item.name, None)
            comparison = _comparison(hits, pages, item.name)
            if comparison:
                excerpts[item.name] = comparison
        elif hits:
            hit = hits[0]
            excerpts[item.name] = (
                FieldExcerptOut(page=hit.page, crop=_around(hit.words, .78, .095, .56, .055), kind="ocr")
                if ocr else _label_excerpt(hit, locations.get(item.name))
            )
        elif ocr:
            excerpt = _ocr_value_excerpt(pages, item.value)
            if excerpt:
                excerpts[item.name] = excerpt
    service = excerpts.get(REPORT_DATE_KEY)
    if service and service.kind == "timesheet":
        for name in ("labor_hours", "travel_hours"):
            hours = excerpts.get(name)
            if hours and hours.page == service.page and len(hours.pairs) == 1:
                columns = _time_columns(pages[service.page], hours.pairs[0])
                if columns:
                    hours.pairs = [columns]
                    hours.crop = _around([columns.title, columns.cell], 0, 0, 0, 0)
                    hours.kind = "timesheet"
    return excerpts
