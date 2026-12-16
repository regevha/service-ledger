"""Adds a few drawn photos to the demo reports of `seed_demo_reports`, so the photo strip of a fresh dev
database has something to show (AC-32, R-11).

The pictures are drawn here with Pillow: a fluid line with a quick connector, an instrument screen with an
invented error code, a blank sample tube and a circuit board. They show no people, no faces, and no label with a
name, a sample ID or a serial number; the only text is the invented error screen. No real photo is ever
committed (docs/features/report-photos/PRODUCT.md, "Public repository").

Each picture goes through `report_photos.add_photo`, the same pipeline as a real upload: type and size checks,
metadata removal, the face check, re-encoding and a thumbnail, files under `<storage root>/<report id>/photos/`.
The pictures are drawn so the face check finds nothing (`server_blurred` stays false; the tests check it).

Run it by hand against your own dev database, after the report seed (it adds photos only to reports that seed
made, found the way that seed finds them again: `seed_demo_reports.find_demo_report`):

    python -m app.seed_instruments
    python -m app.seed_templates
    python -m app.seed_demo_reports
    python -m app.seed_demo_photos

Not wired into any startup hook, for the same reason as `seed_demo_reports`: the test and e2e databases assert
on exact counts. Idempotent: a photo is matched by its caption on its report, so a second run adds nothing. A
photo the 10-photo or 10 MB per-report limit refuses is skipped and reported, never forced in. A finalized demo
report is put back to in_review for each photo and finalized again with its original time (`_open_for_photos`).
"""
from __future__ import annotations

import io
import math
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models, seed_demo_reports
from app.config import get_settings
from app.db import SessionLocal
from app.services.report_photos import (
    PhotoLimitError,
    PhotoTotalTooLargeError,
    add_photo,
    set_caption,
)

WIDTH, HEIGHT = 1600, 1200


def _canvas(top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    """A vertical gradient background, like a bench or a wall under even light."""
    image = Image.new("RGB", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(image)
    for y in range(HEIGHT):
        t = y / (HEIGHT - 1)
        draw.line([(0, y), (WIDTH, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    return image


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    return ImageFont.load_default(size=size)


def draw_fluid_line() -> Image.Image:
    """Two lengths of clear tubing joined by a quick connector with a hairline crack, on a grey panel."""
    image = _canvas((196, 200, 204), (150, 156, 162))
    draw = ImageDraw.Draw(image)
    # Panel screws in the corners.
    for x, y in ((90, 90), (WIDTH - 90, 90), (90, HEIGHT - 90), (WIDTH - 90, HEIGHT - 90)):
        draw.ellipse([x - 22, y - 22, x + 22, y + 22], fill=(120, 124, 130), outline=(80, 84, 90), width=4)
        draw.line([(x - 14, y), (x + 14, y)], fill=(80, 84, 90), width=5)
    # Tubing: a gentle curve from the left edge to the connector and on to the right edge.
    for side in (-1, 1):
        points = []
        for i in range(41):
            t = i / 40
            px = WIDTH / 2 + side * (130 + t * (WIDTH / 2 - 130))
            py = HEIGHT / 2 + side * 160 * math.sin(t * math.pi * 0.9)
            points.append((px, py))
        draw.line(points, fill=(214, 226, 232), width=58, joint="curve")
        draw.line(points, fill=(236, 244, 248), width=18, joint="curve")
    # The connector: a blue body with two collars.
    cx, cy = WIDTH // 2, HEIGHT // 2
    draw.rounded_rectangle([cx - 170, cy - 70, cx + 170, cy + 70], radius=24, fill=(40, 96, 170), outline=(20, 50, 100), width=6)
    for dx in (-150, 120):
        draw.rectangle([cx + dx, cy - 92, cx + dx + 30, cy + 92], fill=(30, 70, 130))
    # The crack.
    draw.line([(cx - 40, cy - 70), (cx - 10, cy - 20), (cx - 30, cy + 15), (cx + 5, cy + 70)], fill=(15, 20, 30), width=5)
    return image


def draw_error_screen() -> Image.Image:
    """An instrument touch screen showing an invented fluidics error code; no sample list, no IDs."""
    image = _canvas((58, 60, 66), (30, 31, 35))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle([150, 120, WIDTH - 150, HEIGHT - 160], radius=40, fill=(22, 24, 28), outline=(90, 94, 100), width=10)
    screen = [210, 180, WIDTH - 210, HEIGHT - 220]
    draw.rectangle(screen, fill=(18, 40, 70))
    draw.rectangle([screen[0], screen[1], screen[2], screen[1] + 110], fill=(200, 60, 50))
    draw.text((screen[0] + 40, screen[1] + 28), "FLUIDICS ERROR", font=_font(56), fill=(255, 255, 255))
    draw.text((screen[0] + 60, screen[1] + 190), "Code E-417", font=_font(110), fill=(255, 214, 90))
    draw.text((screen[0] + 60, screen[1] + 380), "Air detected in the sheath line.", font=_font(52), fill=(220, 230, 240))
    draw.text((screen[0] + 60, screen[1] + 460), "Prime the fluidics, then try again.", font=_font(52), fill=(220, 230, 240))
    # Two on-screen buttons.
    for i, label in enumerate(("Prime", "Close")):
        left = screen[0] + 60 + i * 420
        draw.rounded_rectangle([left, screen[3] - 170, left + 360, screen[3] - 60], radius=18, fill=(60, 110, 170))
        draw.text((left + 90, screen[3] - 145), label, font=_font(56), fill=(255, 255, 255))
    return image


def draw_sample_tube() -> Image.Image:
    """One empty, unlabelled sample tube with a cap, standing in a rack on a white bench."""
    image = _canvas((236, 238, 240), (206, 210, 214))
    draw = ImageDraw.Draw(image)
    # Rack: a grey block with empty holes.
    draw.rectangle([200, 820, WIDTH - 200, 1000], fill=(150, 156, 166), outline=(100, 104, 112), width=6)
    for x in range(300, WIDTH - 200, 200):
        draw.rectangle([x - 50, 830, x + 50, 860], fill=(90, 94, 104))
    # The tube in the middle hole: a clear body with a rounded bottom and a little liquid.
    cx = 300 + 3 * 200
    draw.rounded_rectangle([cx - 60, 260, cx + 60, 900], radius=60, fill=(226, 236, 242), outline=(160, 172, 182), width=6)
    draw.rounded_rectangle([cx - 52, 720, cx + 52, 892], radius=52, fill=(250, 214, 150))
    # A tall cap with ribs, so nothing round faces the camera.
    draw.rectangle([cx - 74, 170, cx + 74, 280], fill=(60, 120, 200), outline=(30, 70, 130), width=5)
    for x in range(cx - 60, cx + 61, 20):
        draw.line([(x, 180), (x, 270)], fill=(40, 90, 160), width=4)
    return image


def draw_circuit_board() -> Image.Image:
    """A green circuit board with chips, traces and a connector; the chips carry no markings."""
    image = _canvas((40, 44, 48), (24, 26, 30))
    draw = ImageDraw.Draw(image)
    board = [120, 120, WIDTH - 120, HEIGHT - 120]
    draw.rectangle(board, fill=(30, 110, 60), outline=(20, 70, 40), width=8)
    # Traces.
    for i in range(14):
        y = 220 + i * 60
        draw.line([(200, y), (700, y), (760, y + 40), (1300, y + 40)], fill=(200, 170, 80), width=6)
    # Chips.
    for left, top, w, h in ((380, 300, 300, 220), (900, 260, 380, 300), (520, 700, 220, 160), (1000, 720, 260, 180)):
        draw.rectangle([left, top, left + w, top + h], fill=(28, 30, 34))
        for x in range(left + 15, left + w - 10, 30):
            draw.rectangle([x, top - 18, x + 12, top], fill=(190, 190, 196))
            draw.rectangle([x, top + h, x + 12, top + h + 18], fill=(190, 190, 196))
    # An edge connector.
    draw.rectangle([WIDTH - 260, 400, WIDTH - 160, 800], fill=(230, 230, 232), outline=(120, 120, 124), width=4)
    for y in range(420, 790, 24):
        draw.rectangle([WIDTH - 245, y, WIDTH - 175, y + 12], fill=(200, 160, 60))
    return image


def png_bytes(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


@dataclass(frozen=True)
class DemoPhoto:
    report_label: str  # the demo report it goes on, by its label in seed_demo_reports.DEMO_REPORTS
    caption: str  # also the key that makes the seed idempotent
    draw: Callable[[], Image.Image]


ARIA = "Demo - FACSAria III repair (WO-91000004)"
FORTESSA = "Demo - LSRFortessa preventive maintenance (WO-91000006)"
S8 = "Demo - FACSDiscover S8 preventive maintenance (WO-91000003)"

DEMO_PHOTOS: list[DemoPhoto] = [
    DemoPhoto(ARIA, "Demo photo (drawn): cracked quick connector on the fluid line", draw_fluid_line),
    DemoPhoto(ARIA, "Demo photo (drawn): fluidics error on the instrument screen", draw_error_screen),
    DemoPhoto(FORTESSA, "Demo photo (drawn): empty sample tube in the rack", draw_sample_tube),
    DemoPhoto(S8, "Demo photo (drawn): circuit board after cleaning", draw_circuit_board),
]


def demo_report(db: Session, label: str) -> models.Report | None:
    """The report seed_demo_reports made for the demo report with this label, if it ran."""
    spec = next(spec for spec in seed_demo_reports.DEMO_REPORTS if spec["label"] == label)
    return seed_demo_reports.find_demo_report(db, spec)


@dataclass
class SeedResult:
    added: list[models.ReportPhoto]
    already_there: int
    skipped: list[str]  # one line per photo not added, with the reason


def seed(db: Session) -> SeedResult:
    """Add each photo of DEMO_PHOTOS that its report does not have yet (matched by caption)."""
    result = SeedResult(added=[], already_there=0, skipped=[])
    for spec in DEMO_PHOTOS:
        report = demo_report(db, spec.report_label)
        if report is None:
            result.skipped.append(f"{spec.caption}: no report {spec.report_label!r} (run seed_demo_reports)")
            continue
        exists = db.scalar(
            select(models.ReportPhoto.id).where(
                models.ReportPhoto.report_id == report.id, models.ReportPhoto.caption == spec.caption
            )
        )
        if exists is not None:
            result.already_there += 1
            continue
        try:
            with _open_for_photos(db, report):
                photo = add_photo(db, report, png_bytes(spec.draw()))
                photo = set_caption(db, report, photo.id, spec.caption)
        except (PhotoLimitError, PhotoTotalTooLargeError) as exc:
            result.skipped.append(f"{spec.caption}: {exc}")
            continue
        result.added.append(photo)
    return result


@contextmanager
def _open_for_photos(db: Session, report: models.Report) -> Iterator[None]:
    """`add_photo` refuses a finalized report (issue #504), and the demo reports are seeded finalized. In real use a
    technician adds photos before finalizing, so the seed does the same: it puts a finalized report back to in_review
    for the photo, then finalizes it again with its original finalized_at, also when adding the photo fails."""
    if report.status != models.ReportStatus.finalized:
        yield
        return
    finalized_at = report.finalized_at
    report.status = models.ReportStatus.in_review
    db.commit()
    try:
        yield
    finally:
        db.rollback()
        report.status = models.ReportStatus.finalized
        report.finalized_at = finalized_at
        db.commit()


if __name__ == "__main__":
    if not get_settings().report_photos_enabled:
        print("REPORT_PHOTOS_ENABLED is false: no demo photos added.")
    else:
        with SessionLocal() as session:
            outcome = seed(session)
            print(f"Added {len(outcome.added)} demo photos, {outcome.already_there} already there.")
            for photo in outcome.added:
                print(f"  - {photo.caption}")
            for line in outcome.skipped:
                print(f"  skipped: {line}")
