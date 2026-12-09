"""The helpers that keep the uploader's file name apart from the stored name
(services/attachment_names.py), and the migration that backfills the column."""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import attachment_names as names


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("scan.pdf", "scan.pdf"),
        ("Scans/2024/report.pdf", "report.pdf"),
        ("..\\..\\etc\\evil.pdf", "evil.pdf"),  # a Windows path from an old browser
        ("C:\\Users\\x\\scan.pdf", "scan.pdf"),
        ("/abs/path/x.pdf", "x.pdf"),
        ("  padded.pdf  ", "padded.pdf"),
        ("דוח.pdf", "דוח.pdf"),
        ("", "upload.pdf"),
        (None, "upload.pdf"),
        (".", "upload.pdf"),
        ("..", "upload.pdf"),
        ("a/", "a"),  # pathlib drops a trailing slash
        ("a\x00b\x1fc\u202ed.pdf", "abcd.pdf"),  # control and bidi override characters
    ],
)
def test_clean_original_filename(raw, expected):
    assert names.clean_original_filename(raw, "application/pdf") == expected


def test_an_unusable_name_keeps_the_extension_of_the_detected_type():
    assert names.clean_original_filename("", "image/jpeg") == "upload.jpg"


def test_a_long_name_is_shortened_but_keeps_its_extension():
    result = names.clean_original_filename("x" * 500 + ".pdf", "application/pdf")
    assert len(result) == names.MAX_NAME_CHARS and result.endswith(".pdf")


def test_the_left_to_right_and_right_to_left_marks_survive():
    assert names.clean_original_filename("דוח\u200f.pdf", "application/pdf") == "דוח\u200f.pdf"


def test_the_stored_name_is_ascii_and_has_the_detected_extension():
    stored = names.stored_filename("application/pdf")
    assert stored.isascii() and stored.endswith(".pdf") and stored != names.stored_filename("application/pdf")


def test_legacy_names_lose_only_the_uuid_prefix():
    prefix = "0b1c2d3e-1111-4222-8333-444455556666"
    assert names.legacy_original_name(f"/data/attachments/r/{prefix}_שירות_1.pdf") == "שירות_1.pdf"
    assert names.legacy_original_name(f"{prefix}_a_b.pdf") == "a_b.pdf"  # later underscores stay
    assert names.legacy_original_name("/storage/x/scan_A47291.pdf") == "scan_A47291.pdf"  # no uuid prefix, nothing stripped


def test_source_name_prefers_the_column_and_falls_back_to_the_path():
    assert names.source_name(SimpleNamespace(original_filename="mine.pdf", file_path="/d/x.pdf")) == "mine.pdf"
    assert names.source_name(SimpleNamespace(original_filename=None, file_path="/d/scan_B.pdf")) == "scan_B.pdf"
    assert names.source_name(SimpleNamespace(file_path="/d/scan_C.pdf")) == "scan_C.pdf"  # an object without the attribute


def test_the_migrations_backfill_gives_the_same_name_as_the_helper():
    path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0012_attachment_filename.py"
    spec = importlib.util.spec_from_file_location("migration_0010", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    prefix = "0b1c2d3e-1111-4222-8333-444455556666"
    for file_path in (f"/data/attachments/r/{prefix}_שירות_1.pdf", "/storage/x/scan_A47291.pdf", f"C:\\x\\{prefix}_a.pdf"):
        assert migration._original_name(file_path) == names.legacy_original_name(file_path)


# --- SL-134: edge cases of the cleaned original name ---------------------------------------------------------------

def test_a_name_that_is_only_spaces_or_control_characters_becomes_the_default():
    assert names.clean_original_filename("   ", "application/pdf") == "upload.pdf"
    assert names.clean_original_filename("\x00\x1f‮", "application/pdf") == "upload.pdf"
    assert names.clean_original_filename("‮", "image/png") == "upload.png"
    assert names.clean_original_filename("", "application/x-unknown") == "upload"  # no known extension


def test_every_bidi_override_embedding_and_isolate_character_is_removed():
    bidi = "‪‫‬‭‮⁦⁧⁨⁩"
    assert names.clean_original_filename(f"report{bidi}fdp.exe", "application/pdf") == "reportfdp.exe"
    assert names.clean_original_filename("a‎b‏c.pdf", "application/pdf") == "a‎b‏c.pdf"  # marks stay
    assert names.clean_original_filename("a\x7fb\x9fc.pdf", "application/pdf") == "abc.pdf"  # DEL and C1 controls


def test_a_hebrew_name_is_stored_in_nfc_form():
    decomposed = "école.pdf"  # e + combining acute
    assert names.clean_original_filename(decomposed, "application/pdf") == "école.pdf"
    hebrew_decomposed = "שׁלום.pdf"  # shin + shin dot, written separately
    cleaned = names.clean_original_filename(hebrew_decomposed, "application/pdf")
    import unicodedata
    assert cleaned == unicodedata.normalize("NFC", hebrew_decomposed) and cleaned.endswith(".pdf")
    assert names.clean_original_filename("דוח שירות.pdf", "application/pdf") == "דוח שירות.pdf"


def test_an_over_long_hebrew_name_is_cut_by_characters_not_bytes():
    result = names.clean_original_filename("א" * 300 + ".pdf", "application/pdf")
    assert len(result) == names.MAX_NAME_CHARS and result.endswith(".pdf") and result.startswith("א")


def test_a_long_extension_is_cut_with_the_name_instead_of_kept():
    long_suffix = "." + "e" * 20  # longer than 16 characters: not treated as an extension worth keeping
    result = names.clean_original_filename("x" * 300 + long_suffix, "application/pdf")
    assert len(result) == names.MAX_NAME_CHARS and "." not in result
    kept = names.clean_original_filename("x" * 300 + "." + "e" * 15, "application/pdf")
    assert len(kept) == names.MAX_NAME_CHARS and kept.endswith("." + "e" * 15)


def test_a_name_of_exactly_the_limit_is_untouched():
    exact = "y" * (names.MAX_NAME_CHARS - 4) + ".pdf"
    assert names.clean_original_filename(exact, "application/pdf") == exact
    assert len(names.clean_original_filename(exact + "x", "application/pdf")) == names.MAX_NAME_CHARS


def test_source_name_prefers_the_stored_column_and_falls_back_to_the_path():
    prefix = "0b1c2d3e-1111-4222-8333-444455556666"
    assert names.source_name(SimpleNamespace(original_filename="kept.pdf", file_path="/x/y.pdf")) == "kept.pdf"
    assert names.source_name(SimpleNamespace(original_filename=None, file_path=f"/x/{prefix}_old.pdf")) == "old.pdf"
    assert names.source_name(SimpleNamespace(file_path="/x/plain.pdf")) == "plain.pdf"
    assert names.extension_for("text/html") == ".html" and names.extension_for("unknown/type") == ""
