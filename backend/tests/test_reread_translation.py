"""Re-read translation rules (issue #643): the new translation is stored beside the one in force, and
the accepted one stays in force until the new one is accepted. Stub mode, invented data."""
from __future__ import annotations

from app import models

HEBREW = "hebrew_reread.pdf"


def _report_with_accepted_translation(client, run_worker):
    report = client.post("/reports", json={}).json()
    att = client.post(
        f"/reports/{report['id']}/attachments", files={"file": (HEBREW, b"%PDF-1.4 x", "application/pdf")}
    ).json()["id"]
    client.post(f"/attachments/{att}/translate")
    run_worker()
    first = client.get(f"/attachments/{att}/translation").json()
    client.post(f"/translations/{first['id']}/accept", json={"accepted_text": "Edited text, S.N Y1"})
    client.post(f"/attachments/{att}/classify")
    run_worker()
    current = client.get(f"/reports/{report['id']}").json()
    if current["template_id"] is None:
        instrument = client.get("/instruments").json()[0]
        template = client.get("/report-templates", params={"model": instrument["model"]}).json()[0]
        client.patch(
            f"/reports/{report['id']}/template",
            json={"instrument_id": instrument["id"], "template_id": template["id"]},
        )
    assert client.post(f"/attachments/{att}/extract").status_code == 202
    run_worker()
    return report["id"], att, first["id"]


def _reread_translate(client, run_worker, att):
    resp = client.post(f"/attachments/{att}/translate", json={"reread": True})
    assert resp.status_code == 202, resp.text
    run_worker()
    return client.get(f"/extraction-jobs/{resp.json()['id']}").json()


def _statuses(client, att):
    return {t["id"]: t["status"] for t in client.get(f"/attachments/{att}/translations").json()}


def test_a_reread_translation_waits_for_review_and_keeps_the_earlier_one_in_force(client, run_worker, db_session):
    from app.services.translation import accepted_text

    report_id, att, first_id = _report_with_accepted_translation(client, run_worker)
    job = _reread_translate(client, run_worker, att)
    assert job["status"] == "succeeded"

    statuses = _statuses(client, att)
    assert statuses[first_id] == "accepted"
    assert sorted(statuses.values()) == ["accepted", "pending_review"]
    new_id = next(i for i in statuses if i != first_id)
    assert client.get(f"/attachments/{att}/translation").json()["id"] == new_id  # shown for review
    assert client.post(f"/attachments/{att}/extract", json={"preview": True}).status_code == 409  # gate

    db_session.expire_all()
    assert accepted_text(db_session.get(models.Attachment, att)) == "Edited text, S.N Y1"
    assert client.get(f"/reports/{report_id}").json()["status"] == "extracted"


def test_accepting_the_new_translation_supersedes_the_earlier_one(client, run_worker):
    report_id, att, first_id = _report_with_accepted_translation(client, run_worker)
    _reread_translate(client, run_worker, att)
    new_id = next(i for i in _statuses(client, att) if i != first_id)
    assert client.post(f"/translations/{new_id}/accept").status_code == 200
    statuses = _statuses(client, att)
    assert statuses[first_id] == "superseded" and statuses[new_id] == "accepted"
    assert client.post(f"/attachments/{att}/extract", json={"preview": True}).status_code == 202


def test_discarding_the_new_translation_keeps_the_earlier_one_and_marks_it_superseded(client, run_worker, db_session):
    from app.services.translation import accepted_text

    report_id, att, first_id = _report_with_accepted_translation(client, run_worker)
    _reread_translate(client, run_worker, att)
    new_id = next(i for i in _statuses(client, att) if i != first_id)
    body = client.post(f"/translations/{new_id}/discard").json()
    assert body["status"] == "superseded"
    assert _statuses(client, att)[first_id] == "accepted"
    assert client.get(f"/attachments/{att}/translation").json()["id"] == first_id
    db_session.expire_all()
    assert accepted_text(db_session.get(models.Attachment, att)) == "Edited text, S.N Y1"
    assert client.post(f"/attachments/{att}/extract", json={"preview": True}).status_code == 202


def test_cancel_after_accepting_keeps_the_new_translation(client, run_worker, db_session):
    """Owner decision D-6: the accepted translation takes effect when accepted; cancelling the re-read
    afterwards drops only the field choices."""
    from app.services.translation import accepted_text

    report_id, att, first_id = _report_with_accepted_translation(client, run_worker)
    _reread_translate(client, run_worker, att)
    new_id = next(i for i in _statuses(client, att) if i != first_id)
    client.post(f"/translations/{new_id}/accept", json={"accepted_text": "New accepted text"})
    preview = client.post(f"/attachments/{att}/extract", json={"preview": True}).json()
    client.post(f"/extraction-jobs/{preview['id']}/cancel")  # Cancel: never calls apply
    db_session.expire_all()
    assert accepted_text(db_session.get(models.Attachment, att)) == "New accepted text"


def test_a_reread_that_finds_no_hebrew_is_history_only(client, run_worker):
    report_id, att, first_id = _report_with_accepted_translation(client, run_worker)
    # The same stub decides Hebrew from the file name, so make the attachment look English to it.
    import app.worker as worker

    original = worker.run_translate
    worker.run_translate = lambda attachment, include_pages: None
    try:
        _reread_translate(client, run_worker, att)
    finally:
        worker.run_translate = original
    statuses = _statuses(client, att)
    assert statuses[first_id] == "accepted"
    assert sorted(statuses.values()) == ["accepted", "superseded"]
    assert client.get(f"/attachments/{att}/translation").json()["id"] == first_id


def test_reread_translate_error_order(client, run_worker, db_session):
    import uuid

    report_id, att, _ = _report_with_accepted_translation(client, run_worker)
    assert client.post(f"/attachments/{uuid.uuid4()}/translate", json={"reread": True}).status_code == 404

    report = db_session.get(models.Report, report_id)
    report.status = models.ReportStatus.draft
    db_session.commit()
    not_in_review = client.post(f"/attachments/{att}/translate", json={"reread": True})
    assert not_in_review.status_code == 409 and "in review" in not_in_review.json()["detail"]
    report.status = models.ReportStatus.in_review
    db_session.commit()

    extract = client.post(f"/attachments/{att}/extract", json={"preview": True})
    assert extract.status_code == 202
    busy = client.post(f"/attachments/{att}/translate", json={"reread": True})
    assert busy.status_code == 409 and "already being read" in busy.json()["detail"]
    client.post(f"/extraction-jobs/{extract.json()['id']}/cancel")

    assert client.post(f"/attachments/{att}/translate", json={"reread": True}).status_code == 202
    again = client.post(f"/attachments/{att}/translate", json={"reread": True})
    assert again.status_code == 409 and "translation of this document is already in progress" in again.json()["detail"]


def test_a_reread_translate_counts_against_the_job_limits(client, run_worker, monkeypatch):
    from app.config import get_settings

    report_id, att, _ = _report_with_accepted_translation(client, run_worker)
    monkeypatch.setattr(get_settings(), "daily_job_cap", 1)
    assert client.post(f"/attachments/{att}/translate", json={"reread": True}).status_code == 429


def test_a_normal_translate_still_supersedes_the_earlier_one(client, run_worker):
    report = client.post("/reports", json={}).json()
    att = client.post(
        f"/reports/{report['id']}/attachments", files={"file": (HEBREW, b"%PDF-1.4 x", "application/pdf")}
    ).json()["id"]
    for _ in range(2):
        client.post(f"/attachments/{att}/translate")
        run_worker()
    assert sorted(_statuses(client, att).values()) == ["pending_review", "superseded"]


def test_storing_a_reread_translation_supersedes_an_earlier_pending_reread(client, run_worker, db_session):
    """The guard allows a second re-read translate once the first finished and still waits for review."""
    report_id, att, first_id = _report_with_accepted_translation(client, run_worker)
    _reread_translate(client, run_worker, att)
    pending_id = next(i for i in _statuses(client, att) if i != first_id)
    _reread_translate(client, run_worker, att)
    statuses = _statuses(client, att)
    assert statuses[first_id] == "accepted" and statuses[pending_id] == "superseded"
    assert sorted(statuses.values()) == ["accepted", "pending_review", "superseded"]
