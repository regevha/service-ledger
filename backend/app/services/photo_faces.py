"""Server face check for report photos (AC-12, AC-14, AC-15, AC-16).

The browser blurs faces before a photo is uploaded; this is the backstop for a face it missed. Every photo
is checked here before its first write, and any face found is blurred in memory. Nothing is written to disk.

Detector: YuNet (OpenCV model zoo, `app/assets/face-detector/`) through `cv2.FaceDetectorYN`. It sees faces
of about 10 to 300 pixels, so one pass is not enough for a 2000 px photo:

* the whole photo, shrunk to a long side of 640 and of 320 px, finds the large and close faces;
* four overlapping tiles (2 x 2, each 60% of the width and height, so neighbours overlap by 20%) at full
  resolution find the small faces in the background that shrinking would lose.

Detection errs on the side of blurring: the score threshold is low on purpose, each box is grown by 40% on
every side to cover the whole head, and the pixels inside are replaced (coarse pixelation, then a strong
blur), so nothing can be recovered from the result. No detector finds every face (AC-16): the preview and
the manual blur in the browser make up for a miss.

If the detector cannot load or run, `FaceDetectorUnavailable` is raised and the caller refuses the upload.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageFilter

logger = logging.getLogger("app.services.photo_faces")

MODEL_DIR = Path(__file__).resolve().parent.parent / "assets" / "face-detector"
MODEL_PATH = MODEL_DIR / "face_detection_yunet_2023mar.onnx"

SCORE_THRESHOLD = 0.3  # low on purpose: a likely face is blurred even when the detector is unsure (AC-12)
NMS_THRESHOLD = 0.3  # the detector's own overlap suppression inside one pass
TOP_K = 5000  # candidates the detector keeps before suppression
BOX_GROWTH = 0.4  # each detected box grows by 40% of its width/height on every side (covers the head)
WHOLE_LONG_SIDES = (640, 320)  # long side of the whole-photo passes (never enlarged)
TILE_FRACTION = 0.6  # each of the 2 x 2 tiles covers 60% of the width and of the height
TILE_MAX_SIDE = 1280  # a larger tile (photos over ~2100 px) is shrunk to this long side
# A pass on an image smaller than this is skipped (nothing the detector could find there).
MIN_PASS_SIDE = 16
PIXEL_BLOCKS = 8  # the blurred box is pixelated to about 8 blocks across its long side


class FaceDetectorUnavailable(Exception):
    """The face detector could not load or run. The photo must not be stored."""


@dataclass(frozen=True)
class Box:
    """A box in image pixels: left, top, right, bottom (right and bottom exclusive)."""

    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def area(self) -> float:
        return max(0.0, self.x1 - self.x0) * max(0.0, self.y1 - self.y0)


# FaceDetectorYN keeps its input size as state: one detection at a time.
_lock = threading.Lock()
_detector: Any = None
_detector_path: Path | None = None


def _load_detector() -> Any:
    """The detector for MODEL_PATH, loaded once and reused. Call with _lock held."""
    global _detector, _detector_path
    if _detector is not None and _detector_path == MODEL_PATH:
        return _detector
    try:
        import cv2

        # Errors only: OpenCV 5 warns on every load that its new engine ignores targets.
        cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
        if not MODEL_PATH.is_file():
            raise FileNotFoundError(MODEL_PATH.name)
        detector = cv2.FaceDetectorYN.create(
            str(MODEL_PATH), "", (320, 320), SCORE_THRESHOLD, NMS_THRESHOLD, TOP_K
        )
    # ImportError, cv2.error, a missing or broken model file: all mean "cannot check".
    except Exception as e:
        logger.error("Face detector could not load: %s", type(e).__name__)
        raise FaceDetectorUnavailable("The face detector could not load.") from e
    _detector, _detector_path = detector, MODEL_PATH
    return detector


def _detect(bgr: Any, scale: float, offset_x: int = 0, offset_y: int = 0) -> list[Box]:
    """Faces in one BGR array, shrunk by `scale` (<= 1) before detection, as boxes in the coordinates of the
    original photo (`offset_*` is where this array starts in it). Call with _lock held."""
    import cv2

    h, w = bgr.shape[:2]
    if scale < 1.0:
        bgr = cv2.resize(
            bgr,
            (max(1, round(w * scale)), max(1, round(h * scale))),
            interpolation=cv2.INTER_AREA,
        )
    ph, pw = bgr.shape[:2]
    if pw < MIN_PASS_SIDE or ph < MIN_PASS_SIDE:
        return []
    detector = _load_detector()
    try:
        detector.setInputSize((pw, ph))
        _, faces = detector.detect(bgr)
    except Exception as e:  # cv2.error and anything else from the native code
        logger.error("Face detector failed on a photo: %s", type(e).__name__)
        raise FaceDetectorUnavailable("The face detector failed on this photo.") from e
    if faces is None:
        return []
    sx, sy = w / pw, h / ph
    return [
        Box(
            offset_x + float(f[0]) * sx,
            offset_y + float(f[1]) * sy,
            offset_x + (float(f[0]) + float(f[2])) * sx,
            offset_y + (float(f[1]) + float(f[3])) * sy,
        )
        for f in faces
    ]


def _whole_passes(bgr: Any) -> list[Box]:
    """The whole photo, shrunk to each of WHOLE_LONG_SIDES (finds large and close faces)."""
    h, w = bgr.shape[:2]
    boxes: list[Box] = []
    for side in WHOLE_LONG_SIDES:
        boxes += _detect(bgr, min(1.0, side / max(w, h)))
    return boxes


def tile_origins(width: int, height: int) -> list[tuple[int, int, int, int]]:
    """The four overlapping tiles as (left, top, width, height): 2 x 2, each TILE_FRACTION of the photo."""
    tw, th = math.ceil(width * TILE_FRACTION), math.ceil(height * TILE_FRACTION)
    return [(x, y, tw, th) for y in (0, height - th) for x in (0, width - tw)]


def _tile_passes(bgr: Any) -> list[Box]:
    """Four overlapping tiles at full resolution (finds small faces in the background)."""
    h, w = bgr.shape[:2]
    boxes: list[Box] = []
    for x, y, tw, th in tile_origins(w, h):
        boxes += _detect(
            bgr[y : y + th, x : x + tw], min(1.0, TILE_MAX_SIDE / max(tw, th)), x, y
        )
    return boxes


def _intersection(a: Box, b: Box) -> float:
    return max(0.0, min(a.x1, b.x1) - max(a.x0, b.x0)) * max(
        0.0, min(a.y1, b.y1) - max(a.y0, b.y0)
    )


def _grown(box: Box) -> Box:
    dx, dy = (box.x1 - box.x0) * BOX_GROWTH, (box.y1 - box.y0) * BOX_GROWTH
    return Box(box.x0 - dx, box.y0 - dy, box.x1 + dx, box.y1 + dy)


def _same_face(a: Box, b: Box) -> bool:
    """Two detections of one head: they overlap by a third of their union, or one lies mostly (half or more)
    inside the other's blur box. The second case catches the partial boxes a tile pass can return for a
    face far larger than the tile pass is meant for (a close-up)."""
    inter = _intersection(a, b)
    if inter > 0 and inter / (a.area + b.area - inter) >= 0.3:
        return True
    return _intersection(a, _grown(b)) >= 0.5 * max(1e-9, a.area) or _intersection(
        b, _grown(a)
    ) >= 0.5 * max(1e-9, b.area)


def merge_boxes(boxes: list[Box]) -> list[Box]:
    """Group the detections of one head (from different passes) and return, per head, the box covering its
    detections. Detections are compared with each other only, never with a merged box: a merged box is
    larger, and its grown box would swallow the next face, and so on across a crowded photo. Faces so close
    that a detection of one lies inside the other's blur box become one area; the blur covers both either way.
    """
    parent = list(range(len(boxes)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            if _same_face(boxes[i], boxes[j]):
                parent[root(i)] = root(j)
    groups: dict[int, list[Box]] = {}
    for i, box in enumerate(boxes):
        groups.setdefault(root(i), []).append(box)
    return [
        Box(
            min(b.x0 for b in group),
            min(b.y0 for b in group),
            max(b.x1 for b in group),
            max(b.y1 for b in group),
        )
        for group in groups.values()
    ]


def grow_box(box: Box, width: int, height: int) -> tuple[int, int, int, int]:
    """The blur box: `box` grown by BOX_GROWTH of its size on every side, rounded outwards, clipped to the
    image. Returns (left, top, right, bottom) in whole pixels."""
    g = _grown(box)
    return (
        max(0, math.floor(g.x0)),
        max(0, math.floor(g.y0)),
        min(width, math.ceil(g.x1)),
        min(height, math.ceil(g.y1)),
    )


def blur_region(image: Image.Image, region: tuple[int, int, int, int]) -> None:
    """Replace the pixels of `region` in `image` (in place): coarse pixelation, then a strong blur."""
    x0, y0, x1, y1 = region
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0:
        return
    block = max(4, math.ceil(max(w, h) / PIXEL_BLOCKS))
    patch = image.crop(region)
    coarse = patch.resize(
        (max(1, math.ceil(w / block)), max(1, math.ceil(h / block))),
        Image.Resampling.BOX,
    )
    patch = coarse.resize((w, h), Image.Resampling.NEAREST).filter(
        ImageFilter.GaussianBlur(radius=block)
    )
    image.paste(patch, (x0, y0))


def find_faces(rgb: Image.Image) -> list[Box]:
    """Every face found in the photo (whole-photo passes and tiles, merged), as detected boxes."""
    import numpy as np

    image = rgb if rgb.mode == "RGB" else rgb.convert("RGB")
    bgr = np.ascontiguousarray(np.asarray(image)[:, :, ::-1])
    with _lock:
        _load_detector()
        boxes = _whole_passes(bgr) + _tile_passes(bgr)
    return merge_boxes(boxes)


def detect_and_blur(rgb: Image.Image) -> tuple[Image.Image, int]:
    """The photo with every face found blurred, and the number of faces blurred. In memory only.

    The number counts blurred areas: one per face, except that faces touching each other share one area.

    `rgb` is the photo as it will be stored (EXIF orientation already applied). When no face is found the
    photo itself is returned untouched (converted to RGB if it was not); otherwise a blurred copy.
    Raises FaceDetectorUnavailable when the detector cannot load or run: the caller must not store the photo.
    """
    started = time.monotonic()
    image = rgb if rgb.mode == "RGB" else rgb.convert("RGB")
    faces = find_faces(image)
    if faces:
        image = image.copy()
        for face in faces:
            blur_region(image, grow_box(face, image.width, image.height))
    logger.info(
        "Face check: %d face(s) blurred in a %dx%d photo in %.2fs",
        len(faces),
        image.width,
        image.height,
        time.monotonic() - started,
    )
    return image, len(faces)
