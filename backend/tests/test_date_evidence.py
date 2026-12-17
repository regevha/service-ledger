from datetime import date

from app.services.date_evidence import date_excerpt
from app.services.page_text import WordBox


def _word(text: str, x: float, y: float, width: float = .05) -> WordBox:
    return WordBox(text, x, y, width, .01, round(y * 1000))


def _timesheet(title: str, y: float, starts: list[str], end: str = "18/04/2021") -> list[WordBox]:
    boxes = [
        _word(title, .08, y),
        _word("Start Date And Time", .095, y + .05, .15),
        _word("End Date And Time", .29, y + .05, .14),
        _word("Total rounded hours", .75, y + .05, .16),
    ]
    for index, start in enumerate(starts):
        row_y = y + .08 + .026 * index
        boxes.extend((
            _word(start, .08, row_y, .09),
            _word("09:00", .175, row_y),
            _word(end, .29, row_y, .09),
            _word("10:00", .387, row_y),
            _word("1.0", .75, row_y),
        ))
    return boxes


def test_repeated_dates_prefer_labor_and_crop_to_its_left_columns():
    earlier_page = [_word("Signature date", .1, .28, .13), _word("18/04/2021", .28, .28, .09)]
    page = [
        *_timesheet("LABOR", .32, ["18/04/2021"]),
        *_timesheet("TRAVEL", .44, ["18/04/2021", "18/04/2021"]),
    ]
    # Geometry is authoritative even if PDF tokens are returned out of reading order.
    excerpt = date_excerpt({1: earlier_page, 2: page[::-1]}, "2021-04-18")
    assert excerpt is not None and (excerpt.page, excerpt.kind) == (2, "timesheet")
    crop = excerpt.crop
    assert crop.y < .32 < .37 < .41 <= crop.y + crop.h < .44
    assert crop.x < .08 < .43 < crop.x + crop.w < .60


def test_explicit_service_date_precedes_timesheets_and_handles_month_first():
    date_label = [_word("Service date:", .08, .12, .09), _word("04/18/2021", .195, .12, .09)]
    excerpt = date_excerpt({1: date_label, 2: _timesheet("LABOR", .32, ["04/18/2021"])}, date(2021, 4, 18))
    assert excerpt is not None and (excerpt.page, excerpt.kind) == (1, "label")
    assert excerpt.crop.y < .12 < excerpt.crop.y + excerpt.crop.h


def test_travel_is_used_when_labor_has_no_dated_row():
    words = [*_timesheet("LABOR", .32, []), *_timesheet("TRAVEL", .44, ["18/04/2021", "18/04/2021"])]
    excerpt = date_excerpt({2: words}, "2021-04-18")
    assert excerpt is not None and (excerpt.page, excerpt.kind) == (2, "timesheet")
    assert .42 < excerpt.crop.y < .44


def test_conflicting_starts_or_only_matching_end_do_not_corroborate():
    travel = _timesheet("TRAVEL", .55, ["18/04/2021"])
    conflicting = _timesheet("LABOR", .32, ["18/04/2021", "19/04/2021"])
    end_only = _timesheet("LABOR", .32, ["17/04/2021"])
    assert date_excerpt({1: [*conflicting, *travel]}, "2021-04-18") is None
    assert date_excerpt({1: [*end_only, *travel]}, "2021-04-18") is None


def test_repeated_or_unrelated_free_text_does_not_corroborate():
    contract = [_word("Contract start date", .08, .12, .16), _word("18/04/2021", .28, .12, .09)]
    signatures = [_word("Signatures", .08, .32, .10), _word("18/04/2021", .28, .35, .09)]
    free = [_word("Repaired", .08, .46, .07), _word("18/04/2021", .18, .46, .09)]
    assert date_excerpt({1: contract, 2: signatures}, "2021-04-18") is None
    assert date_excerpt({1: free, 2: free}, "2021-04-18") is None
    assert date_excerpt({1: [_word("07/04/2021", .18, .46, .09)]}, "2021-04-07") is None
    excerpt = date_excerpt({1: contract, 2: free}, "2021-04-18")
    assert excerpt is not None and (excerpt.page, excerpt.kind) == (2, "value")


def test_show_explicit_date_even_when_the_reading_needs_correction():
    words = [_word("Service date:", .08, .12, .09), _word("2021-04-17", .195, .12, .09)]
    result = date_excerpt({1: words, 2: _timesheet("LABOR", .32, ["18/04/2021"])}, "2021-04-18")
    assert result and result.kind == "label" and result.page == 1
