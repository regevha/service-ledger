"""Rebuild the face-check test photos in this folder (sources and licences: LICENSES.md).

The faces are cut from two sample sheets of the SFHQ synthetic-face dataset (MIT licence, no real people).
Everything around them (wall, bench, instrument, monitor) is drawn here, so no other image is used.

    python tests/fixtures/photo_faces/build_fixtures.py SFHQ_sample_4x8.jpg SFHQ_variability_hair_color.jpg

Download the two sheets first from the SFHQ repository's `images/` folder (URLs in LICENSES.md).
The output is deterministic for the same input sheets.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent

# Tiles of the sample sheets, (left, top, right, bottom): the face images only, without their caption bands.
# SFHQ_sample_4x8.jpg, row 1, column 5 (part 2 image)
FRONTAL_TILE = (1836, 31, 2284, 479)
# SFHQ_sample_4x8.jpg, row 2, column 2 (part 2 image)
BACKGROUND_TILE = (467, 516, 915, 964)
# SFHQ_sample_4x8.jpg, row 3, column 7 (part 2 image)
SCREEN_TILE = (2749, 1001, 3197, 1449)
# SFHQ_variability_hair_color.jpg, row 1, tile 11 (turned head)
SIDE_TILE = (2821, 146, 3090, 415)


def scene(width: int, height: int, seed: int) -> Image.Image:
    """A plain lab corner: a wall, a bench and a grey instrument with panels, a blank display and cables."""
    rng = np.random.default_rng(seed)
    y = np.linspace(0, 1, height)[:, None]
    wall = np.stack([205 - 25 * y, 210 - 22 * y, 200 - 30 * y], axis=-1) * np.ones(
        (1, width, 1)
    )
    img = Image.fromarray(wall.astype(np.uint8), "RGB")
    d = ImageDraw.Draw(img)
    bench_top = int(height * 0.72)
    d.rectangle((0, bench_top, width, height), fill=(120, 112, 100))
    d.rectangle(
        (0, bench_top, width, bench_top + int(height * 0.02)), fill=(90, 84, 76)
    )
    # Instrument: a tall cabinet with panels, one blank display and a row of square buttons (no round pairs,
    # which can look like eyes to a detector).
    ix0, iy0 = int(width * 0.42), int(height * 0.22)
    ix1, iy1 = int(width * 0.80), bench_top + 4
    d.rectangle(
        (ix0, iy0, ix1, iy1), fill=(168, 172, 176), outline=(110, 112, 116), width=4
    )
    d.rectangle(
        (ix0 + 30, iy0 + 30, ix1 - 30, iy0 + int((iy1 - iy0) * 0.30)), fill=(40, 60, 70)
    )
    for i in range(6):
        bx = ix0 + 40 + i * int((ix1 - ix0 - 80) / 6)
        d.rectangle(
            (
                bx,
                iy0 + int((iy1 - iy0) * 0.42),
                bx + 24,
                iy0 + int((iy1 - iy0) * 0.42) + 18,
            ),
            fill=(70, 74, 80),
        )
    d.rectangle(
        (ix0 + 30, iy0 + int((iy1 - iy0) * 0.6), ix1 - 30, iy1 - 30),
        fill=(150, 154, 158),
        outline=(120, 122, 126),
        width=3,
    )
    d.line((ix1, iy0 + 80, width, iy0 + 160), fill=(30, 30, 30), width=6)
    d.line((ix1, iy0 + 120, width - 40, bench_top), fill=(200, 60, 40), width=5)
    # Shelf with boxes on the left.
    d.rectangle(
        (int(width * 0.04), int(height * 0.30), int(width * 0.36), int(height * 0.32)),
        fill=(140, 120, 95),
    )
    d.rectangle(
        (int(width * 0.06), int(height * 0.20), int(width * 0.14), int(height * 0.30)),
        fill=(60, 90, 140),
    )
    d.rectangle(
        (int(width * 0.16), int(height * 0.24), int(width * 0.27), int(height * 0.30)),
        fill=(210, 200, 170),
    )
    arr = np.asarray(img.filter(ImageFilter.GaussianBlur(1.2))).astype(np.int16)
    arr += rng.normal(0, 3, arr.shape).astype(np.int16)  # sensor noise
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def paste_soft(base: Image.Image, face: Image.Image, at: tuple[int, int]) -> None:
    """Paste `face` with a soft oval edge, so no hard square outline is left around it."""
    mask = Image.new("L", face.size, 0)
    ImageDraw.Draw(mask).ellipse(
        (face.width * 0.06, face.height * 0.02, face.width * 0.94, face.height * 1.1),
        fill=255,
    )
    base.paste(
        face, at, mask.filter(ImageFilter.GaussianBlur(max(2, face.width // 30)))
    )


def monitor(
    base: Image.Image, face: Image.Image, box: tuple[int, int, int, int]
) -> None:
    """A monitor on the bench showing `face` in a video window: bluish, flatter, with scan lines."""
    d = ImageDraw.Draw(base)
    x0, y0, x1, y1 = box
    d.rectangle((x0 - 18, y0 - 18, x1 + 18, y1 + 18), fill=(25, 25, 28))
    d.rectangle(
        ((x0 + x1) // 2 - 20, y1 + 18, (x0 + x1) // 2 + 20, y1 + 70), fill=(35, 35, 38)
    )
    d.rectangle(
        ((x0 + x1) // 2 - 90, y1 + 70, (x0 + x1) // 2 + 90, y1 + 82), fill=(35, 35, 38)
    )
    # The screen's own background around the video window, and a title bar with no text.
    d.rectangle(box, fill=(30, 40, 70))
    d.rectangle((x0 + 10, y0 + 10, x1 - 10, y0 + 30), fill=(60, 70, 110))
    win = (x0 + 20, y0 + 40, x1 - 20, y1 - 20)
    shown = face.resize((win[2] - win[0], win[3] - win[1]), Image.Resampling.LANCZOS)
    arr = np.asarray(shown).astype(np.float32)
    arr = arr * 0.75 + 30  # flatter contrast of a screen photographed from the side
    arr[..., 2] += 25  # bluish cast
    arr[::3, :, :] *= 0.85  # scan lines
    base.paste(Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB"), win[:2])


def main(sample_sheet: Path, hair_sheet: Path) -> None:
    sample = Image.open(sample_sheet).convert("RGB")
    hair = Image.open(hair_sheet).convert("RGB")

    frontal = scene(1200, 900, seed=1)
    paste_soft(
        frontal,
        sample.crop(FRONTAL_TILE).resize((760, 760), Image.Resampling.LANCZOS),
        (40, 140),
    )
    frontal.save(HERE / "frontal.jpg", quality=82)

    side = scene(1200, 900, seed=2)
    paste_soft(
        side,
        hair.crop(SIDE_TILE).resize((540, 540), Image.Resampling.LANCZOS),
        (60, 250),
    )
    side.save(HERE / "side.jpg", quality=82)

    small = scene(1600, 1200, seed=3)
    paste_soft(
        small,
        sample.crop(BACKGROUND_TILE).resize((34, 34), Image.Resampling.LANCZOS),
        (1385, 430),
    )
    small.save(HERE / "small_background.jpg", quality=82)

    screen = scene(1600, 1200, seed=4)
    monitor(screen, sample.crop(SCREEN_TILE), (120, 330, 520, 760))
    screen.save(HERE / "screen.jpg", quality=82)

    scene(1600, 1200, seed=5).save(HERE / "no_face.jpg", quality=82)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
