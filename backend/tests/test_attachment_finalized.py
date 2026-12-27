"""POST /reports/{id}/attachments on a finalized report (SL-174, issue #504; docs/features/report-photos/API.md,
"POST /reports/{report_id}/attachments (changed, SL-174)"): 409 before the file is read, nothing stored, no job;
the unknown-report 404 comes first; after Edit reopens the report the upload works again.

Placeholder PDF bytes and invented names only."""
from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app import models
from app.config import get_settings
from app.routers import attachments as attachment_routes
from tests.conftest import TestSessionLocal

FINALIZED = "This report is finalized. Press Edit to reopen it before adding documents."
PDF_BYTES = b"%PDF-1.4 placeholder scan for the finalized-report test"


@pytest.fixture
def storage(monkeypatch, tmp_path):
    root = tmp_path / "attachments"
    monkeypatch.setattr(get_settings(), "attachment_storage_dir", str(root))
    return root


def new_report(status: models.ReportStatus) -> uuid.UUID:
    db = TestSessionLocal()
    try:
        report = models.Report(status=status, extracted_fields={})
        db.add(report)
        db.commit()
        return report.id
    finally:
        db.close()


def upload(client, report_id, data: bytes = PDF_BYTES):
    return client.post(
        f"/reports/{report_id}/attachments", files={"file": ("invented_scan.pdf", data, "application/pdf")}
    )


def count(model) -> int:
    db = TestSessionLocal()
    try:
        return db.scalar(select(func.count()).select_from(model)) or 0
    finally:
        db.close()


def stored_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file()) if root.exists() else []


def test_a_finalized_report_refuses_a_document_and_stores_nothing(client, storage, monkeypatch):
    report_id = new_report(models.ReportStatus.finalized)
    # The refusal comes before the file is read: neither the type check nor the store is reached.
    monkeypatch.setattr(attachment_routes, "detect_media_type", lambda data: pytest.fail("the file was read"))
    monkeypatch.setattr(attachment_routes, "store_attachment", lambda *a, **k: pytest.fail("a file was stored"))

    resp = upload(client, report_id)

    assert (resp.status_code, resp.json()) == (409, {"detail": FINALIZED})
    assert count(models.Attachment) == 0 and count(models.ExtractionJob) == 0
    assert stored_files(storage) == []
    db = TestSessionLocal()
    try:
        report = db.get(models.Report, report_id)
        assert report.status == models.ReportStatus.finalized
    finally:
        db.close()


def test_the_finalized_refusal_comes_before_the_file_checks(client, storage, monkeypatch):
    """An empty file, a wrong type or an oversized file on a finalized report still gets the 409; each of them gets
    its own error on a report that is not finalized."""
    monkeypatch.setattr(get_settings(), "max_pdf_upload_bytes", 1000)
    finalized, open_report = new_report(models.ReportStatus.finalized), new_report(models.ReportStatus.in_review)
    for data, own_code in ((b"", 422), (b"\x00\x01\x02 not a document type", 415), (b"%PDF-1.4" + b"\0" * 2000, 413)):
        resp = upload(client, finalized, data)
        assert (resp.status_code, resp.json()["detail"]) == (409, FINALIZED)
        assert upload(client, open_report, data).status_code == own_code
    assert count(models.Attachment) == 0 and stored_files(storage) == []


def test_an_unknown_report_is_not_found_before_anything_else(client, storage):
    resp = upload(client, uuid.uuid4())
    assert (resp.status_code, resp.json()["detail"]) == (404, "Report not found")
    assert count(models.Attachment) == 0 and stored_files(storage) == []


@pytest.mark.parametrize(
    "status",
    [models.ReportStatus.draft, models.ReportStatus.classified, models.ReportStatus.extracted,
     models.ReportStatus.in_review],
)
def test_a_report_that_is_not_finalized_takes_a_document(client, storage, status):
    report_id = new_report(status)
    assert upload(client, report_id).status_code == 201
    assert count(models.Attachment) == 1


def test_after_reopen_the_upload_works(client, storage):
    report_id = new_report(models.ReportStatus.finalized)
    assert upload(client, report_id).status_code == 409

    reopened = client.post(f"/reports/{report_id}/reopen")
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["status"] == "in_review"

    resp = upload(client, report_id)
    assert resp.status_code == 201, resp.text
    assert resp.json()["report_id"] == str(report_id)
    assert count(models.Attachment) == 1 and len(stored_files(storage)) == 1
    assert count(models.ExtractionJob) == 0  # an upload never starts a job by itself


def test_the_contract_lists_the_finalized_refusal():
    from app.main import app

    operation = app.openapi()["paths"]["/reports/{report_id}/attachments"]["post"]
    assert FINALIZED in operation["responses"]["409"]["description"]
