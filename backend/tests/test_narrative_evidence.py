import pytest

from app.services.narrative_evidence import narrative_excerpts
from app.services.page_text import WordBox


def _row(text: str, y: float, line: int, *, x: float = .09) -> list[WordBox]:
    words = []
    for token in text.split():
        width = len(token) * .007
        words.append(WordBox(token, x, y, width, .012, line))
        x += width + .006
    return words


def test_repair_paragraph_on_next_page_beats_stranded_heading():
    pages = {
        1: _row("WORK PERFORMED / SOLUTION COMMENTS", .88, 25),
        2: [
            *_row("Installed blue roller inside the paper tray.", .07, 1),
            *_row("roller was visibly worn. tested the printer", .093, 2),
            *_row("by feeding ten sheets to check paper alignment.", .116, 3),
            *_row("output bin is clear with no loose pages.", .139, 4),
            *_row("printer is ready for pickup.", .162, 5),
            *_row("PARTS", .208, 6),
        ],
    }
    value = (
        "Installed the blue roller inside the paper tray. The roller was visibly worn. "
        "Tested the printer by feeding ten sheets to check paper alignment. "
        "The output bin was clear with no loose pages and the printer was ready for pickup."
    )

    excerpts = narrative_excerpts(pages, "work_performed", value, "Work performed")

    assert [excerpt.page for excerpt in excerpts] == [2]
    crop = excerpts[0].crop
    assert crop.y < .07
    assert .174 < crop.y + crop.h < .208


def test_spanning_paragraph_returns_ordered_crops_without_page_numbers():
    pages = {
        2: [
            *_row("Page 2 of 2", .024, 1),
            *_row("and confirmed the replacement held pressure.", .07, 2),
        ],
        1: [
            *_row("WORK PERFORMED / SOLUTION COMMENTS", .84, 30),
            *_row("Replaced the damaged pressure valve", .88, 31),
            *_row("Page 1 of 2", .96, 32),
        ],
    }

    excerpts = narrative_excerpts(
        pages, "work_performed",
        "Replaced the damaged pressure valve and confirmed the replacement held pressure.",
        "Work performed",
    )

    assert [excerpt.page for excerpt in excerpts] == [1, 2]
    first, second = (excerpt.crop for excerpt in excerpts)
    assert .84 < first.y < .88
    assert .892 < first.y + first.h < .96
    assert .036 < second.y < .07


@pytest.mark.parametrize("field", ["fault_description", "service_description"])
def test_value_on_wrapped_lines_uses_geometry(field):
    first = _row("Reported intermittent loss", .209, 4)
    second = _row("of fluid pressure at startup.", .23, 8)
    pages = {1: [*reversed(second), *_row("Subject", .18, 3), *reversed(first)]}

    excerpts = narrative_excerpts(pages, field, "Reported intermittent loss of fluid pressure at startup", "Subject")

    assert len(excerpts) == 1
    crop = excerpts[0].crop
    assert .18 < crop.y < .209
    assert crop.y + crop.h > .242


def test_unique_short_value_requires_local_heading():
    value = "Preventive maintenance"
    pages = {1: _row(value, .15, 1)}
    assert narrative_excerpts(pages, "service_description", value, "Service description") == []

    pages[1].extend(_row("Subject", .122, 0))
    assert len(narrative_excerpts(pages, "service_description", value, "Service description")) == 1


def test_short_partial_and_unrelated_heading_are_insufficient():
    pages = {
        1: [
            *_row("WORK PERFORMED / SOLUTION COMMENTS", .28, 1),
            *_row("Removed inlet valve for further examination.", .33, 2),
            *_row("Calibrated Tools", .39, 3),
        ],
    }

    for value in (
        "Work performed solution comments",
        "Calibrated Tools",
        "Removed inlet valve and installed an entirely new valve assembly",
    ):
        assert narrative_excerpts(pages, "work_performed", value, "Work performed") == []


def test_repeated_exact_passage_is_ambiguous():
    value = "Replaced the damaged pressure valve."
    pages = {1: _row(value, .3, 1), 2: _row(value, .3, 1)}

    assert narrative_excerpts(pages, "work_performed", value, "Work performed") == []


def test_matching_text_under_parts_heading_does_not_supply_work_evidence():
    value = "Main valve assembly pressure regulator"
    pages = {
        1: [
            *_row("WORK PERFORMED / SOLUTION COMMENTS", .88, 25),
        ],
        2: [*_row("PARTS USED", .07, 1), *_row(value, .09, 2)],
    }

    assert narrative_excerpts(pages, "work_performed", value, "Work performed") == []


def test_short_reworded_issue_needs_a_supporting_heading():
    words = _row("Air bubble in bleach line in ARIA III", .31, 2)
    value = "Air bubble in the bleach line of the ARIA III"
    assert not narrative_excerpts({1: words}, "fault_description", value, "Subject")
    pages = {1: [*_row("Subject", .29, 1), *words]}
    assert narrative_excerpts(pages, "fault_description", value, "Subject")[0].page == 1


def test_wrong_proposal_still_shows_a_unique_populated_subject():
    words = [*_row("Subject: Sample channel stopped", .3, 1), *_row("Description: No events detected", .32, 2)]
    hits = narrative_excerpts({1: words}, "fault_description", "Wrong extracted issue", "Subject")
    assert len(hits) == 1 and hits[0].crop.y < .3 < .32 < hits[0].crop.y + hits[0].crop.h
    assert not narrative_excerpts({1: words, 2: words}, "fault_description", "Wrong extracted issue", "Subject")
