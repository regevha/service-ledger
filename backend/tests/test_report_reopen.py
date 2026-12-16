"""SL-172 (issue #504): a finalized report is locked on the server; POST /reports/{id}/reopen unlocks it."""
from __future__ import annotations

import uuid

import pytest

from app import models

FINALIZED_MSG = "This report is finalized. Press Edit to reopen it before changing it."


def _make(db, status=models.ReportStatus.finalized, fields=None):
    """A report on a seeded instrument and template, written straight to the database."""
    instrument = db.query(models.Instrument).first()
    template = db.query(models.ReportTemplate).filter(models.ReportTemplate.report_type == models.ReportType.repair).first()
    report = models.Report(
        instrument_id=instrument.id,
        template_id=template.id,
        status=status,
        extracted_fields=fields if fields is not None else {"fault_description": "original wording"},
    )
    db.add(report)
    db.commit()
    return str(report.id)


def _finalized(client, db):
    """A report finalized through the API, so it carries a finalized_at."""
    rid = _make(db, status=models.ReportStatus.in_review)
    res = client.post(f"/reports/{rid}/finalize")
    assert res.status_code == 200, res.text
    assert res.json()["finalized_at"] is not None
    return rid, res.json()


def test_reopen_moves_a_finalized_report_to_in_review_and_clears_finalized_at(client, db_session):
    rid, _ = _finalized(client, db_session)
    res = client.post(f"/reports/{rid}/reopen")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["id"] == rid
    assert body["status"] == "in_review"
    assert body["finalized_at"] is None
    stored = client.get(f"/reports/{rid}").json()
    assert stored["status"] == "in_review" and stored["finalized_at"] is None


def test_finalizing_again_after_reopen_sets_a_new_finalized_at(client, db_session):
    rid, first = _finalized(client, db_session)
    assert client.post(f"/reports/{rid}/reopen").status_code == 200
    again = client.post(f"/reports/{rid}/finalize")
    assert again.status_code == 200, again.text
    body = again.json()
    assert body["status"] == "finalized"
    assert body["finalized_at"] is not None
    assert body["finalized_at"] > first["finalized_at"]


def test_reopen_of_an_in_review_report_returns_it_unchanged(client, db_session):
    rid = _make(db_session, status=models.ReportStatus.in_review)
    before = client.get(f"/reports/{rid}").json()
    res = client.post(f"/reports/{rid}/reopen")
    assert res.status_code == 200, res.text
    assert res.json() == before
    # A second reopen (a retry) is not an error either.
    rid2, _ = _finalized(client, db_session)
    assert client.post(f"/reports/{rid2}/reopen").status_code == 200
    assert client.post(f"/reports/{rid2}/reopen").json()["status"] == "in_review"


@pytest.mark.parametrize("status", [models.ReportStatus.draft, models.ReportStatus.classified, models.ReportStatus.extracted])
def test_reopen_of_a_report_that_is_not_finalized_is_409(client, db_session, status):
    rid = _make(db_session, status=status)
    res = client.post(f"/reports/{rid}/reopen")
    assert res.status_code == 409
    assert res.json()["detail"] == "Only a finalized report can be reopened."
    assert client.get(f"/reports/{rid}").json()["status"] == status.value


def test_reopen_of_an_unknown_report_is_404(client):
    res = client.post(f"/reports/{uuid.uuid4()}/reopen")
    assert res.status_code == 404
    assert res.json()["detail"] == "Report not found"


@pytest.mark.parametrize(
    "body",
    [
        {"extracted_fields": {"fault_description": "changed wording"}},
        {"service_actions": "Someone else's wording"},
        # Invalid too: the finalized check comes first, so this is 409, not 422.
        {"extracted_fields": None},
    ],
)
def test_fields_patch_on_a_finalized_report_is_409_and_changes_nothing(client, db_session, body):
    rid, _ = _finalized(client, db_session)
    before = client.get(f"/reports/{rid}").json()
    res = client.patch(f"/reports/{rid}/fields", json=body)
    assert res.status_code == 409
    assert res.json()["detail"] == FINALIZED_MSG
    assert client.get(f"/reports/{rid}").json() == before


def test_fields_patch_on_an_unknown_report_is_still_404(client):
    res = client.patch(f"/reports/{uuid.uuid4()}/fields", json={"service_actions": "Someone else's wording"})
    assert res.status_code == 404


def test_fields_patch_after_reopen_works(client, db_session):
    rid, _ = _finalized(client, db_session)
    assert client.post(f"/reports/{rid}/reopen").status_code == 200
    res = client.patch(f"/reports/{rid}/fields", json={"extracted_fields": {"fault_description": "changed wording"}})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["extracted_fields"]["fault_description"] == "changed wording"
    assert body["status"] == "in_review"


def test_a_reopened_report_leaves_finalized_listings_until_finalized_again(client, db_session):
    rid, _ = _finalized(client, db_session)

    def finalized_ids():
        res = client.get("/reports", params={"status": "finalized"})
        assert res.status_code == 200, res.text
        return [r["id"] for r in res.json()]

    def search_ids(q):
        # Free-text search covers finalized reports only.
        return [r["id"] for r in client.get("/reports", params={"q": q}).json()]

    assert finalized_ids() == [rid]
    assert search_ids("original") == [rid]

    assert client.post(f"/reports/{rid}/reopen").status_code == 200
    assert finalized_ids() == []
    assert search_ids("original") == []

    assert client.post(f"/reports/{rid}/finalize").status_code == 200
    assert finalized_ids() == [rid]
    assert search_ids("original") == [rid]
