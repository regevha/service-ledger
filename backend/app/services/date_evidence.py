"""Find service-date evidence from labels and timesheet geometry."""
from __future__ import annotations

import math
import re
from datetime import date, datetime
from typing import Literal, NamedTuple

from app.schemas import FieldExcerptOut, RectOut
from app.services.page_text import WordBox

_DATE = re.compile(r"(\d{1,4})([./-])(\d{1,2})\2(\d{1,4})(?:T\d{2}:\d{2}(?::\d{2})?)?")
_LABELS = (
    "service date", "date of service", "visit date", "date of visit", "report date",
    "תאריך השירות", "תאריך שירות", "תאריך הביקור", "תאריך ביקור",
)
_START_LABELS = ("start date and time", "start date time", "start date")
_END_LABELS = ("end date and time", "end date time", "end date")
_SECTIONS = {
    "labor", "labour", "travel", "expense", "expenses", "parts used", "calibrated tools",
    "signatures", "service contract", "contract", "customer signature", "engineer signature",
}
_NON_SERVICE = re.compile(
    r"\b(?:contract|agreement|warranty|purchase order|po|signature|signed|"
    r"calibrat\w*|certificat\w*|expir\w*|printed|created|generated|invoice)\b"
    r"|חוזה|חתימ|כיול",
)
_ROW_TOLERANCE = .006
_ORDER = Literal["day-first", "month-first"]


class _Candidate(NamedTuple):
    page: int
    value: date | None
    boxes: list[WordBox]
    kind: Literal["label", "timesheet", "value"]


def _midline(word: WordBox) -> float:
    return word.y + word.h / 2


def _page_rows(words: list[WordBox]) -> list[list[WordBox]]:
    rows: list[list[WordBox]] = []
    valid = [
        word for word in words
        if all(math.isfinite(coord) for coord in (word.x, word.y, word.w, word.h))
        and 0 <= word.x < 1 and 0 <= word.y < 1
        and 0 < word.w <= 1.001 - word.x and 0 < word.h <= 1.001 - word.y
    ]
    for word in sorted(valid, key=_midline):
        if rows and _midline(word) - _midline(rows[-1][0]) <= _ROW_TOLERANCE:
            rows[-1].append(word)
        else:
            rows.append([word])
    return [sorted(row, key=lambda word: word.x) for row in rows]


def _tokens(row: list[WordBox]) -> list[tuple[str, WordBox]]:
    return [(token, word) for word in row for token in re.findall(r"\w+", word.text.casefold())]


def _label(row: list[WordBox], labels: tuple[str, ...]) -> list[WordBox]:
    parts = _tokens(row)
    for label in labels:
        words = label.split()
        orders = [words]
        if re.search("[א-ת]", label):
            visual = [word[::-1] for word in words]
            orders += [words[::-1], visual, visual[::-1]]
        for i in range(len(parts) - len(words) + 1):
            segment = parts[i:i + len(words)]
            if [token for token, _ in segment] in orders:
                boxes = list(dict.fromkeys(word for _, word in segment))
                if all(b.x - a.x - a.w <= .05 for a, b in zip(boxes, boxes[1:])):
                    return boxes
    return []


def _date_match(word: WordBox) -> re.Match[str] | None:
    return _DATE.fullmatch(word.text.strip(",:;().[]"))


def _date_order(rows_by_page: dict[int, list[list[WordBox]]]) -> _ORDER | None:
    orders: set[_ORDER] = set()
    for rows in rows_by_page.values():
        for row in rows:
            for word in row:
                match = _date_match(word)
                if match is None:
                    continue
                a, _, b, c = match.groups()
                if len(a) > 2 or len(c) not in {2, 4}:
                    continue
                if 12 < int(a) <= 31 and 1 <= int(b) <= 12:
                    orders.add("day-first")
                elif 12 < int(b) <= 31 and 1 <= int(a) <= 12:
                    orders.add("month-first")
    return orders.pop() if len(orders) == 1 else None


def _read_date(word: WordBox, order: _ORDER | None, expected: date) -> date | None:
    match = _date_match(word)
    if match is None:
        return None
    first, sep, second, third = match.groups()
    a, b, c = map(int, (first, second, third))
    if len(first) == 4 and sep == "-" and len(third) <= 2:
        year, month, day = a, b, c
    elif len(first) <= 2 and len(third) in {2, 4}:
        year = expected.year if len(third) == 2 and c == expected.year % 100 else c
        if a > 12 or b > 12:
            day, month = (a, b) if a > 12 else (b, a)
        elif a == b or order == "day-first":
            day, month = a, b
        elif order == "month-first":
            day, month = b, a
        else:
            return None
    else:
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _heading(row: list[WordBox]) -> str:
    return " ".join(token for token, _ in _tokens(row))


def _label_dates(rows: list[list[WordBox]], i: int, label: list[WordBox]) -> list[WordBox]:
    row = rows[i]
    rtl = any(re.search("[א-ת]", word.text) for word in label)
    following = row[:row.index(label[0])][::-1] if rtl else row[row.index(label[-1]) + 1:]
    # An intervening label means the date belongs to a different field on the same line.
    neighbor = next((word for word in following if re.search(r"\w", word.text)), None)
    if neighbor is not None:
        gap = label[0].x - neighbor.x - neighbor.w if rtl else neighbor.x - label[-1].x - label[-1].w
        return [neighbor] if gap <= .28 and _date_match(neighbor) else []
    if len(row) == len(label) and i + 1 < len(rows):
        below = rows[i + 1]
        if _midline(below[0]) - _midline(label[0]) <= .032:
            return [
                word for word in below
                if _date_match(word) and abs(word.x - label[0].x) < .055
            ]
    return []


def _timesheet(
    page: int, rows: list[list[WordBox]], heading: list[WordBox], order: _ORDER | None, expected: date,
) -> list[_Candidate]:
    header = next((
        (index, row, start) for index, row in enumerate(rows)
        if _midline(row[0]) - _midline(heading[0]) <= .085
        and (start := _label(row, _START_LABELS))
    ), None)
    if header is None:
        return []

    index, row, start = header
    end = _label(row, _END_LABELS)
    left = start[0].x
    right = end[0].x - .018 if end else left + .17
    candidate_rows: list[_Candidate] = []
    for data in rows[index + 1:]:
        if _midline(data[0]) - _midline(row[0]) > .15 or _NON_SERVICE.search(_heading(data)):
            break
        anchor = [word for word in data if left - .065 <= word.x < right and _date_match(word)]
        if anchor:
            crop_right = max(start[-1].x + start[-1].w, left + .26)
            if end:
                crop_right = max(crop_right, end[-1].x + end[-1].w, end[0].x + .11)
            context = [word for word in data if left - .065 <= word.x < crop_right]
            candidate_rows.extend(
                _Candidate(page, _read_date(word, order, expected), [*heading, *start, *end, *context], "timesheet")
                for word in anchor
            )
    return candidate_rows


def _excerpt(candidate: _Candidate) -> FieldExcerptOut:
    boxes = candidate.boxes
    left = max(0, min(box.x for box in boxes) - .018)
    top = max(0, min(box.y for box in boxes) - .009)
    right = min(1, max(box.x + box.w for box in boxes) + .022)
    bottom = min(1, max(box.y + box.h for box in boxes) + .01)
    return FieldExcerptOut(
        page=candidate.page, crop=RectOut(x=left, y=top, w=right - left, h=bottom - top), kind=candidate.kind,
    )


def date_excerpt(pages: dict[int, list[WordBox]], value: object) -> FieldExcerptOut | None:
    """Show the strongest corroborating source for a proposed service date."""
    if isinstance(value, datetime):
        expected = value.date()
    elif isinstance(value, date):
        expected = value
    elif isinstance(value, str):
        try:
            expected = date.fromisoformat(value)
        except ValueError:
            return None
    else:
        return None

    rows_by_page = {page: _page_rows(words) for page, words in sorted(pages.items())}
    order = _date_order(rows_by_page)
    explicit: list[_Candidate] = []
    labor: list[_Candidate] = []
    travel: list[_Candidate] = []
    free_text: list[_Candidate] = []
    for page, rows in rows_by_page.items():
        headings = [_heading(row) for row in rows]
        section = ""
        skip_below = False
        for i, row in enumerate(rows):
            title = headings[i]
            if title in _SECTIONS:
                section = title
            if title in {"labor", "labour", "travel"} and row[0].x < .35:
                stop = next((j for j in range(i + 1, len(rows)) if headings[j] in _SECTIONS), len(rows))
                found = _timesheet(page, rows[i + 1:stop], row, order, expected)
                (travel if title == "travel" else labor).extend(found)
            unrelated = bool(_NON_SERVICE.search(title))
            label = _label(row, _LABELS) if not unrelated else []
            if label:
                explicit.extend(
                    _Candidate(page, _read_date(word, order, expected), [*label, word], "label")
                    for word in _label_dates(rows, i, label)
                )
            if not (section or unrelated or skip_below or label):
                for word in row:
                    if _date_match(word):
                        context = [box for box in row if abs(box.x - word.x) < .16]
                        free_text.append(_Candidate(page, _read_date(word, order, expected), context, "value"))
            # A date directly below an unrelated label may be that label's value.
            skip_below = unrelated and not any(_date_match(word) for word in row)

    # A single printed service date is the source even if the proposed value
    # needs correction. Never replace it with a coincidental matching date.
    if len(explicit) == 1:
        return _excerpt(explicit[0])
    for candidates in (explicit, labor, travel):
        if candidates:
            return _excerpt(candidates[0]) if all(item.value == expected for item in candidates) else None
    matching = [candidate for candidate in free_text if candidate.value == expected]
    return _excerpt(matching[0]) if len(matching) == 1 else None
