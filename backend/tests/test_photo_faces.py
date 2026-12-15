"""Server face check (SL-161): every face in the test photos is blurred, nothing else changes (AC-12, AC-14,
AC-15). The photos are synthetic faces in drawn scenes; sources and licences in fixtures/photo_faces/LICENSES.md."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app.services import photo_faces as pf
from app.services.photo_faces import Box, FaceDetectorUnavailable, detect_and_blur

FIXTURES = Path(__file__).parent / "fixtures" / "photo_faces"
FACE_PHOTOS = ["frontal.jpg", "side.jpg", "small_background.jpg", "screen.jpg"]


def _photo(name: str) -> Image.Image:
    with Image.open(FIXTURES / name) as im:
        return im.convert("RGB")


def _bgr(image: Image.Image) -> np.ndarray:
    return np.ascontiguousarray(np.asarray(image)[:, :, ::-1])


def _blur_mask(
    image: Image.Image,
) -> tuple[np.ndarray, list[tuple[int, int, int, int]]]:
    regions = [pf.grow_box(b, image.width, image.height) for b in pf.find_faces(image)]
    mask = np.zeros((image.height, image.width), dtype=bool)
    for x0, y0, x1, y1 in regions:
        mask[y0:y1, x0:x1] = True
    return mask, regions


@pytest.mark.parametrize("name", FACE_PHOTOS)
def test_every_test_face_is_found_and_blurred(name: str) -> None:
    photo = _photo(name)
    mask, regions = _blur_mask(photo)
    blurred, count = detect_and_blur(photo)

    assert count >= 1
    assert len(regions) == count
    before, after = np.asarray(photo).astype(int), np.asarray(blurred).astype(int)
    # Outside the blur boxes nothing changed; inside, the pixels were replaced.
    assert np.array_equal(before[~mask], after[~mask])
    for x0, y0, x1, y1 in regions:
        inside_before, inside_after = before[y0:y1, x0:x1], after[y0:y1, x0:x1]
        assert np.abs(inside_before - inside_after).mean() > 3
        # Pixelated then blurred: almost no detail is left (neighbouring pixels nearly equal).
        assert (
            np.abs(np.diff(inside_after, axis=1)).mean()
            < np.abs(np.diff(inside_before, axis=1)).mean() / 2
        )
    # The input photo itself is not modified.
    assert np.array_equal(np.asarray(_photo(name)), np.asarray(photo))


@pytest.mark.parametrize("name", FACE_PHOTOS)
def test_no_face_is_found_again_in_the_blurred_photo(name: str) -> None:
    blurred, _ = detect_and_blur(_photo(name))
    assert pf.find_faces(blurred) == []


def test_photo_without_a_face_is_untouched() -> None:
    photo = _photo("no_face.jpg")
    out, count = detect_and_blur(photo)
    assert count == 0
    assert out is photo


def test_tiles_find_the_small_face_that_the_whole_photo_pass_misses() -> None:
    bgr = _bgr(_photo("small_background.jpg"))
    with pf._lock:
        whole = pf._whole_passes(bgr)
        tiles = pf._tile_passes(bgr)
    assert whole == []
    assert len(pf.merge_boxes(tiles)) == 1
    face = tiles[0]
    assert face.x1 - face.x0 < 40  # a face of a few dozen pixels in a 1600 px photo


def test_whole_photo_pass_finds_the_face_on_the_screen() -> None:
    bgr = _bgr(_photo("screen.jpg"))
    with pf._lock:
        whole = pf._whole_passes(bgr)
    assert len(pf.merge_boxes(whole)) == 1


def test_two_faces_in_one_photo_are_two() -> None:
    left, right = _photo("frontal.jpg"), _photo("side.jpg")
    both = Image.new(
        "RGB",
        (left.width + right.width, max(left.height, right.height)),
        (200, 200, 200),
    )
    both.paste(left, (0, 0))
    both.paste(right, (left.width, 0))
    blurred, count = detect_and_blur(both)
    assert count == 2
    assert pf.find_faces(blurred) == []


def test_close_up_at_full_size_is_one_face_and_fully_blurred() -> None:
    # The face is about 700 px wide here.
    close_up = _photo("frontal.jpg").resize((2000, 1500), Image.Resampling.LANCZOS)
    blurred, count = detect_and_blur(close_up)
    assert count == 1
    assert pf.find_faces(blurred) == []


def test_non_rgb_photo_is_converted() -> None:
    rgba = _photo("side.jpg").convert("RGBA")
    out, count = detect_and_blur(rgba)
    assert out.mode == "RGB"
    assert count == 1
    grey, count = detect_and_blur(Image.new("L", (400, 300), 128))
    assert grey.mode == "RGB"
    assert count == 0


def test_tiny_image_is_checked_without_error() -> None:
    out, count = detect_and_blur(Image.new("RGB", (12, 12), (200, 180, 160)))
    assert count == 0
    assert out.size == (12, 12)


def test_box_grows_by_40_percent_on_every_side() -> None:
    assert pf.grow_box(Box(100, 200, 200, 300), 1000, 1000) == (60, 160, 240, 340)


def test_grown_box_is_clipped_to_the_image() -> None:
    assert pf.grow_box(Box(5, 10, 105, 110), 120, 130) == (0, 0, 120, 130)
    # Rounded outwards.
    assert pf.grow_box(Box(10.5, 20.5, 20.2, 30.2), 1000, 1000) == (6, 16, 25, 35)


def test_overlapping_detections_merge_into_one_face() -> None:
    a, b = Box(0, 0, 100, 100), Box(10, 10, 110, 110)  # one face seen by two passes
    inner = Box(20, 20, 60, 60)  # a smaller box inside a larger one
    far = Box(500, 500, 550, 550)
    merged = pf.merge_boxes([a, far, b, inner])
    assert sorted(merged, key=lambda m: m.x0) == [Box(0, 0, 110, 110), far]
    # Two faces side by side, a face's width apart, stay two.
    assert pf.merge_boxes([Box(0, 0, 100, 100), Box(200, 0, 300, 100)]) == [
        Box(0, 0, 100, 100),
        Box(200, 0, 300, 100),
    ]
    # A partial box mostly inside a face's blur box (a tile pass on a close-up) joins that face.
    assert pf.merge_boxes([Box(0, 100, 100, 200), Box(10, 50, 90, 140)]) == [
        Box(0, 50, 100, 200)
    ]


def test_merging_does_not_spread_from_face_to_face() -> None:
    # Two detections of one face, and a small face nearby that matches neither detection. Comparing it
    # with the merged (larger) box would join it, and in a crowded photo join face after face.
    one_face = [Box(0, 0, 100, 100), Box(50, 0, 150, 100)]
    nearby = Box(180, 20, 230, 70)
    assert pf.merge_boxes([*one_face, nearby]) == [Box(0, 0, 150, 100), nearby]


def test_four_tiles_overlap_and_cover_the_photo() -> None:
    tiles = pf.tile_origins(2000, 1500)
    assert tiles == [
        (0, 0, 1200, 900),
        (800, 0, 1200, 900),
        (0, 600, 1200, 900),
        (800, 600, 1200, 900),
    ]
    covered = np.zeros((1500, 2000), dtype=bool)
    for x, y, w, h in tiles:
        covered[y : y + h, x : x + w] = True
    assert covered.all()


def test_blur_of_an_empty_region_changes_nothing() -> None:
    image = Image.new("RGB", (50, 50), (10, 20, 30))
    pf.blur_region(image, (20, 20, 20, 40))
    assert image.getpixel((20, 20)) == (10, 20, 30)


def test_unloadable_model_raises(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    broken = tmp_path / "broken.onnx"
    broken.write_bytes(b"not a model")
    monkeypatch.setattr(pf, "MODEL_PATH", broken)
    with pytest.raises(FaceDetectorUnavailable):
        detect_and_blur(_photo("frontal.jpg"))
    monkeypatch.setattr(pf, "MODEL_PATH", tmp_path / "missing.onnx")
    with pytest.raises(FaceDetectorUnavailable):
        detect_and_blur(_photo("frontal.jpg"))


def test_missing_opencv_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pf, "_detector", None)
    monkeypatch.setitem(sys.modules, "cv2", None)  # import cv2 now raises ImportError
    with pytest.raises(FaceDetectorUnavailable):
        pf._load_detector()


def test_detector_error_while_running_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    class Failing:
        def setInputSize(self, size: tuple[int, int]) -> None:  # noqa: N802 (OpenCV's name)
            pass

        def detect(self, image: np.ndarray) -> None:
            raise RuntimeError("native failure")

    monkeypatch.setattr(pf, "_load_detector", lambda: Failing())
    with pytest.raises(FaceDetectorUnavailable):
        detect_and_blur(_photo("frontal.jpg"))


def test_detector_uses_the_low_score_threshold_and_box_growth() -> None:
    # AC-12: a likely face is blurred even when the detector is unsure, so the threshold stays at 0.3.
    assert pf.SCORE_THRESHOLD == pytest.approx(0.3)
    assert pf.BOX_GROWTH == pytest.approx(0.4)
    with pf._lock:
        assert pf._load_detector().getScoreThreshold() == pytest.approx(0.3, abs=1e-6)


def test_model_is_loaded_once_and_reused() -> None:
    with pf._lock:
        first = pf._load_detector()
        assert pf._load_detector() is first


def test_model_file_is_the_one_the_browser_uses() -> None:
    # The browser detector (SL-162) serves the same YuNet file, so both checks agree. A new model file
    # must change both sides and this hash together.
    digest = hashlib.sha256(pf.MODEL_PATH.read_bytes()).hexdigest()
    assert digest == "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
    # The browser's own copy, served from frontend/public/, must be the same file (test review suggestion 7).
    browser_copy = Path(__file__).resolve().parents[2] / "frontend" / "public" / "face-detector" / pf.MODEL_PATH.name
    assert hashlib.sha256(browser_copy.read_bytes()).hexdigest() == digest
    assert (pf.MODEL_DIR / "LICENSE").read_text().startswith("MIT License")
