"""Re-read preview and apply (issue #643): the extract job with `preview`, the apply endpoint, and what
must not change while a preview runs. Stub mode, invented data."""
from __future__ import annotations

from app import models
from app.services.extraction import ExtractionResult

PDF = ("scan.pdf", b"%PDF-1.4 x", "application/pdf")


def _extracted_report(client, run_worker, filename="scan.pdf"):
    """A report whose first reading is done: status `extracted`."""
    report = client.post("/reports", json={}).json()
    attachment = client.post(
        f"/reports/{report['id']}/attachments", files={"file": (filename, b"%PDF-1.4 x", "application/pdf")}
    ).json()
    client.post(f"/attachments/{attachment['id']}/classify")
    run_worker()
    current = client.get(f"/reports/{report['id']}").json()
    if current["template_id"] is None:
        instrument = client.get("/instruments").json()[0]
        template = client.get("/report-templates", params={"model": instrument["model"]}).json()[0]
        client.patch(
            f"/reports/{report['id']}/template",
            json={"instrument_id": instrument["id"], "template_id": template["id"]},
        )
    assert client.post(f"/attachments/{attachment['id']}/extract").status_code == 202
    run_worker()
    return report["id"], attachment["id"]


def _preview(client, run_worker, attachment_id):
    resp = client.post(f"/attachments/{attachment_id}/extract", json={"preview": True})
    assert resp.status_code == 202, resp.text
    run_worker()
    return client.get(f"/extraction-jobs/{resp.json()['id']}").json()


def _new_reading(monkeypatch, fields, report_date=None, boxes=None):
    monkeypatch.setattr(
        "app.worker.run_extract",
        lambda attachment, template: ExtractionResult(dict(fields), {k: 0.9 for k in fields}, report_date, boxes),
    )


def _snapshot(client, report_id):
    return client.get(f"/reports/{report_id}").json()


def _stored(db_session, report_id):
    """The report columns the API does not show (first reading, boxes), straight from the database."""
    db_session.expire_all()
    report = db_session.get(models.Report, report_id)
    return {
        "extracted_fields": report.extracted_fields,
        "original_fields": report.original_fields,
        "report_date": report.report_date,
        "status": report.status,
        "finalized_at": report.finalized_at,
        "field_boxes": report.field_boxes,
    }


def test_a_preview_changes_nothing_on_the_report(client, run_worker, monkeypatch, db_session):
    report_id, att = _extracted_report(client, run_worker)
    client.patch(f"/reports/{report_id}/fields", json={"extracted_fields": {"remarks": "my correction"}})
    before = _stored(db_session, report_id)
    _new_reading(monkeypatch, {"remarks": "new reading", "extra": "x"}, None)

    job = _preview(client, run_worker, att)

    assert job["status"] == "succeeded"
    assert job["preview"]["fields"] == {"remarks": "new reading", "extra": "x"}
    assert job["preview"]["applied_at"] is None
    assert job["field_confidences"]["remarks"] == 0.9
    assert _stored(db_session, report_id) == before


def test_only_a_preview_job_has_preview_output(client, run_worker):
    report_id, att = _extracted_report(client, run_worker)
    normal = client.post(f"/attachments/{att}/extract").json()
    run_worker()
    assert client.get(f"/extraction-jobs/{normal['id']}").json()["preview"] is None


def test_the_preview_date_is_kept_and_report_date_stays(client, run_worker, monkeypatch):
    from datetime import date

    report_id, att = _extracted_report(client, run_worker)
    before = _snapshot(client, report_id)["report_date"]
    _new_reading(monkeypatch, {"remarks": "r"}, date(2025, 3, 4))
    job = _preview(client, run_worker, att)
    assert job["preview"]["report_date"] == "2025-03-04"
    assert _snapshot(client, report_id)["report_date"] == before


def test_apply_writes_only_the_chosen_fields_and_the_date(client, run_worker, monkeypatch, db_session):
    from datetime import date

    report_id, att = _extracted_report(client, run_worker)
    client.patch(f"/reports/{report_id}/fields", json={"extracted_fields": {"remarks": "mine", "other": "mine too"}})
    before = _stored(db_session, report_id)
    _new_reading(monkeypatch, {"remarks": "new", "other": "new too"}, date(2025, 3, 4))
    job = _preview(client, run_worker, att)

    resp = client.post(f"/extraction-jobs/{job['id']}/apply", json={"fields": ["remarks", "report_date"]})

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["extracted_fields"]["remarks"] == "new"
    assert body["extracted_fields"]["other"] == "mine too"
    assert body["report_date"] == "2025-03-04"
    assert body["status"] == "in_review" and body["finalized_at"] is None
    assert _stored(db_session, report_id)["original_fields"] == before["original_fields"]
    assert client.get(f"/extraction-jobs/{job['id']}").json()["preview"]["applied_at"] is not None


def test_apply_takes_the_boxes_of_the_chosen_fields_only(client, run_worker, monkeypatch, db_session):
    report_id, att = _extracted_report(client, run_worker)
    box = {"page": 1, "x": 0.1, "y": 0.2, "w": 0.3, "h": 0.1}
    _new_reading(monkeypatch, {"remarks": "new", "other": "n"}, None, {"remarks": box, "other": box})
    job = _preview(client, run_worker, att)
    assert client.post(f"/extraction-jobs/{job['id']}/apply", json={"fields": ["remarks"]}).status_code == 200
    boxes = _stored(db_session, report_id)["field_boxes"]["boxes"]
    assert boxes["remarks"] == box and "other" not in boxes


def test_apply_errors_in_the_contract_order(client, run_worker, monkeypatch, db_session):
    import uuid

    report_id, att = _extracted_report(client, run_worker)
    _new_reading(monkeypatch, {"remarks": "new"}, None)

    assert client.post(f"/extraction-jobs/{uuid.uuid4()}/apply", json={"fields": []}).status_code == 404  # before 422
    normal = client.post(f"/attachments/{att}/extract").json()
    run_worker()
    not_preview = client.post(f"/extraction-jobs/{normal['id']}/apply", json={"fields": ["remarks"]})
    assert not_preview.status_code == 409 and "not a finished re-read" in not_preview.json()["detail"]

    job = _preview(client, run_worker, att)
    apply = f"/extraction-jobs/{job['id']}/apply"
    # Emptiness, duplicates and unknown names are 422, after the state checks.
    assert client.post(apply, json={"fields": []}).status_code == 422
    assert client.post(apply, json={"fields": ["remarks", "remarks"]}).status_code == 422
    assert client.post(apply, json={"fields": ["no_such"]}).status_code == 422
    assert client.post(apply, json={"fields": ["report_date"]}).status_code == 422  # preview found no date

    # Template changed since the re-read: 409.
    report = db_session.get(models.Report, report_id)
    queued_template = report.template_id
    other = db_session.query(models.ReportTemplate).filter(models.ReportTemplate.id != queued_template).first()
    report.template_id = other.id
    db_session.commit()
    changed = client.post(apply, json={"fields": []})
    assert changed.status_code == 409 and "template changed" in changed.json()["detail"]
    report.template_id = queued_template

    # Not in review (draft), finalized: 409, finalized wording first.
    report.status = models.ReportStatus.draft
    db_session.commit()
    draft = client.post(apply, json={"fields": []})
    assert draft.status_code == 409 and "in review" in draft.json()["detail"]
    report.status = models.ReportStatus.finalized
    db_session.commit()
    final = client.post(apply, json={"fields": []})
    assert final.status_code == 409 and "Press Edit" in final.json()["detail"]
    report.status = models.ReportStatus.in_review
    db_session.commit()

    assert client.post(apply, json={"fields": ["remarks"]}).status_code == 200
    again = client.post(apply, json={"fields": ["remarks"]})
    assert again.status_code == 409 and "already applied" in again.json()["detail"]


def test_a_failed_preview_cannot_be_applied(client, run_worker, monkeypatch):
    report_id, att = _extracted_report(client, run_worker)
    resp = client.post(f"/attachments/{att}/extract", json={"preview": True}).json()
    client.post(f"/extraction-jobs/{resp['id']}/cancel")
    assert client.post(f"/extraction-jobs/{resp['id']}/apply", json={"fields": ["remarks"]}).status_code == 409


def test_extract_and_translate_stay_refused_on_a_finalized_report(client, run_worker):
    report_id, att = _extracted_report(client, run_worker)
    assert client.post(f"/reports/{report_id}/finalize").status_code == 200
    for body in ({"preview": True}, None):
        resp = client.post(f"/attachments/{att}/extract", json=body)
        assert resp.status_code == 409 and "finalized" in resp.json()["detail"]
    resp = client.post(f"/attachments/{att}/translate", json={"reread": True})
    assert resp.status_code == 409 and "finalized" in resp.json()["detail"]


def test_a_reread_after_edit_reopens_a_finalized_report(client, run_worker, monkeypatch):
    report_id, att = _extracted_report(client, run_worker)
    client.post(f"/reports/{report_id}/finalize")
    client.post(f"/reports/{report_id}/reopen")
    _new_reading(monkeypatch, {"remarks": "after reopen"}, None)
    job = _preview(client, run_worker, att)
    assert job["status"] == "succeeded"
    body = client.post(f"/extraction-jobs/{job['id']}/apply", json={"fields": ["remarks"]}).json()
    assert body["status"] == "in_review" and body["finalized_at"] is None
    assert client.post(f"/reports/{report_id}/finalize").json()["finalized_at"] is not None


def test_a_preview_needs_a_report_in_review(client, run_worker, db_session):
    report_id, att = _extracted_report(client, run_worker)
    db_session.get(models.Report, report_id).status = models.ReportStatus.draft
    db_session.commit()
    resp = client.post(f"/attachments/{att}/extract", json={"preview": True})
    assert resp.status_code == 409 and resp.json()["detail"] == "A re-read works only on a report in review."


def test_a_second_preview_is_refused_while_one_is_in_flight(client, run_worker):
    report_id, att = _extracted_report(client, run_worker)
    first = client.post(f"/attachments/{att}/extract", json={"preview": True})
    assert first.status_code == 202
    second = client.post(f"/attachments/{att}/extract", json={"preview": True})
    assert second.status_code == 409 and "already being read" in second.json()["detail"]
    # A normal extract is refused too while a preview runs (it never hands back the preview job).
    assert client.post(f"/attachments/{att}/extract").status_code == 409


def test_job_limits_still_apply_to_a_preview(client, run_worker, monkeypatch):
    from app.config import get_settings

    report_id, att = _extracted_report(client, run_worker)
    monkeypatch.setattr(get_settings(), "daily_job_cap", 1)
    resp = client.post(f"/attachments/{att}/extract", json={"preview": True})
    assert resp.status_code == 429


def test_a_template_change_while_the_preview_runs_fails_the_job(client, run_worker, monkeypatch, db_session):
    from app.db import SessionLocal

    report_id, att = _extracted_report(client, run_worker)
    job = client.post(f"/attachments/{att}/extract", json={"preview": True}).json()

    def reading(attachment, template):
        with SessionLocal() as other:
            report = other.get(models.Report, report_id)
            report.template_snapshot = {"changed": True}
            other.commit()
        return ExtractionResult({"remarks": "x"}, {}, None)

    monkeypatch.setattr("app.worker.run_extract", reading)
    run_worker()
    done = client.get(f"/extraction-jobs/{job['id']}").json()
    assert done["status"] == "failed" and done["preview"] is None


def test_accuracy_ignores_preview_jobs(client, run_worker, monkeypatch, db_session):
    from app.services.read_accuracy import _latest_reads

    report_id, att = _extracted_report(client, run_worker)
    first = db_session.query(models.ExtractionJob).filter_by(kind=models.ExtractionJobKind.extract).one()
    _new_reading(monkeypatch, {"remarks": "new"}, None)
    preview = _preview(client, run_worker, att)
    assert preview["status"] == "succeeded"
    db_session.expire_all()
    latest = _latest_reads(db_session, [db_session.get(models.Report, report_id).id])
    assert [job.id for job in latest.values()] == [first.id]


def test_a_normal_extract_still_writes_the_report(client, run_worker, monkeypatch, db_session):
    report_id, att = _extracted_report(client, run_worker)
    _new_reading(monkeypatch, {"remarks": "normal"}, None)
    client.post(f"/attachments/{att}/extract")
    run_worker()
    stored = _stored(db_session, report_id)
    assert stored["extracted_fields"] == {"remarks": "normal"} and stored["original_fields"] == {"remarks": "normal"}


def test_a_normal_extract_is_refused_while_a_preview_runs(client, run_worker):
    report_id, att = _extracted_report(client, run_worker)
    assert client.post(f"/attachments/{att}/extract", json={"preview": True}).status_code == 202
    resp = client.post(f"/attachments/{att}/extract")
    assert resp.status_code == 409 and "already being read" in resp.json()["detail"]


def test_finalizing_while_a_preview_runs_fails_the_job_and_writes_nothing(client, run_worker, monkeypatch, db_session):
    from app.db import SessionLocal

    report_id, att = _extracted_report(client, run_worker)
    before = _stored(db_session, report_id)
    job = client.post(f"/attachments/{att}/extract", json={"preview": True}).json()

    def reading(attachment, template):
        with SessionLocal() as other:
            report = other.get(models.Report, report_id)
            report.status = models.ReportStatus.finalized
            other.commit()
        return ExtractionResult({"remarks": "late"}, {}, None)

    monkeypatch.setattr("app.worker.run_extract", reading)
    run_worker()
    done = client.get(f"/extraction-jobs/{job['id']}").json()
    assert done["status"] == "failed" and done["preview"] is None
    after = _stored(db_session, report_id)
    assert after["extracted_fields"] == before["extracted_fields"] and after["original_fields"] == before["original_fields"]
    assert client.post(f"/extraction-jobs/{job['id']}/apply", json={"fields": ["remarks"]}).status_code == 409


def test_a_worker_failed_preview_cannot_be_applied(client, run_worker, monkeypatch):
    from app.services.extraction import ExtractionError

    report_id, att = _extracted_report(client, run_worker)

    def boom(attachment, template):
        raise ExtractionError("model refused")

    monkeypatch.setattr("app.worker.run_extract", boom)
    job = client.post(f"/attachments/{att}/extract", json={"preview": True}).json()
    run_worker()
    assert client.get(f"/extraction-jobs/{job['id']}").json()["status"] == "failed"
    resp = client.post(f"/extraction-jobs/{job['id']}/apply", json={"fields": ["remarks"]})
    assert resp.status_code == 409 and "not a finished re-read" in resp.json()["detail"]


def test_applying_a_date_before_the_fault_date_on_a_repair_report_is_refused(client, run_worker, monkeypatch, db_session):
    from datetime import date

    report_id, att = _extracted_report(client, run_worker)
    report = db_session.get(models.Report, report_id)
    repair = db_session.query(models.ReportTemplate).filter(models.ReportTemplate.report_type == models.ReportType.repair).first()
    report.template_id = repair.id
    report.fault_noticed_date = date(2025, 5, 10)
    report.fault_noticed_half = "am"
    report.service_end_half = "pm"
    report.report_date = date(2025, 5, 12)
    db_session.commit()
    _new_reading(monkeypatch, {"remarks": "new"}, date(2025, 5, 1))
    job = _preview(client, run_worker, att)
    assert job["status"] == "succeeded", job

    resp = client.post(f"/extraction-jobs/{job['id']}/apply", json={"fields": ["remarks", "report_date"]})

    assert resp.status_code == 422 and "after the service date" in resp.json()["detail"]
    stored = _stored(db_session, report_id)
    assert stored["report_date"] == date(2025, 5, 12) and stored["extracted_fields"].get("remarks") != "new"
    # Taking only a field, not the date, is still allowed.
    assert client.post(f"/extraction-jobs/{job['id']}/apply", json={"fields": ["remarks"]}).status_code == 200
