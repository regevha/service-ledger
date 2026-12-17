from datetime import date
from pathlib import Path
from types import SimpleNamespace

from app import models
from app.routers import attachments
from app.schemas import FieldLocationOut, RectOut
from app.services import source_excerpts
from app.services.field_locator import FieldToLocate, Located
from app.services.page_text import WordBox


def test_label_crop_does_not_move_precise_value_to_label():
    wanted = [FieldToLocate("subject", "Subject", "wrong row")]
    pos = FieldLocationOut(
        page=1, rects=[RectOut(x=.7, y=.4, w=.15, h=.02)], source="text", matches=1, ambiguous=False,
    )
    located = Located(True, 1, pages={1: [WordBox("Subject", .1, .2, .075, .01, 1)]})
    excerpt = source_excerpts.build_excerpts(Path(), located, wanted, {"subject": pos})["subject"]
    assert excerpt.kind == "label"
    assert excerpt.crop.y < .2 and excerpt.crop.y + excerpt.crop.h < .4
    assert pos.rects[0].y == .4


def test_reversed_hebrew_label_keeps_distant_same_row_value():
    wanted = [FieldToLocate("labor_hours", "labor_hours", "08:00")]
    pos = FieldLocationOut(
        page=1, rects=[RectOut(x=.1, y=.74, w=.03, h=.01)], source="text", matches=1, ambiguous=False,
    )
    located = Located(True, 1, pages={1: [
        WordBox("עבודה", .65, .74, .04, .01, 1),
        WordBox("שעות", .70, .74, .04, .01, 1),
    ]})
    crop = source_excerpts.build_excerpts(Path(), located, wanted, {"labor_hours": pos})["labor_hours"].crop
    assert crop.x <= .1
    assert crop.x + crop.w >= .74


def test_matching_hours_rows_are_shown_together():
    words = [
        WordBox("LABOR", .08, .33, .08, .01, 1),
        WordBox("Hours", .72, .38, .08, .01, 2),
        WordBox("TRAVEL", .08, .45, .08, .01, 3),
        WordBox("Hours", .72, .49, .08, .01, 4),
    ]
    wanted = [FieldToLocate("hours", "Hours", "1")]
    located = Located(True, 1, pages={1: words})
    view = source_excerpts.build_excerpts(Path(), located, wanted, {})["hours"]
    assert view.kind == "comparison"
    assert view.crop.y < .33 and view.crop.y + view.crop.h > .53
    assert len(view.pairs) == 2
    for pair, y in zip(view.pairs, (.38, .49)):
        assert pair.title.y < pair.cell.y < y
        assert pair.cell.x < .72 < pair.cell.x + pair.cell.w


def test_repeated_labels_across_pages_override_unique_value():
    word = WordBox("Hours", .72, .38, .08, .01, 1)
    wanted = [FieldToLocate("hours", "Hours", "1")]
    pos = FieldLocationOut(
        page=1, rects=[RectOut(x=.72, y=.42, w=.02, h=.01)], source="text", matches=1, ambiguous=False,
    )
    located = Located(True, 2, pages={1: [word], 2: [word]})
    assert source_excerpts.build_excerpts(Path(), located, wanted, {"hours": pos}) == {}


def test_ocr_uses_labels_or_unique_long_values_only(monkeypatch):
    words = [
        WordBox("Subject", .6, .3, .08, .01, 1),
        WordBox("14.03.2026", .2, .5, .18, .01, 2),
        WordBox("00123", .2, .6, .12, .01, 3),
        WordBox("00123", .2, .7, .12, .01, 4),
        WordBox("5", .2, .8, .03, .01, 5),
    ]
    monkeypatch.setattr(source_excerpts, "_scan_words", lambda *_: {1: words})
    wanted = [
        FieldToLocate("subject", "Subject", "incorrect"),
        FieldToLocate("date", "Service date", "2026-03-14"),
        FieldToLocate("id", "Identifier", "00123"),
        FieldToLocate("units", "Units", 5),
    ]
    excerpts = source_excerpts.build_excerpts(Path(), Located(False, 1), wanted, {})
    assert {name: view.kind for name, view in excerpts.items()} == {"subject": "ocr", "date": "ocr"}
    crop = excerpts["subject"].crop
    assert crop.x < .3 and crop.x + crop.w >= .68


def test_ocr_is_skipped_when_there_is_an_attachment_specific_position(monkeypatch):
    def unexpected_scan(*_):
        raise AssertionError("OCR should not run when every field has a position")

    monkeypatch.setattr(source_excerpts, "_scan_words", unexpected_scan)
    wanted = [FieldToLocate("id", "Identifier", "00123")]
    box = RectOut(x=.1, y=.2, w=.08, h=.015)
    for source in ("model", "template"):
        pos = FieldLocationOut(page=1, rects=[box], source=source, matches=1, ambiguous=False)
        excerpts = source_excerpts.build_excerpts(Path(), Located(False, 1), wanted, {"id": pos})
        assert excerpts["id"].kind == source


def test_hours_use_printed_heading_even_with_swapped_order_and_identical_proposals():
    words = []
    for title, y in (("TRAVEL", .38), ("LABOR", .49)):
        words.append(WordBox(title, .08, y - .05, .08, .01, 1))
        for i, token in enumerate(("Total", "rounded", "hours")):
            words.append(WordBox(token, .65 + .07 * i, y, .06, .01, 2))
    wanted = [FieldToLocate(name, name, 1) for name in ("labor_hours", "travel_hours")]
    located = Located(True, 1, pages={1: words})
    views = source_excerpts.build_excerpts(Path(), located, wanted, {})
    for key, y in (("travel_hours", .38), ("labor_hours", .49)):
        view = views[key]
        assert view.kind == "label"
        assert len(view.pairs) == 1
        assert view.pairs[0].cell.y < y < view.pairs[0].cell.y + view.pairs[0].cell.h
        assert view.crop.y < y - .05 and view.crop.y + view.crop.h > y + .025
    assert source_excerpts.build_excerpts(Path(), Located(True, 1, pages={1: words[4:]}), wanted, {}) == {}


def test_translation_excerpt_uses_original_headings_and_skips_qc_page():
    # The PDF text layer stores both the Hebrew letters and the label word order visually.
    heading = [WordBox("הלקתה", .65, .32, .05, .01, 1), WordBox("רואית", .71, .32, .05, .01, 1)]
    date_word = WordBox("15/3/26", .16, .25, .09, .015, 2)
    wrong_date = WordBox("03/15/2026", .16, .55, .1, .015, 3)
    located = Located(True, 3, pages={1: [*heading, date_word, wrong_date], 2: heading, 3: []})
    wanted = [
        FieldToLocate("fault_description", "Fault description", "Low liquid pressure"),
        FieldToLocate("report_date", "Service date", "2026-03-15"),
    ]
    excerpts = source_excerpts.build_translation_excerpts(
        Path(), located, wanted, [{"page": 2}, {"page": 3}], image=False,
    )
    fault = excerpts["fault_description"]
    assert fault.kind == "label" and fault.page == 1
    assert fault.crop.y < .32 < fault.crop.y + fault.crop.h
    date_excerpt = excerpts["report_date"]
    assert date_excerpt.kind == "value" and date_excerpt.page == 1
    assert date_excerpt.crop.y < .25 < date_excerpt.crop.y + date_excerpt.crop.h < .55


def test_translation_excerpt_omits_repeated_labels_and_uncorroborated_fields():
    words = [
        WordBox("Subject", .65, .32, .05, .01, 1),
        WordBox("תיאור", .72, .46, .04, .01, 1),
        WordBox("התקלה", .65, .46, .06, .01, 1),
        WordBox("12345", .2, .32, .04, .01, 1),
        WordBox("2", .2, .46, .02, .01, 2),
        WordBox("4.234", .2, .61, .04, .01, 3),
    ]
    wanted = [
        FieldToLocate("fault_description", "Fault description", "12345"),
        FieldToLocate("labor_hours", "Labor hours", 2),
        FieldToLocate("measurement", "Measurement", 4.234),
        FieldToLocate("work_performed", "Work performed", "Replaced part"),
    ]
    located = Located(True, 1, pages={1: words})
    assert source_excerpts.build_translation_excerpts(Path(), located, wanted, [], image=False) == {}


def test_translation_excerpt_keeps_wrapped_text_and_excludes_the_next_heading():
    words = [
        WordBox("Subject:", .19, .30, .07, .012, 1),
        WordBox("Pressure", .27, .30, .07, .012, 1),
        WordBox("Dropped", .19, .325, .06, .012, 2),
        WordBox("Cause:", .19, .35, .05, .012, 3),
        WordBox("Blockage", .25, .35, .05, .012, 3),
        WordBox("Service", .19, .40, .06, .012, 4),
        WordBox("date:", .26, .40, .04, .012, 4),
        WordBox("15/3/26", .35, .40, .09, .012, 4),
        WordBox("Machine:", .19, .429, .07, .012, 5),
    ]
    wanted = [FieldToLocate("fault_description", "Fault description", None), FieldToLocate("report_date", "Service date", None)]
    excerpts = source_excerpts.build_translation_excerpts(Path(), Located(True, 1, pages={1: words}), wanted, [], image=False)
    narrative = excerpts["fault_description"].crop
    assert .14 < narrative.x < .19 and .34 < narrative.x + narrative.w < .45
    assert narrative.y < .30 and .337 < narrative.y + narrative.h < .35
    date_crop = excerpts["report_date"].crop
    assert date_crop.x < .19 and date_crop.x + date_crop.w > .44
    assert .362 < date_crop.y < .40 and .412 < date_crop.y + date_crop.h < .429


def test_translation_excerpt_requires_all_included_pages_to_be_inspected(monkeypatch):
    word = WordBox("Subject", .65, .32, .05, .01, 1)
    wanted = [FieldToLocate("fault_description", "Fault description", None)]
    monkeypatch.setattr(source_excerpts, "_scan_original_words", lambda *_: {})
    for pages in ({1: [word]}, {1: [word], 2: []}):
        located = Located(True, 2, pages=pages)
        assert source_excerpts.build_translation_excerpts(Path(), located, wanted, [], image=False) == {}


def test_translated_photo_endpoint_uses_original_image_and_reports_missing_crops(monkeypatch, tmp_path):
    path = tmp_path / "original.jpg"
    report = SimpleNamespace(
        applied_template=SimpleNamespace(field_schema={"fields": [{"name": "work_performed"}, {"name": "fault_description"}]}),
        original_fields={"work_performed": "Replaced part", "fault_description": "Low pressure"},
        extracted_fields={"work_performed": "Replaced part", "fault_description": "Manual correction"},
        report_date=date(2026, 3, 15),
    )
    translated = SimpleNamespace(status=models.TranslationStatus.accepted, ignored_pages=[])
    attachment = SimpleNamespace(file_type="image/jpeg", report=report, translations=[translated])
    monkeypatch.setattr(attachments, "_stored_scan", lambda *_: (attachment, path))

    def read_original(actual_path, pages, *, image):
        assert actual_path == path and pages == [1] and image
        return {1: [WordBox("עבודה", .74, .32, .04, .01, 1), WordBox("שבוצעה", .67, .32, .05, .01, 1)]}

    monkeypatch.setattr(source_excerpts, "_scan_original_words", read_original)
    result = attachments.get_attachment_field_locations(None, None)
    assert result.page_count == 1 and result.fields == {} and not result.has_text
    assert set(result.excerpts) == {"work_performed"}
    assert result.excerpts["work_performed"].kind == "ocr"

    monkeypatch.setattr(source_excerpts, "_scan_original_words", lambda *args, **kwargs: {})
    result = attachments.get_attachment_field_locations(None, None)
    assert result.model_dump(exclude_unset=True)["excerpts"] == {}


def test_unsupported_ocr_leaves_only_existing_evidence(monkeypatch, tmp_path):
    monkeypatch.setattr(source_excerpts.sys, "platform", "linux")
    wanted = [FieldToLocate("id", "Identifier", "00123"), FieldToLocate("subject", "Subject", "Repair")]
    pos = FieldLocationOut(
        page=1, rects=[RectOut(x=.1, y=.2, w=.08, h=.015)], source="model", matches=1, ambiguous=False,
    )
    path = tmp_path / "unused"
    located = Located(False, 1)
    excerpts = source_excerpts.build_excerpts(path, located, wanted, {"id": pos})
    assert set(excerpts) == {"id"}
    assert excerpts["id"].kind == "model"
    assert source_excerpts.build_translation_excerpts(path, located, wanted, [], image=True) == {}


def test_review_excerpt_includes_both_parts_of_a_split_paragraph():
    located = Located(True, 2, pages={
        1: [WordBox("Work performed", .1, .82, .2, .01, 1),
            WordBox("Replaced the damaged pressure valve", .1, .88, .35, .01, 2)],
        2: [WordBox("and confirmed the replacement held pressure.", .1, .07, .38, .01, 1)],
    })
    wanted = [FieldToLocate("work_performed", "Work performed",
                            "Replaced the damaged pressure valve and confirmed the replacement held pressure.")]
    view = source_excerpts.build_excerpts(Path(), located, wanted, {})["work_performed"]
    assert view.page == 1 and view.crop.y > .82
    assert [part.page for part in view.continuation] == [2]
    assert view.continuation[0].crop.y < .07


def test_time_sheet_columns_preserve_date_and_last_travel_row():
    words = []
    for i, (title, y, rows) in enumerate([("LABOR", .32, 1), ("TRAVEL", .44, 2)]):
        words.extend([
            WordBox(title, .08, y, .07, .01, i * 5),
            WordBox("Start", .08, y + .045, .035, .01, i * 5 + 1),
            WordBox("Date", .12, y + .045, .03, .01, i * 5 + 1),
            WordBox("Total rounded hours", .72, y + .045, .16, .01, i * 5 + 1),
        ])
        for row in range(rows):
            words.extend([
                WordBox("18/04/2021", .08, y + .07 + row * .027, .09, .01, i * 5 + row + 2),
                WordBox("1", .72, y + .07 + row * .027, .01, .01, i * 5 + row + 2),
            ])
    wanted = [FieldToLocate("report_date", "Service date", "2021-04-18"),
              FieldToLocate("labor_hours", "labor_hours", 1),
              FieldToLocate("travel_hours", "travel_hours", 2)]
    views = source_excerpts.build_excerpts(Path(), Located(True, 1, pages={1: words}), wanted, {})
    assert [views[item.name].kind for item in wanted] == ["timesheet"] * 3
    pair = views["travel_hours"].pairs[0]
    assert pair.title.y == pair.cell.y and pair.title.h == pair.cell.h
    assert pair.title.x < .08 and pair.cell.x < .72
    assert pair.cell.y + pair.cell.h >= .547
