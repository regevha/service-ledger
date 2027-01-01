"""The report photo endpoints (SL-166, docs/features/report-photos/API.md): the switch, every endpoint, the errors in
their order, the finalized lock (issue #504), the report total, photo_count, the config flag and the logs.

Generated pictures only (no faces, no real photo), invented captions; the service itself is covered by
test_report_photos_service.py."""
from __future__ import annotations

import asyncio
import inspect
import io
import logging
import random
import tempfile
import typing
import uuid
from datetime import date
from pathlib import Path

import pytest
from fastapi import UploadFile
from fastapi import params as fastapi_params
from fastapi.routing import APIRoute
from PIL import Image
from sqlalchemy import event, select
from starlette import formparsers
from starlette.requests import Request

from app import models
from app.config import get_settings
from app.main import app
from app.routers import report_photos as photo_routes
from app.services import report_photos
from tests.conftest import TestSessionLocal, test_engine

FINALIZED = "This report is finalized. Press Edit to reopen it before changing its photos."
LIMIT = "This report already has 10 photos."
TOO_LARGE = "This photo is too large (over 5 MB)."
WRONG_TYPE = "Only JPEG, PNG and WebP photos can be added."
UNREADABLE = "This photo could not be read."
CHECK_FAILED = "The photo could not be checked. Nothing was saved."
TOTAL = "This photo would take the report over 10 MB of photos."
PHOTO_KEYS = {"id", "report_id", "caption", "width", "height", "created_at", "file_url", "thumbnail_url",
              "server_blurred"}


# ---------------------------------------------------------------------------------------------------- helpers


@pytest.fixture
def storage(monkeypatch, tmp_path):
    root = tmp_path / "attachments"
    monkeypatch.setattr(get_settings(), "attachment_storage_dir", str(root))
    return root


@pytest.fixture
def switch_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "report_photos_enabled", True)


def new_report(status=models.ReportStatus.in_review, **fields) -> uuid.UUID:
    db = TestSessionLocal()
    try:
        report = models.Report(status=status, extracted_fields={}, **fields)
        db.add(report)
        db.commit()
        return report.id
    finally:
        db.close()


@pytest.fixture
def report_id(client, storage, switch_on) -> uuid.UUID:
    return new_report()


def set_status(report_id, status) -> None:
    db = TestSessionLocal()
    try:
        db.get(models.Report, report_id).status = status
        db.commit()
    finally:
        db.close()


def picture(size=(400, 300), fmt="JPEG") -> bytes:
    """A plain gradient, no face."""
    image = Image.new("RGB", size)
    image.putdata([((x * 255) // size[0], (y * 255) // size[1], 120) for y in range(size[1]) for x in range(size[0])])
    out = io.BytesIO()
    image.save(out, format=fmt)
    return out.getvalue()


def upload(client, report_id, data: bytes, content_type="image/jpeg"):
    return client.post(f"/reports/{report_id}/photos", content=data, headers={"Content-Type": content_type})


def added(client, report_id, data: bytes | None = None) -> dict:
    resp = upload(client, report_id, data or picture())
    assert resp.status_code == 201, resp.text
    return resp.json()


def fill(report_id, n, size_bytes=10) -> None:
    """Photo rows without files, to fill a report quickly."""
    db = TestSessionLocal()
    try:
        for _ in range(n):
            name = uuid.uuid4()
            db.add(models.ReportPhoto(report_id=report_id, width=10, height=10, size_bytes=size_bytes,
                                      stored_path=f"{report_id}/photos/{name}.jpg",
                                      stored_thumbnail_path=f"{report_id}/photos/{name}.thumb.jpg"))
        db.commit()
    finally:
        db.close()


def rows(model=models.ReportPhoto) -> list:
    db = TestSessionLocal()
    try:
        return list(db.scalars(select(model)).all())
    finally:
        db.close()


def stored_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file()) if root.exists() else []


# ---------------------------------------------------------------------------------------------------- switch


def _calls(report_id, photo_id):
    return [
        ("GET", f"/reports/{report_id}/photos", None),
        ("POST", f"/reports/{report_id}/photos", {"content": picture(), "headers": {"Content-Type": "image/jpeg"}}),
        ("PATCH", f"/reports/{report_id}/photos/{photo_id}", {"json": {"caption": "Pump housing"}}),
        ("DELETE", f"/reports/{report_id}/photos/{photo_id}", None),
        ("GET", f"/report-photos/{photo_id}/file", None),
        ("GET", f"/report-photos/{photo_id}/file?download=true", None),
        ("GET", f"/report-photos/{photo_id}/thumbnail", None),
    ]


def test_switch_off_every_endpoint_answers_not_found_and_keeps_the_photos(client, report_id, storage, monkeypatch):
    """AC-27a: with REPORT_PHOTOS_ENABLED off every photo endpoint is 404, and the stored photos stay."""
    photo = added(client, report_id)
    files = stored_files(storage)
    monkeypatch.setattr(get_settings(), "report_photos_enabled", False)
    for method, url, kwargs in _calls(report_id, photo["id"]):
        resp = client.request(method, url, **(kwargs or {}))
        assert (resp.status_code, resp.json()) == (404, {"detail": "Not found"}), (method, url)
    # Even a broken body, an unknown report or photo, or a bad id is the same 404, before any other check.
    for method, url, kwargs in [
        ("PATCH", f"/reports/{report_id}/photos/{photo['id']}", {"content": b"{not json", "headers": {"Content-Type": "application/json"}}),
        ("POST", f"/reports/{uuid.uuid4()}/photos", {"content": b"GIF89a"}),
        ("GET", "/reports/not-a-uuid/photos", {}),
        ("GET", f"/report-photos/{uuid.uuid4()}/file", {}),
    ]:
        resp = client.request(method, url, **kwargs)
        assert (resp.status_code, resp.json()) == (404, {"detail": "Not found"}), (method, url)
    assert stored_files(storage) == files and len(rows()) == 1
    monkeypatch.setattr(get_settings(), "report_photos_enabled", True)
    assert client.get(f"/reports/{report_id}/photos").json()[0]["id"] == photo["id"]


def test_switch_off_answers_without_reading_the_body(client, monkeypatch):
    """The 404 comes before the request body is read (API.md): the ASGI receive channel is never called."""
    monkeypatch.setattr(get_settings(), "report_photos_enabled", False)
    received, sent = [], []

    async def receive():
        received.append(True)
        return {"type": "http.request", "body": b"GIF89a", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
        "path": f"/reports/{uuid.uuid4()}/photos", "raw_path": b"", "query_string": b"", "root_path": "",
        "headers": [(b"host", b"testserver"), (b"content-type", b"image/jpeg"), (b"content-length", b"6")],
        "client": ("testclient", 50000), "server": ("testserver", 80),
    }
    asyncio.run(app(scope, receive, send))
    assert sent[0]["status"] == 404 and received == []


def test_the_config_says_whether_photos_are_on(client, monkeypatch):
    assert client.get("/config").json()["report_photos_enabled"] is True
    monkeypatch.setattr(get_settings(), "report_photos_enabled", False)
    assert client.get("/config").json()["report_photos_enabled"] is False


def test_photos_are_behind_the_shared_password(client, report_id, monkeypatch):
    """AC-26: no photo endpoint is open without signing in."""
    photo = added(client, report_id)
    monkeypatch.setattr(get_settings(), "shared_password", "a-long-test-password")
    for method, url, kwargs in _calls(report_id, photo["id"]):
        assert client.request(method, url, **(kwargs or {})).status_code == 401, (method, url)


# ---------------------------------------------------------------------------------------------------- upload


def test_an_upload_is_stored_and_returned(client, report_id, storage):
    resp = upload(client, report_id, picture(fmt="PNG"), content_type="image/png")
    assert resp.status_code == 201
    body = resp.json()
    assert set(body) == PHOTO_KEYS
    assert body["report_id"] == str(report_id) and body["caption"] is None
    assert (body["width"], body["height"]) == (400, 300) and body["server_blurred"] is False
    assert body["file_url"] == f"/report-photos/{body['id']}/file"
    assert body["thumbnail_url"] == f"/report-photos/{body['id']}/thumbnail"
    assert [p.name for p in stored_files(storage / str(report_id) / "photos")] == sorted(
        [f"{body['id']}.jpg", f"{body['id']}.thumb.jpg"])


def test_an_upload_never_changes_the_report_or_starts_a_job(client, report_id):
    """AC-02: the report's status and finalized date stay; AC-06: no attachment, no reading job."""
    added(client, report_id)
    db = TestSessionLocal()
    try:
        report = db.get(models.Report, report_id)
        assert report.status == models.ReportStatus.in_review and report.finalized_at is None
    finally:
        db.close()
    assert rows(models.Attachment) == [] and rows(models.ExtractionJob) == []


def _photo_upload_route() -> APIRoute:
    """The upload route as the app serves it (the app includes this router)."""
    return next(
        route for route in photo_routes.router.routes
        if isinstance(route, APIRoute) and route.path == "/reports/{report_id}/photos" and "POST" in route.methods
    )


def noise_png(size=(720, 600)) -> bytes:
    """Seeded noise as PNG: it does not compress, so it is over Starlette's 1 MB spool size. No face."""
    image = Image.frombytes("RGB", size, random.Random(174).randbytes(size[0] * size[1] * 3))
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def test_an_upload_uses_no_temporary_file(client, report_id, monkeypatch):
    """R-1: the body is read into memory, never spooled to disk. Two checks, each of which fails if the route goes
    back to a multipart form (`UploadFile`, `File` or `Form`):

    - the route has no form or file parameter anywhere in its dependencies, so FastAPI never runs Starlette's
      multipart parser for it;
    - an upload over Starlette's 1 MB spool size (where an `UploadFile` part rolls over to a file on disk) opens no
      temporary file: the spy sits on `starlette.formparsers.SpooledTemporaryFile`, the name the parser looks up
      (it imports it from `tempfile`, so patching `tempfile` alone never sees it), and on `tempfile`'s own
      functions, which the roll-over calls."""
    route = _photo_upload_route()
    assert route.body_field is None, "the photo upload route reads a form or file field"
    hints = typing.get_type_hints(route.endpoint)
    for name, parameter in inspect.signature(route.endpoint).parameters.items():
        assert hints.get(name) is not UploadFile, f"{name} is an UploadFile"
        assert not isinstance(parameter.default, (fastapi_params.Form, fastapi_params.File)), f"{name} is a form field"

    opened: list[str] = []

    def spy(name, real):
        def recording(*args, **kwargs):
            opened.append(name)
            return real(*args, **kwargs)
        return recording

    monkeypatch.setattr(formparsers, "SpooledTemporaryFile",
                        spy("starlette SpooledTemporaryFile", formparsers.SpooledTemporaryFile))
    for name in ("SpooledTemporaryFile", "TemporaryFile", "NamedTemporaryFile", "mkstemp", "mkdtemp"):
        monkeypatch.setattr(tempfile, name, spy(name, getattr(tempfile, name)))
    data = noise_png()
    assert formparsers.MultiPartParser.spool_max_size < len(data) < get_settings().max_image_upload_bytes

    resp = upload(client, report_id, data, content_type="image/png")

    assert resp.status_code == 201, resp.text
    assert opened == [], f"temporary files were opened: {opened}"


def test_the_body_is_read_with_a_cap(monkeypatch):
    """_photo_body stops pulling the stream at max_image_upload_bytes + 1 bytes."""
    monkeypatch.setattr(get_settings(), "max_image_upload_bytes", 2500)
    pulled = []

    async def receive():
        pulled.append(True)
        return {"type": "http.request", "body": b"x" * 1000, "more_body": True}

    request = Request({"type": "http", "method": "POST", "headers": []}, receive)
    body = asyncio.run(photo_routes._photo_body(request))
    assert len(body) == 2501 and len(pulled) == 3


def test_the_upload_errors_come_in_the_order_of_the_contract(client, report_id, storage, monkeypatch):
    """Each refusal wins over every later one (API.md, POST errors in order), and none writes anything."""
    monkeypatch.setattr(get_settings(), "max_image_upload_bytes", 50_000)
    too_big_gif = b"GIF89a" + b"\0" * 60_000
    # report not found, before everything else
    resp = upload(client, uuid.uuid4(), too_big_gif)
    assert (resp.status_code, resp.json()["detail"]) == (404, "Report not found")
    # finalized, before the 10-photo limit and the body
    full = new_report(status=models.ReportStatus.finalized)
    fill(full, 10)
    resp = upload(client, full, too_big_gif)
    assert (resp.status_code, resp.json()["detail"]) == (409, FINALIZED)
    # the 10-photo limit, before the body
    set_status(full, models.ReportStatus.in_review)
    resp = upload(client, full, too_big_gif)
    assert (resp.status_code, resp.json()["detail"]) == (409, LIMIT)
    # too large, before the type
    resp = upload(client, report_id, too_big_gif)
    assert (resp.status_code, resp.json()["detail"]) == (413, TOO_LARGE)
    # the type, before decoding
    resp = upload(client, report_id, b"GIF89a" + b"\0" * 100, content_type="image/gif")
    assert (resp.status_code, resp.json()["detail"]) == (415, WRONG_TYPE)
    resp = upload(client, report_id, b"%PDF-1.7 claims to be a jpeg")
    assert (resp.status_code, resp.json()["detail"]) == (415, WRONG_TYPE)
    resp = upload(client, report_id, b"")
    assert (resp.status_code, resp.json()["detail"]) == (415, WRONG_TYPE)
    # cannot be decoded
    resp = upload(client, report_id, picture()[:200])
    assert (resp.status_code, resp.json()["detail"]) == (422, UNREADABLE)
    assert stored_files(storage) == [] and len(rows()) == 10


def test_a_photo_over_the_pixel_ceiling_is_refused(client, report_id, storage, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_image_pixels_total", 10_000)
    resp = upload(client, report_id, picture())
    assert resp.status_code == 422
    assert resp.json()["detail"].startswith("This image is 400 x 300 pixels, which is too large to open safely")
    assert stored_files(storage) == []


def test_a_failed_face_check_answers_500_with_its_own_message(client, report_id, storage, monkeypatch):
    """R-1: when the server cannot check for faces nothing is saved, and the person is told so."""
    def broken(image):
        raise RuntimeError("detector missing")

    monkeypatch.setattr(report_photos, "detect_and_blur", broken)
    resp = upload(client, report_id, picture())
    assert (resp.status_code, resp.json()) == (500, {"detail": CHECK_FAILED})
    assert stored_files(storage) == [] and rows() == []


def test_an_encoded_photo_over_the_limit_is_refused(client, report_id, storage, monkeypatch):
    data = picture()
    monkeypatch.setattr(get_settings(), "max_image_upload_bytes", len(data) + 10)
    monkeypatch.setattr(report_photos, "_encode", lambda image: b"\xff" * (len(data) + 11))
    resp = upload(client, report_id, data)
    assert (resp.status_code, resp.json()["detail"]) == (413, TOO_LARGE)
    assert stored_files(storage) == [] and rows() == []


def test_the_report_total_answers_409_with_its_own_detail(client, report_id, storage, monkeypatch):
    """AC-24: a photo that would take the report over REPORT_PHOTOS_MAX_TOTAL_BYTES is refused with a message that
    says so, after every check of the photo itself."""
    monkeypatch.setattr(get_settings(), "report_photos_max_total_bytes", 10 * 1024 * 1024)
    fill(report_id, 1, size_bytes=10 * 1024 * 1024)
    resp = upload(client, report_id, picture())
    assert (resp.status_code, resp.json()) == (409, {"detail": TOTAL})
    resp = upload(client, report_id, b"GIF89a")  # the photo's own checks come first
    assert resp.status_code == 415
    assert stored_files(storage) == [] and len(rows()) == 1


def test_the_eleventh_photo_is_refused(client, report_id, storage):
    fill(report_id, 9)
    added(client, report_id)
    resp = upload(client, report_id, picture())
    assert (resp.status_code, resp.json()["detail"]) == (409, LIMIT)
    assert len(rows()) == 10 and len(stored_files(storage)) == 2


# ---------------------------------------------------------------------------------------------------- finalized


def test_a_finalized_report_refuses_every_photo_change(client, report_id, storage):
    """Issue #504, AC-02, AC-05: POST, PATCH and DELETE answer 409 on a finalized report, and nothing changes; the
    photos can still be seen."""
    photo = added(client, report_id)
    client.patch(f"/reports/{report_id}/photos/{photo['id']}", json={"caption": "Before finalizing"})
    files = stored_files(storage)
    set_status(report_id, models.ReportStatus.finalized)
    for resp in (
        upload(client, report_id, picture()),
        client.patch(f"/reports/{report_id}/photos/{photo['id']}", json={"caption": "x" * 300}),
        client.delete(f"/reports/{report_id}/photos/{photo['id']}"),
    ):
        assert (resp.status_code, resp.json()) == (409, {"detail": FINALIZED})
    assert stored_files(storage) == files
    listed = client.get(f"/reports/{report_id}/photos").json()
    assert [(p["id"], p["caption"]) for p in listed] == [(photo["id"], "Before finalizing")]
    assert client.get(photo["file_url"]).status_code == 200


def test_photos_change_again_once_the_report_is_reopened(client, report_id):
    photo = added(client, report_id)
    set_status(report_id, models.ReportStatus.finalized)
    assert client.post(f"/reports/{report_id}/reopen").status_code == 200
    assert client.patch(f"/reports/{report_id}/photos/{photo['id']}", json={"caption": "After Edit"}).status_code == 200
    assert upload(client, report_id, picture()).status_code == 201
    assert client.delete(f"/reports/{report_id}/photos/{photo['id']}").status_code == 204


def test_a_report_finalized_during_the_upload_is_refused(client, report_id, storage, monkeypatch):
    """The finalized check holds under the row lock: a finalize that lands while the photo is processed wins."""
    prepare = report_photos.prepare_photo

    def prepare_while_finalized(data):
        prepared = prepare(data)
        set_status(report_id, models.ReportStatus.finalized)
        return prepared

    monkeypatch.setattr(report_photos, "prepare_photo", prepare_while_finalized)
    resp = upload(client, report_id, picture())
    assert (resp.status_code, resp.json()) == (409, {"detail": FINALIZED})
    assert stored_files(storage) == [] and rows() == []


# ---------------------------------------------------------------------------------------------------- list


def test_the_list_is_in_the_order_the_photos_were_added(client, report_id):
    first, second, third = (added(client, report_id) for _ in range(3))
    other = new_report()
    added(client, other)
    listed = client.get(f"/reports/{report_id}/photos").json()
    assert [p["id"] for p in listed] == [first["id"], second["id"], third["id"]]
    assert all(set(p) == PHOTO_KEYS for p in listed)


def test_the_list_of_a_report_without_photos_is_empty(client, report_id):
    assert client.get(f"/reports/{report_id}/photos").json() == []


def test_the_list_of_a_missing_report_is_not_found(client, report_id):
    resp = client.get(f"/reports/{uuid.uuid4()}/photos")
    assert (resp.status_code, resp.json()["detail"]) == (404, "Report not found")


# ---------------------------------------------------------------------------------------------------- caption


def test_a_caption_is_trimmed_scrubbed_and_cleared(client, report_id):
    photo = added(client, report_id)
    url = f"/reports/{report_id}/photos/{photo['id']}"
    resp = client.patch(url, json={"caption": "  Seal worn, call 052-123-4567 or tech@example.org  "})
    assert resp.status_code == 200 and set(resp.json()) == PHOTO_KEYS
    caption = resp.json()["caption"]
    assert caption.startswith("Seal worn") and caption == caption.strip()
    assert "123-4567" not in caption and "example.org" not in caption
    assert client.get(f"/reports/{report_id}/photos").json()[0]["caption"] == caption
    for empty in ("", "   ", None):
        assert client.patch(url, json={"caption": empty}).json()["caption"] is None
    assert client.patch(url, json={"caption": "y" * 200}).json()["caption"] == "y" * 200


def test_the_caption_errors_come_in_order(client, report_id):
    photo = added(client, report_id)
    other = new_report()
    other_photo = added(client, other)
    long = "z" * 201
    resp = client.patch(f"/reports/{uuid.uuid4()}/photos/{photo['id']}", json={"caption": long})
    assert (resp.status_code, resp.json()["detail"]) == (404, "Report not found")
    resp = client.patch(f"/reports/{report_id}/photos/{uuid.uuid4()}", json={"caption": long})
    assert (resp.status_code, resp.json()["detail"]) == (404, "Photo not found")
    set_status(report_id, models.ReportStatus.finalized)
    # a photo of another report is "not found", before the finalized refusal
    resp = client.patch(f"/reports/{report_id}/photos/{other_photo['id']}", json={"caption": long})
    assert (resp.status_code, resp.json()["detail"]) == (404, "Photo not found")
    resp = client.patch(f"/reports/{report_id}/photos/{photo['id']}", json={"caption": long})
    assert (resp.status_code, resp.json()["detail"]) == (409, FINALIZED)
    set_status(report_id, models.ReportStatus.in_review)
    resp = client.patch(f"/reports/{report_id}/photos/{photo['id']}", json={"caption": long})
    assert (resp.status_code, resp.json()["detail"]) == (422, "A caption can be at most 200 characters.")


# ---------------------------------------------------------------------------------------------------- delete


def test_delete_removes_the_row_and_both_files(client, report_id, storage):
    keep = added(client, report_id)
    gone = added(client, report_id)
    resp = client.delete(f"/reports/{report_id}/photos/{gone['id']}")
    assert resp.status_code == 204 and resp.content == b""
    assert [r.id for r in rows()] == [uuid.UUID(keep["id"])]
    assert [p.name for p in stored_files(storage)] == sorted([f"{keep['id']}.jpg", f"{keep['id']}.thumb.jpg"])
    assert client.get(gone["file_url"]).status_code == 404


def test_the_delete_errors_come_in_order(client, report_id, storage):
    photo = added(client, report_id)
    other_photo = added(client, new_report())
    resp = client.delete(f"/reports/{uuid.uuid4()}/photos/{photo['id']}")
    assert (resp.status_code, resp.json()["detail"]) == (404, "Report not found")
    resp = client.delete(f"/reports/{report_id}/photos/{uuid.uuid4()}")
    assert (resp.status_code, resp.json()["detail"]) == (404, "Photo not found")
    set_status(report_id, models.ReportStatus.finalized)
    resp = client.delete(f"/reports/{report_id}/photos/{other_photo['id']}")
    assert (resp.status_code, resp.json()["detail"]) == (404, "Photo not found")
    resp = client.delete(f"/reports/{report_id}/photos/{photo['id']}")
    assert (resp.status_code, resp.json()["detail"]) == (409, FINALIZED)
    assert len(rows()) == 2 and len(stored_files(storage)) == 4


# ---------------------------------------------------------------------------------------------------- files


def _headers_are_private(resp) -> None:
    assert resp.headers["cache-control"] == "private, max-age=3600"  # AC-27
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["content-type"] == "image/jpeg"


def test_the_photo_is_served_inline_with_private_caching(client, report_id, storage):
    photo = added(client, report_id)
    resp = client.get(photo["file_url"])
    assert resp.status_code == 200
    _headers_are_private(resp)
    assert resp.headers["content-disposition"] == "inline"
    assert resp.content == (storage / str(report_id) / "photos" / f"{photo['id']}.jpg").read_bytes()
    with Image.open(io.BytesIO(resp.content)) as image:
        assert image.size == (photo["width"], photo["height"])


def test_the_download_is_named_by_serial_date_and_place(client, storage, switch_on):
    db = TestSessionLocal()
    try:
        instrument = db.scalars(select(models.Instrument).order_by(models.Instrument.id)).first()
        serial = report_photos._file_part(instrument.serial_number)
        report_id = new_report(instrument_id=instrument.id, report_date=date(2026, 11, 3))
    finally:
        db.close()
    added(client, report_id)
    second = added(client, report_id)
    resp = client.get(second["file_url"], params={"download": "true"})
    assert resp.status_code == 200
    _headers_are_private(resp)
    assert resp.headers["content-disposition"] == f'attachment; filename="{serial}-2026-11-03-photo-2.jpg"'


def test_the_thumbnail_is_small_with_the_same_headers(client, report_id):
    photo = added(client, report_id, picture(size=(1600, 1200)))
    resp = client.get(photo["thumbnail_url"])
    assert resp.status_code == 200
    _headers_are_private(resp)
    with Image.open(io.BytesIO(resp.content)) as image:
        assert max(image.size) == 320


@pytest.mark.parametrize("kind", ["file", "thumbnail"])
def test_a_missing_photo_or_file_is_not_found(client, report_id, storage, caplog, kind):
    resp = client.get(f"/report-photos/{uuid.uuid4()}/{kind}")
    assert (resp.status_code, resp.json()["detail"]) == (404, "Photo not found")
    photo = added(client, report_id)
    name = f"{photo['id']}.jpg" if kind == "file" else f"{photo['id']}.thumb.jpg"
    (storage / str(report_id) / "photos" / name).unlink()
    with caplog.at_level(logging.WARNING, logger="app.routers.report_photos"):
        resp = client.get(f"/report-photos/{photo['id']}/{kind}")
    assert (resp.status_code, resp.json()["detail"]) == (404, "Photo file is missing from storage")
    assert photo["id"] in caplog.text and str(storage) not in caplog.text


# ---------------------------------------------------------------------------------------------------- instrument delete


def _new_instrument(client, serial: str) -> str:
    resp = client.post("/instruments", json={"name": serial, "model": "LSRFortessa", "manufacturer": "TestCo",
                                              "serial_number": serial})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_deleting_an_instrument_removes_its_photo_rows_and_folders(client, storage, switch_on):
    """AC-28: DELETE /instruments/{id} removes the photo rows and each report's photos/ folder with the reports; the
    photos of another instrument's report stay."""
    doomed = _new_instrument(client, "PHOTO-DEL-1")
    kept = _new_instrument(client, "PHOTO-DEL-2")
    doomed_reports = [new_report(instrument_id=uuid.UUID(doomed)) for _ in range(2)]
    kept_report = new_report(instrument_id=uuid.UUID(kept))
    for report in doomed_reports:
        added(client, report)
    kept_photo = added(client, kept_report)
    assert all((storage / str(report) / "photos").is_dir() for report in doomed_reports)

    assert client.delete(f"/instruments/{doomed}").status_code == 204

    assert [str(photo.id) for photo in rows()] == [kept_photo["id"]]
    assert not any((storage / str(report)).exists() for report in doomed_reports)
    assert {p.name for p in stored_files(storage)} == {f"{kept_photo['id']}.jpg", f"{kept_photo['id']}.thumb.jpg"}
    assert client.get(kept_photo["file_url"]).status_code == 200


# ---------------------------------------------------------------------------------------------------- photo_count


def test_report_lists_carry_the_photo_count(client, storage, switch_on):
    """AC-10: the report history (GET /reports, also by instrument) and a single report show how many photos."""
    db = TestSessionLocal()
    try:
        instrument_id = db.scalars(select(models.Instrument.id).order_by(models.Instrument.id)).first()
    finally:
        db.close()
    with_photos = new_report(instrument_id=instrument_id)
    without = new_report(instrument_id=instrument_id)
    fill(with_photos, 3)
    counts = {item["id"]: item["photo_count"] for item in client.get("/reports").json()}
    assert counts == {str(with_photos): 3, str(without): 0}
    by_instrument = client.get("/reports", params={"instrument_id": str(instrument_id)}).json()
    assert {item["id"]: item["photo_count"] for item in by_instrument} == {str(with_photos): 3, str(without): 0}
    pages = [client.get("/reports", params={"instrument_id": str(instrument_id), "limit": 1, "offset": offset}).json()
             for offset in (0, 1)]
    assert {page[0]["id"]: page[0]["photo_count"] for page in pages} == {str(with_photos): 3, str(without): 0}
    assert client.get(f"/reports/{with_photos}").json()["photo_count"] == 3
    assert client.get(f"/reports/{with_photos}/item").json()["photo_count"] == 3
    assert client.get(f"/reports/{without}").json()["photo_count"] == 0
    assert client.post(f"/reports/{with_photos}/finalize").json()["photo_count"] == 3
    assert client.post(f"/reports/{with_photos}/reopen").json()["photo_count"] == 3


def test_the_photo_count_is_one_grouped_query_per_page(client, storage, switch_on):
    for _ in range(6):
        fill(new_report(), 2)
    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(test_engine, "before_cursor_execute", record)
    try:
        items = client.get("/reports", params={"limit": 5}).json()
    finally:
        event.remove(test_engine, "before_cursor_execute", record)
    assert [item["photo_count"] for item in items] == [2] * 5
    photo_queries = [s for s in statements if "report_photos" in s]
    assert len(photo_queries) == 1 and "GROUP BY" in photo_queries[0]


def test_the_photo_count_is_zero_when_there_are_none(client, storage, switch_on):
    new_report()
    assert [item["photo_count"] for item in client.get("/reports").json()] == [0]


# ---------------------------------------------------------------------------------------------------- logs


def test_logs_hold_ids_and_sizes_only(client, report_id, caplog):
    """AC-30: one line per upload and per delete, with the photo id, the report id, the size and server_blurred;
    never the caption, the bytes or a file name."""
    caption = "Marker caption quartz-lantern-91"
    with caplog.at_level(logging.DEBUG):
        photo = added(client, report_id)
        client.patch(f"/reports/{report_id}/photos/{photo['id']}", json={"caption": caption})
        client.get(f"/reports/{report_id}/photos")
        client.get(photo["file_url"], params={"download": "true"})
        client.delete(f"/reports/{report_id}/photos/{photo['id']}")
    lines = [r.getMessage() for r in caplog.records if r.name == "app.services.report_photos"]
    assert len(lines) == 2
    assert lines[0].startswith("Photo added:") and lines[1].startswith("Photo removed:")
    for line in lines:
        assert f"photo_id={photo['id']}" in line and f"report_id={report_id}" in line
        assert "size_bytes=" in line and "server_blurred=False" in line
    everything = "\n".join(r.getMessage() for r in caplog.records)
    assert "quartz-lantern" not in everything and ".jpg" not in everything and "photo-1" not in everything


def test_a_stored_path_outside_the_storage_root_is_not_served(client, report_id, storage):
    photo = added(client, report_id)
    db = TestSessionLocal()
    try:
        db.get(models.ReportPhoto, uuid.UUID(photo["id"])).stored_path = "../../outside.jpg"
        db.commit()
    finally:
        db.close()
    resp = client.get(photo["file_url"])
    assert (resp.status_code, resp.json()["detail"]) == (404, "Photo file is missing from storage")
