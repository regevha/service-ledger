"""Privacy acceptance suite for report photos (SL-169): AC-06, AC-15, AC-21, AC-30 and AC-31 of
docs/features/report-photos/PRODUCT.md, everything through the API.

- faces: every licensed synthetic test face (tests/fixtures/photo_faces/LICENSES.md) is blurred in the stored
  file, the served file and the thumbnail, checked with the server's own detector and against the unblurred input;
- metadata: GPS, camera make and model and the capture date (EXIF), XMP with a GPS position, an ICC profile, PNG text
  chunks and a JPEG comment, written into a generated picture here, are gone from the stored file, the thumbnail and
  the download;
- logs: no caption, no file name the client sent, no download name and no image bytes in any captured log line;
- exports: the report PDF, the CSV export, the fleet analytics roll-up (the vendor summary of fault patterns), the
  email-intake receipt (the one mail the app sends) and the prompts sent to a stubbed model hold no photo, caption,
  photo id or photo path;
- jobs: adding photos creates no extraction job and leaves the daily model-job count unchanged.

No real photo and no real person: the faces are the synthetic fixtures, everything else is drawn here, and every
name and caption is invented. The model is a fake client; nothing leaves the process."""
from __future__ import annotations

import base64
import io
import json
import logging
import uuid
from email import policy
from email.parser import BytesParser
from pathlib import Path
from types import SimpleNamespace

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
import pytest
from PIL import Image, ImageChops, ImageCms, ImageStat
from PIL.PngImagePlugin import PngInfo
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app import models
from app.config import Settings, get_settings
from app.services import classification, extraction, photo_faces
from app.services.email_intake import compose_receipt
from app.services.mail_sender import FolderSender
from tests.conftest import TestSessionLocal

FACES_DIR = Path(__file__).resolve().parent / "fixtures" / "photo_faces"
FACE_FIXTURES = ("frontal.jpg", "side.jpg", "small_background.jpg", "screen.jpg")
THUMBNAIL_SIDE = 320

CAPTION_MARKER = "amber-falcon-47"
CAPTION = f"Pump housing seen from the left {CAPTION_MARKER}"
CLIENT_FILE_NAME = "IMG_20250314_cobalt-heron-58.jpg"

EXIF_MAKE = "QuartzCam Marker"
EXIF_MODEL = "QZ-9000 Marker"
EXIF_DATE = "2025:03:14 09:26:53"
# XMP with a GPS position (invented), PNG text chunks, an ICC profile and a JPEG comment (SL-174, review item L3).
XMP_GPS_LATITUDE = "32,4.8667N"
XMP_GPS_LONGITUDE = "34,46.6667E"
XMP_MARKER = "slate-marten-63"
XMP_PACKET = (
    '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
    '<rdf:Description xmlns:exif="http://ns.adobe.com/exif/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/"'
    f' exif:GPSLatitude="{XMP_GPS_LATITUDE}" exif:GPSLongitude="{XMP_GPS_LONGITUDE}"'
    f' dc:description="{XMP_MARKER}"/></rdf:RDF></x:xmpmeta>'
).encode()
PNG_TEXT_MARKER = "ochre-lynx-29"
COMMENT_MARKER = "teal-badger-81"
ICC_DESCRIPTION = "sRGB"


# ---------------------------------------------------------------------------------------------------- helpers


@pytest.fixture
def storage(monkeypatch, tmp_path):
    root = tmp_path / "attachments"
    monkeypatch.setattr(get_settings(), "attachment_storage_dir", str(root))
    return root


@pytest.fixture
def switch_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "report_photos_enabled", True)


@pytest.fixture
def report_id(client, storage, switch_on) -> str:
    resp = client.post("/reports", json={"technician_name": "Invented Technician"})
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["id"]


def upload(client, report_id, data: bytes, content_type="image/jpeg", headers=None):
    return client.post(
        f"/reports/{report_id}/photos", content=data, headers={"Content-Type": content_type, **(headers or {})}
    )


def added(client, report_id, data: bytes, content_type="image/jpeg", headers=None) -> dict:
    resp = upload(client, report_id, data, content_type, headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def stored_row(photo_id: str) -> models.ReportPhoto:
    db = TestSessionLocal()
    try:
        photo = db.get(models.ReportPhoto, uuid.UUID(photo_id))
        assert photo is not None
        return photo
    finally:
        db.close()


def stored_bytes(photo_id: str) -> tuple[bytes, bytes]:
    """The photo and the thumbnail as written on the storage root."""
    photo = stored_row(photo_id)
    return Path(photo.file_path).read_bytes(), Path(photo.thumbnail_path).read_bytes()


def rgb(data: bytes) -> Image.Image:
    with Image.open(io.BytesIO(data)) as image:
        return image.convert("RGB")


def shrunk(image: Image.Image, side: int = THUMBNAIL_SIDE) -> Image.Image:
    copy = image.copy()
    copy.thumbnail((side, side), Image.Resampling.LANCZOS)
    return copy


def mean_difference(a: Image.Image, b: Image.Image, box: tuple[int, int, int, int]) -> float:
    """Mean absolute difference per channel (0 to 255) inside `box`."""
    return sum(ImageStat.Stat(ImageChops.difference(a.crop(box), b.crop(box))).mean) / 3


def picture(size=(400, 300)) -> Image.Image:
    """A plain gradient, no face."""
    image = Image.new("RGB", size)
    image.putdata([((x * 255) // size[0], (y * 255) // size[1], 120) for y in range(size[1]) for x in range(size[0])])
    return image


def encoded(image: Image.Image, fmt="JPEG", **params) -> bytes:
    out = io.BytesIO()
    image.save(out, format=fmt, **params)
    return out.getvalue()


def tagged_exif() -> Image.Exif:
    """Camera make and model, capture dates and a GPS position, all invented."""
    exif = Image.Exif()
    exif[0x010F] = EXIF_MAKE  # Make
    exif[0x0110] = EXIF_MODEL  # Model
    exif[0x0132] = EXIF_DATE  # DateTime
    exif_ifd = exif.get_ifd(0x8769)
    exif_ifd[0x9003] = EXIF_DATE  # DateTimeOriginal
    exif_ifd[0x9004] = EXIF_DATE  # DateTimeDigitized
    gps = exif.get_ifd(0x8825)
    gps[1] = "N"  # GPSLatitudeRef
    gps[2] = (32.0, 4.0, 52.0)  # GPSLatitude
    gps[3] = "E"  # GPSLongitudeRef
    gps[4] = (34.0, 46.0, 40.0)  # GPSLongitude
    return exif


def icc_profile() -> bytes:
    """A real sRGB ICC profile, made by Pillow's own colour management."""
    return ImageCms.ImageCmsProfile(ImageCms.createProfile(ICC_DESCRIPTION)).tobytes()


def png_text() -> PngInfo:
    """PNG text chunks of each kind: tEXt, compressed zTXt, and iTXt (the XMP packet's own PNG keyword too)."""
    info = PngInfo()
    info.add_text("Comment", f"Plain text chunk {PNG_TEXT_MARKER}")
    info.add_text("Description", f"Compressed text chunk {PNG_TEXT_MARKER}", zip=True)
    info.add_itxt("Title", f"International text chunk {PNG_TEXT_MARKER}")
    info.add_itxt("XML:com.adobe.xmp", XMP_PACKET.decode())
    return info


def all_metadata(fmt: str) -> dict:
    """Save parameters that put every kind of metadata the format can carry into the photo: EXIF with GPS, camera and
    dates everywhere; XMP with GPS (JPEG and WebP as an XMP block, PNG as an iTXt chunk); an ICC profile; PNG text
    chunks; a JPEG comment."""
    params: dict = {"exif": tagged_exif(), "icc_profile": icc_profile()}
    if fmt == "PNG":
        params["pnginfo"] = png_text()
    else:
        params["xmp"] = XMP_PACKET
    if fmt == "JPEG":
        params["comment"] = f"JPEG comment {COMMENT_MARKER}".encode()
    return params


def metadata_kinds(data: bytes) -> set[str]:
    """Which kinds of test metadata `data` carries, as Pillow reads them back: to check the upload has them all."""
    kinds = set()
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        if image.getexif().get_ifd(0x8825):
            kinds.add("EXIF GPS")
        if XMP_GPS_LATITUDE in str(image.info.get("xmp", b"")):
            kinds.add("XMP GPS")
        if image.info.get("icc_profile"):
            kinds.add("ICC profile")
        if any(PNG_TEXT_MARKER in value for value in getattr(image, "text", {}).values()):
            kinds.add("PNG text")
        if COMMENT_MARKER.encode() in image.info.get("comment", b""):
            kinds.add("JPEG comment")
    return kinds


def metadata_left(data: bytes) -> list[str]:
    """Every trace of the test metadata that is still in `data`, read by Pillow and searched for in the raw bytes;
    empty when it is clean."""
    found = []
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        exif = image.getexif()
        if len(exif):
            found.append(f"EXIF tags {sorted(exif)}")
        if exif.get_ifd(0x8825):
            found.append("GPS IFD")
        if exif.get_ifd(0x8769):
            found.append("Exif IFD")
        for key in ("exif", "xmp", "XML:com.adobe.xmp", "icc_profile", "comment"):
            if image.info.get(key):
                found.append(f"{key} in info")
        if getattr(image, "text", None):
            found.append(f"text chunks {sorted(image.text)}")
        for segment, content in getattr(image, "applist", []):  # JPEG: APPn and COM segments
            if segment != "APP0":  # APP0 is the plain JFIF header, which Pillow always writes
                found.append(f"{segment} segment {content[:12]!r}")
    markers = (EXIF_MAKE, EXIF_MODEL, EXIF_DATE, XMP_GPS_LATITUDE, XMP_GPS_LONGITUDE, XMP_MARKER, PNG_TEXT_MARKER,
               COMMENT_MARKER)
    for marker in markers:
        if marker.encode() in data:
            found.append(f"bytes {marker!r}")
    for header, label in ((b"Exif\x00\x00", "Exif APP1 header"), (b"http://ns.adobe.com/xap/1.0/", "XMP header"),
                          (b"x:xmpmeta", "XMP packet"), (b"ICC_PROFILE", "ICC APP2 header")):
        if header in data:
            found.append(label)
    return found


# ---------------------------------------------------------------------------------------------------- faces (AC-15)


@pytest.mark.parametrize("fixture_name", FACE_FIXTURES)
def test_every_test_face_is_blurred_in_the_stored_file_and_the_thumbnail(client, report_id, fixture_name):
    """AC-15, R-1: frontal, side, small background and on-screen faces. The server's own detector finds the face in
    the input, finds none in the stored, served or downloaded photo nor in the thumbnail, and the face area of each
    differs from the unblurred input."""
    data = (FACES_DIR / fixture_name).read_bytes()
    original = rgb(data)
    faces = photo_faces.find_faces(original)
    assert faces, f"the detector should find the face in {fixture_name} before upload"

    photo = added(client, report_id, data)
    assert photo["server_blurred"] is True
    on_disk, thumb_on_disk = stored_bytes(photo["id"])

    served = client.get(photo["file_url"])
    downloaded = client.get(photo["file_url"], params={"download": "true"})
    thumb_served = client.get(photo["thumbnail_url"])
    assert served.status_code == downloaded.status_code == thumb_served.status_code == 200
    assert served.content == on_disk and downloaded.content == on_disk and thumb_served.content == thumb_on_disk

    stored, thumbnail = rgb(on_disk), rgb(thumb_on_disk)
    assert stored.size == original.size  # under 2000 px, so the face boxes map one to one
    assert photo_faces.find_faces(stored) == []
    assert photo_faces.find_faces(thumbnail) == []

    scale = thumbnail.width / original.width
    expected_thumbnail_from_stored, unblurred_thumbnail = shrunk(stored), shrunk(original)
    for face in faces:
        box = (int(face.x0), int(face.y0), int(face.x1) + 1, int(face.y1) + 1)
        assert mean_difference(stored, original, box) > 15, f"the face area in {fixture_name} looks unchanged"
        small = (int(face.x0 * scale), int(face.y0 * scale), int(face.x1 * scale) + 1, int(face.y1 * scale) + 1)
        to_blurred = mean_difference(thumbnail, expected_thumbnail_from_stored, small)
        to_unblurred = mean_difference(thumbnail, unblurred_thumbnail, small)
        assert to_unblurred > 15 and to_blurred * 2 < to_unblurred, (
            f"the thumbnail of {fixture_name} looks like the unblurred face ({to_blurred:.1f} vs {to_unblurred:.1f})"
        )


def test_a_photo_without_a_face_is_stored_untouched_by_the_blur(client, report_id):
    """The control for the test above: the drawn scene alone is not blurred and no face is reported."""
    data = (FACES_DIR / "no_face.jpg").read_bytes()
    photo = added(client, report_id, data)
    assert photo["server_blurred"] is False
    on_disk, _ = stored_bytes(photo["id"])
    original, stored = rgb(data), rgb(on_disk)
    assert mean_difference(stored, original, (0, 0, original.width, original.height)) < 3


# ---------------------------------------------------------------------------------------------------- metadata (AC-21)


@pytest.mark.parametrize(
    ("fmt", "content_type"), [("JPEG", "image/jpeg"), ("PNG", "image/png"), ("WEBP", "image/webp")]
)
def test_every_kind_of_metadata_is_gone_from_the_file_the_thumbnail_and_the_download(
    client, report_id, fmt, content_type
):
    """AC-21, R-7: an invented photo with EXIF (GPS, camera make and model, capture dates), XMP with a GPS position,
    an ICC profile, PNG text chunks (tEXt, zTXt, iTXt) and a JPEG comment, as far as each format carries them, keeps
    none of them in the stored file, the thumbnail or the download."""
    data = encoded(picture(), fmt, **all_metadata(fmt))
    expected = {"EXIF GPS", "XMP GPS", "ICC profile"} | {"PNG": {"PNG text"}, "JPEG": {"JPEG comment"}}.get(fmt, set())
    assert metadata_kinds(data) == expected, "the test photo should carry every kind before upload"
    assert len(metadata_left(data)) >= 6

    photo = added(client, report_id, data, content_type)
    on_disk, thumb_on_disk = stored_bytes(photo["id"])
    downloaded = client.get(photo["file_url"], params={"download": "true"})
    assert downloaded.status_code == 200
    assert downloaded.headers["content-disposition"].startswith("attachment")
    thumb_served = client.get(photo["thumbnail_url"])

    for label, blob in (("stored file", on_disk), ("thumbnail", thumb_on_disk), ("download", downloaded.content),
                        ("served thumbnail", thumb_served.content)):
        assert metadata_left(blob) == [], f"{label} still holds metadata"


# ---------------------------------------------------------------------------------------------------- logs (AC-30)


def test_logs_hold_no_caption_file_name_or_image_bytes(client, report_id, caplog):
    """AC-30: upload (with a file name the client sent in its headers), caption change, a refused caption, list,
    view, download, thumbnail and delete. The log lines hold ids, sizes and server_blurred only."""
    data = (FACES_DIR / "frontal.jpg").read_bytes()
    name_headers = {
        "Content-Disposition": f'attachment; filename="{CLIENT_FILE_NAME}"',
        "X-File-Name": CLIENT_FILE_NAME,
    }
    with caplog.at_level(logging.DEBUG):
        photo = added(client, report_id, data, headers=name_headers)
        assert client.patch(f"/reports/{report_id}/photos/{photo['id']}", json={"caption": CAPTION}).status_code == 200
        too_long = client.patch(f"/reports/{report_id}/photos/{photo['id']}",
                                json={"caption": f"{CAPTION_MARKER} " + "x" * 220})
        assert too_long.status_code == 422
        assert client.get(f"/reports/{report_id}/photos").json()[0]["caption"] == CAPTION
        assert client.get(photo["file_url"]).status_code == 200
        downloaded = client.get(photo["file_url"], params={"download": "true"})
        assert downloaded.status_code == 200
        assert client.get(photo["thumbnail_url"]).status_code == 200
        stored, thumb = stored_bytes(photo["id"])
        row = stored_row(photo["id"])
        assert client.delete(f"/reports/{report_id}/photos/{photo['id']}").status_code == 204

    download_name = downloaded.headers["content-disposition"].split("filename=")[1].strip('"')
    texts = []
    for record in caplog.records:
        texts.append(record.getMessage())
        if record.exc_text:
            texts.append(record.exc_text)
    everything = "\n".join(texts)

    added_lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Photo added:")]
    assert len(added_lines) == 1 and f"photo_id={photo['id']}" in added_lines[0]
    assert "server_blurred=True" in added_lines[0]

    assert CAPTION_MARKER not in everything and "Pump housing" not in everything
    assert "cobalt-heron" not in everything and "IMG_2025" not in everything
    assert download_name not in everything and ".jpg" not in everything
    for path in (row.stored_path, row.stored_thumbnail_path, row.file_path, row.thumbnail_path):
        assert path not in everything  # the request log names the API path (ids only), never a storage path
    for blob in (data, stored, thumb):
        assert base64.b64encode(blob[:48]).decode() not in everything
        assert blob[:48].hex() not in everything
        assert blob[2:48].decode("latin-1") not in everything
    assert "JFIF" not in everything and "/9j/" not in everything and "\\xff\\xd8" not in everything


# ---------------------------------------------------------------------------------------------------- exports and prompts (AC-31)


class _FakeMessages:
    def __init__(self, tool_input: dict):
        self._response = SimpleNamespace(
            content=[SimpleNamespace(type="tool_use", input=tool_input)], stop_reason="tool_use"
        )
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._response


class _FakeClient:
    def __init__(self, tool_input: dict):
        self.messages = _FakeMessages(tool_input)


CLASSIFY_ANSWER = {
    "instrument_model": "LSRFortessa",
    "instrument_confidence": 0.95,
    "report_type": "repair",
    "report_type_confidence": 0.92,
}
EXTRACT_ANSWER = {
    "fault_description": "Invented fault description",
    "fault_description__confidence": 0.9,
    "root_cause": "Invented root cause",
    "root_cause__confidence": 0.8,
    "work_performed": "Invented work performed",
    "work_performed__confidence": 0.9,
    "components_replaced": [{"part_name": "O-ring", "part_number": "OR-100", "qty": 1}],
    "components_replaced__confidence": 0.85,
    "labor_hours": 2.5,
    "labor_hours__confidence": 0.88,
    "fault_category": "fluidics",
    "fault_category__confidence": 0.91,
}


def _media_blocks(request_kwargs: dict) -> list[dict]:
    """Every document or image block in a request's messages."""
    blocks = []
    for message in request_kwargs.get("messages", []):
        content = message.get("content")
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get("type") in ("document", "image"):
                blocks.append(block)
    return blocks


def _pdf_text_and_images(data: bytes) -> tuple[str, int]:
    pdf = pdfium.PdfDocument(data)
    try:
        texts, images = [], 0
        for page in pdf:
            textpage = page.get_textpage()
            texts.append(textpage.get_text_range())
            textpage.close()
            images += len(list(page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE], max_depth=5)))
            page.close()
        return "\n".join(texts), images
    finally:
        pdf.close()


@pytest.fixture
def finalized_report_with_photos(client, report_id, run_worker, monkeypatch):
    """A report with a scan and two captioned photos (one had a face), classified and extracted by a stubbed model
    while the photos were there, then finalized. Returns the report id, the photos, their stored bytes and every
    request the stubbed model received."""
    monkeypatch.setattr(classification.settings, "use_live_claude", True)
    classify_client, extract_client = _FakeClient(CLASSIFY_ANSWER), _FakeClient(EXTRACT_ANSWER)
    monkeypatch.setattr(classification, "_get_client", lambda: classify_client)
    monkeypatch.setattr(extraction, "_get_client", lambda: extract_client)

    scan = b"%PDF-1.4 invented scan for the photo privacy suite"
    attachment = client.post(
        f"/reports/{report_id}/attachments", files={"file": ("invented_scan.pdf", scan, "application/pdf")}
    )
    assert attachment.status_code == 201, attachment.text
    attachment_id = attachment.json()["id"]

    photos = [
        added(client, report_id, (FACES_DIR / "frontal.jpg").read_bytes()),
        added(client, report_id, encoded(picture(), exif=tagged_exif())),
    ]
    for n, photo in enumerate(photos):
        resp = client.patch(f"/reports/{report_id}/photos/{photo['id']}", json={"caption": f"{CAPTION} {n}"})
        assert resp.status_code == 200

    assert client.post(f"/attachments/{attachment_id}/classify").status_code == 202
    run_worker()
    assert client.post(f"/attachments/{attachment_id}/extract").status_code == 202
    run_worker()
    assert len(classify_client.messages.calls) == 1 and len(extract_client.messages.calls) == 1

    finalized = client.post(f"/reports/{report_id}/finalize")
    assert finalized.status_code == 200, finalized.text
    assert finalized.json()["photo_count"] == 2

    rows = [stored_row(p["id"]) for p in photos]
    return SimpleNamespace(
        report_id=report_id,
        scan=scan,
        photos=photos,
        paths=[str(Path(r.file_path)) for r in rows] + [str(Path(r.thumbnail_path)) for r in rows],
        blobs=[b for p in photos for b in stored_bytes(p["id"])],
        requests=classify_client.messages.calls + extract_client.messages.calls,
    )


def _forbidden(case) -> list[str]:
    """Strings that would show a photo leaking: the caption, the ids, the paths and the photo URLs."""
    words = [CAPTION_MARKER, "Pump housing", "photos/", "/report-photos/", ".thumb.jpg"]
    words += [p["id"] for p in case.photos]
    words += case.paths
    return words


def test_the_model_prompts_hold_no_photo(finalized_report_with_photos):
    """AC-31, AC-06, R-2: the classify and extract requests carry the scan as their only document and nothing of the
    photos: no image block, no photo bytes, no caption, no id, no path."""
    case = finalized_report_with_photos
    scan_b64 = base64.b64encode(case.scan).decode()
    photo_b64 = [base64.b64encode(blob).decode() for blob in case.blobs]
    for request in case.requests:
        media = _media_blocks(request)
        assert len(media) == 1, f"expected the scan alone, got {[b.get('type') for b in media]}"
        assert media[0]["source"]["data"] == scan_b64
        text = json.dumps(request, default=str)
        for word in _forbidden(case):
            assert word not in text, f"{word!r} is in a model prompt"
        for encoded_photo in photo_b64:
            assert encoded_photo not in text and encoded_photo[:64] not in text


def test_the_report_pdf_holds_no_photo(client, finalized_report_with_photos):
    """AC-31: the report PDF has no picture, no caption, no photo id and no photo path."""
    case = finalized_report_with_photos
    resp = client.get(f"/reports/{case.report_id}/pdf")
    assert resp.status_code == 200 and resp.headers["content-type"] == "application/pdf"
    text, images = _pdf_text_and_images(resp.content)
    assert "Invented fault description" in text  # the PDF was read: its fields are there
    assert images == 0  # a logo added to the PDF later would need this adjusted (count only photo-sized images)
    for word in _forbidden(case):
        assert word not in text and word.encode() not in resp.content
    for blob in case.blobs:
        assert blob[100:164] not in resp.content


def test_the_csv_export_holds_no_photo(client, finalized_report_with_photos):
    """AC-31: the CSV export has no photo column, caption, id, path or photo URL."""
    case = finalized_report_with_photos
    resp = client.get("/reports/export")
    assert resp.status_code == 200
    text = resp.text
    assert case.report_id in text and "Invented fault description" in text
    header = text.splitlines()[0].lower()
    assert "photo" not in header and "caption" not in header
    for word in _forbidden(case):
        assert word not in text


def test_the_vendor_summary_holds_no_photo(client, finalized_report_with_photos):
    """AC-31: the fleet roll-up of fault patterns (GET /analytics/fleet, the summary shared with vendors) and the
    per-model comparison hold no photo, caption, id or path, and gain no photo key."""
    case = finalized_report_with_photos
    fleet = client.get("/analytics/fleet")
    models_resp = client.get("/analytics/models")
    assert fleet.status_code == 200 and models_resp.status_code == 200
    assert "fluidics" in fleet.text  # the finalized report counted in the roll-up
    for resp in (fleet, models_resp):
        for word in _forbidden(case):
            assert word not in resp.text
        assert "photo" not in resp.text.lower() and "caption" not in resp.text.lower()


def test_the_email_receipt_holds_no_photo(client, report_id, tmp_path):
    """AC-31 (API.md: "email receipts"): the one kind of mail the app sends is the email-intake receipt. For a report
    with two captioned photos, the receipt composed and written by the folder sender has no image or attachment part,
    no photo bytes and no caption, photo id, path or file name, and still links to the report."""
    name_headers = {
        "Content-Disposition": f'attachment; filename="{CLIENT_FILE_NAME}"',
        "X-File-Name": CLIENT_FILE_NAME,
    }
    sent = [(FACES_DIR / "frontal.jpg").read_bytes(), encoded(picture(), exif=tagged_exif())]
    photos = [added(client, report_id, sent[0], headers=name_headers), added(client, report_id, sent[1])]
    for n, photo in enumerate(photos):
        resp = client.patch(f"/reports/{report_id}/photos/{photo['id']}", json={"caption": f"{CAPTION} {n}"})
        assert resp.status_code == 200

    db = TestSessionLocal()
    try:
        report = db.scalars(
            select(models.Report)
            .where(models.Report.id == uuid.UUID(report_id))
            .options(selectinload(models.Report.photos), selectinload(models.Report.template),
                     selectinload(models.Report.instrument))
        ).one()
        assert [p.caption for p in report.photos] == [f"{CAPTION} 0", f"{CAPTION} 1"]  # the receipt could see them
        rows = list(report.photos)
    finally:
        db.close()
    blobs = sent + [b for p in photos for b in stored_bytes(p["id"])]

    entry = models.IntakeFile(position=1, outcome=models.IntakeFileOutcome.loaded, report=report, page_count=1,
                              receipt_filename="invented_scan.pdf")
    message = models.IntakeMessage(files=[entry], files_skipped=0)
    base = "https://ledger.example.org"
    settings = Settings(_env_file=None, email_report_base_url=base, shared_password="invented-shared-password")
    plain, html, unsubscribe = compose_receipt(message, settings)

    outbox = tmp_path / "outbox"
    FolderSender(outbox, "intake@example.invalid").send(
        "sender@example.invalid", "Re: invented service report", plain, "<invented-receipt@example.invalid>",
        html=html, unsubscribe=unsubscribe,
    )
    eml, = outbox.glob("*.eml")
    raw = eml.read_bytes()
    mail = BytesParser(policy=policy.default).parsebytes(raw)

    plain_body = mail.get_body(preferencelist=("plain",)).get_content()
    html_body = mail.get_body(preferencelist=("html",)).get_content()
    link = f"{base}/#/reports/{report_id}"
    assert link in plain_body and f'href="{link}"' in html_body  # the receipt is about this report

    forbidden = [CAPTION_MARKER, "Pump housing", "cobalt-heron", CLIENT_FILE_NAME, ".jpg", "photos/", "/report-photos/"]
    forbidden += [p["id"] for p in photos]
    for row in rows:
        forbidden += [row.stored_path, row.stored_thumbnail_path, row.file_path, row.thumbnail_path,
                      Path(row.file_path).name, Path(row.thumbnail_path).name]
    for label, body in (("plain body", plain_body), ("HTML body", html_body)):
        for word in forbidden:
            assert word not in body, f"{word!r} is in the receipt's {label}"
        assert "photo" not in body.lower() and "caption" not in body.lower(), f"the {label} speaks of photos"
        assert "<img" not in body.lower()
    for word in forbidden:
        assert word.encode() not in raw, f"{word!r} is in the .eml"

    parts = list(mail.walk())
    assert [p.get_content_type() for p in parts] == ["multipart/alternative", "text/plain", "text/html"]
    assert not any(p.get_content_maintype() == "image" or p.is_attachment() for p in parts)

    flat = b"".join(raw.split())  # base64 lines unwrapped
    payloads = [p.get_payload(decode=True) or b"" for p in parts if not p.is_multipart()]
    for blob in blobs:
        assert base64.b64encode(blob[:96]) not in flat
        assert blob[100:164] not in raw and not any(blob[100:164] in payload for payload in payloads)


# ---------------------------------------------------------------------------------------------------- jobs (AC-06)


def test_photos_start_no_job_and_leave_the_daily_cap_untouched(client, report_id, run_worker, monkeypatch):
    """AC-06, R-2: with a daily cap of one model job, three photos create no job and no attachment; the one slot is
    still free for the scan, and the cap then refuses the next job as usual."""
    monkeypatch.setattr(get_settings(), "daily_job_cap", 1)
    attachment = client.post(
        f"/reports/{report_id}/attachments",
        files={"file": ("invented_scan.pdf", b"%PDF-1.4 invented scan", "application/pdf")},
    )
    assert attachment.status_code == 201, attachment.text
    attachment_id = attachment.json()["id"]

    for data in ((FACES_DIR / "side.jpg").read_bytes(), encoded(picture()), encoded(picture((300, 400)))):
        added(client, report_id, data)

    db = TestSessionLocal()
    try:
        assert db.query(models.ExtractionJob).count() == 0
        assert [a.id for a in db.query(models.Attachment).all()] == [uuid.UUID(attachment_id)]
    finally:
        db.close()
    report = client.get(f"/reports/{report_id}").json()
    assert [a["id"] for a in report["attachments"]] == [attachment_id] and report["photo_count"] == 3

    assert client.post(f"/attachments/{attachment_id}/classify").status_code == 202
    run_worker()
    refused = client.post(f"/attachments/{attachment_id}/extract")
    assert refused.status_code == 429 and "daily limit of 1" in refused.json()["detail"]
