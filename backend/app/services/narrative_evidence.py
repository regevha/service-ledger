"""Find source crops for narrative fields using the text in the paragraph."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from math import isfinite

from app.schemas import FieldExcerptOut, RectOut
from app.services.page_text import MAX_WORDS_PER_PAGE, WordBox

_FIELD_HEADINGS = {
    "work_performed": (
        "work performed solution comments", "work performed", "solution comments",
        "repair description", "תיאור העבודה", "תיאור התיקון", "עבודה שבוצעה", "פעולות שבוצעו",
    ),
    "fault_description": ("subject", "description", "fault description", "תיאור התקלה", "תאור התקלה"),
    "service_description": ("subject", "description", "service description", "תיאור השירות", "תאור השירות"),
}
_OTHER_HEADINGS = (
    "cause", "root cause", "parts", "parts used", "parts replaced", "calibrated tools",
    "labor", "travel", "customer approval", "service date", "visit date",
    "סיבת התקלה", "חלפים", "חלקים שהוחלפו", "שעות עבודה", "שעות נסיעה",
)
_PAGE_NUMBER = re.compile(r"(?:page )?\d+ (?:of )?\d+")


@dataclass(frozen=True)
class _Token:
    text: str
    page: int
    word: WordBox


@dataclass
class _Block:
    tokens: list[_Token]
    heading_y: float | None = None
    other_section: bool = False


def _words(value: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return re.findall(r"[^\W_]+", normalized)


def _rows(boxes: list[WordBox], *, rtl: bool) -> list[list[WordBox]]:
    def center(box: WordBox) -> float:
        return box.y + box.h / 2

    valid = [
        box for box in boxes
        if all(isfinite(n) for n in (box.x, box.y, box.w, box.h))
        and 0 <= box.x < 1 and 0 <= box.y < 1
        and box.w > 0 and box.h > 0
        and box.x + box.w <= 1.001 and box.y + box.h <= 1.001
    ]
    rows: list[list[WordBox]] = []
    for box in sorted(valid, key=center):
        if rows and center(box) - center(rows[-1][0]) <= .008:
            rows[-1].append(box)
        else:
            rows.append([box])
    return [sorted(row, key=lambda box: box.x, reverse=rtl) for row in rows]


def _heading_length(tokens: list[_Token], labels: list[list[str]]) -> int:
    row = [token.text for token in tokens]
    for label in labels:
        if row[:len(label)] != label:
            continue
        last_word = tokens[len(label) - 1].word
        if row == label or last_word.text.rstrip().endswith(":"):
            return len(label)
    return 0


def _page_blocks(
    page: int, boxes: list[WordBox], headings: set[str], other_headings: set[str], *, rtl: bool,
) -> list[_Block]:
    labels = sorted((_words(label) for label in headings | other_headings), key=len, reverse=True)
    blocks = [_Block([])]
    previous_y = -.1
    for row in _rows(boxes, rtl=rtl):
        y = min(box.y for box in row)
        tokens = [_Token(text, page, box) for box in row for text in _words(box.text)]
        if not tokens:
            continue
        if (y < .15 or y > .85) and _PAGE_NUMBER.fullmatch(" ".join(token.text for token in tokens)):
            continue
        heading_length = _heading_length(tokens, labels)
        if heading_length:
            heading = " ".join(token.text for token in tokens[:heading_length])
            if heading not in headings or blocks[-1].heading_y is None:
                blocks.append(_Block([], other_section=heading not in headings))
            blocks[-1].heading_y = y if heading in headings else None
            tokens = tokens[heading_length:]
        elif y - previous_y > .05:
            # A large gap ends the preceding text block. Keep the label for a short value
            # printed on the next line under a field heading with extra space.
            if blocks[-1].tokens or blocks[-1].heading_y is None or y - previous_y > .09:
                blocks.append(_Block([]))
        blocks[-1].tokens.extend(tokens)
        previous_y = y
    return [block for block in blocks if block.tokens]


def _document_blocks(
    pages: dict[int, list[WordBox]], name: str, label: str, *, rtl: bool,
) -> list[_Block]:
    headings = {" ".join(_words(heading)) for heading in (*_FIELD_HEADINGS[name], label)}
    headings.discard("")
    other_headings = set(_OTHER_HEADINGS).union(*_FIELD_HEADINGS.values()) - headings
    blocks: list[_Block] = []
    for page, boxes in sorted(pages.items()):
        page_blocks = _page_blocks(page, boxes, headings, other_headings, rtl=rtl)
        if blocks and page_blocks:
            prev, next_block = blocks[-1], page_blocks[0]
            tail, head = prev.tokens[-1], next_block.tokens[0]
            # Continue an unlabeled paragraph near the page break. Matching the field
            # value across the break still has to establish that these are one passage.
            if (
                tail.page == page - 1 and tail.word.y >= .76 and head.word.y <= .20
                and next_block.heading_y is None and not (prev.other_section or next_block.other_section)
            ):
                prev.tokens.extend(page_blocks.pop(0).tokens)
        blocks.extend(page_blocks)
    return [block for block in blocks if not block.other_section]


def _exact_matches(block: _Block, target: list[str]) -> list[list[_Token]]:
    tokens = block.tokens
    texts = [token.text for token in tokens]
    size = len(target)
    hits = []
    for start, text in enumerate(texts):
        if text != target[0] or texts[start:start + size] != target:
            continue
        first = tokens[start]
        if size == 2 and (
            block.heading_y is None or first.page != tokens[0].page
            or not 0 <= first.word.y - block.heading_y <= .09
        ):
            continue
        hits.append(tokens[start:start + size])
    return hits


def _partial_match(tokens: list[_Token], target: list[str]) -> tuple[int, int] | None:
    if len(target) < 8:
        return None
    match = SequenceMatcher(a=target, b=[token.text for token in tokens]).get_matching_blocks()
    runs = [run for run in match if run.size]
    if not runs or max(run.size for run in runs) < 4:
        return None
    left, right = runs[0].b, runs[-1].b + runs[-1].size
    matched = sum(run.size for run in runs)
    if matched < .75 * max(len(target), right - left):
        return None
    # The evidence on every page must include substantive matches of its own.
    by_page: dict[int, set[str]] = {}
    for run in runs:
        for token in tokens[run.b:run.b + run.size]:
            by_page.setdefault(token.page, set()).add(token.text)
    if any(len(by_page.get(token.page, set())) < 3 for token in tokens[left:right]):
        return None
    return left, right


def _crop(page: int, words: list[WordBox]) -> FieldExcerptOut:
    left = max(0, min(word.x for word in words) - .024)
    right = min(1, max(word.x + word.w for word in words) + .024)
    top = max(0, min(word.y for word in words) - .014)
    bottom = min(1, max(word.y + word.h for word in words) + .014)
    return FieldExcerptOut(page=page, crop=RectOut(x=left, y=top, w=right - left, h=bottom - top), kind="value")


def narrative_excerpts(
    pages: dict[int, list[WordBox]], name: str, value: object, label: str,
) -> list[FieldExcerptOut]:
    """Return one crop per page of an unambiguous matched narrative passage."""
    if name not in _FIELD_HEADINGS or not isinstance(value, str):
        return []
    target = _words(value)
    if len(set(target)) < 2 or sum(map(len, target)) < 10:
        return []
    if any(len(boxes) >= MAX_WORDS_PER_PAGE for boxes in pages.values()):
        return []
    rtl = bool(re.match(r"[א-ת]", target[0]))
    blocks = _document_blocks(pages, name, label, rtl=rtl)
    matches = [hit for block in blocks for hit in _exact_matches(block, target)]
    if not matches:
        for block in blocks:
            partial = _partial_match(block.tokens, target)
            if partial is None:
                continue
            start, end = partial
            # A second similar passage within the same section is also ambiguous.
            if _partial_match(block.tokens[:start], target) or _partial_match(block.tokens[end:], target):
                return []
            matches.append(block.tokens[start:end])
    if not matches and name in {"fault_description", "service_description"}:
        # A unique populated Subject/Description is useful even for a wrong
        # extraction. Never show an empty heading or borrow the next section.
        keywords = {text for text in target if len(text) > 2 and text not in {"the", "and", "for", "with"}}
        labeled = []
        for block in blocks:
            if block.heading_y is None or not 2 <= len(block.tokens) <= 80:
                continue
            if any(abs(token.word.y - block.heading_y) <= .01 for token in block.tokens):
                labeled.append(block.tokens)
            overlap = keywords.intersection(token.text for token in block.tokens)
            if len(overlap) >= max(3, len(keywords) * .75):
                matches.append(block.tokens)
        if not matches and len(labeled) == 1:
            matches = labeled
    if len(matches) != 1:
        return []
    by_page: dict[int, list[WordBox]] = {}
    for token in matches[0]:
        by_page.setdefault(token.page, []).append(token.word)
    return [_crop(page, words) for page, words in by_page.items()]
