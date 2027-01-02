"""Daily job cap and the per-document failed-attempt limit (HTTP 429)."""
from datetime import datetime, timedelta, timezone

from app import models
from app.config import get_settings


def _upload(client, name="scan.pdf"):
    report = client.post("/reports", json={}).json()
    att = client.post(f"/reports/{report['id']}/attachments", files={"file": (name, b"%PDF-1.4 fake", "application/pdf")})
    assert att.status_code == 201, att.text
    return att.json()["id"]


def _add_jobs(db_session, att, n, *, status, kind=models.ExtractionJobKind.classify, age=timedelta(0), error=None):
    import uuid

    for _ in range(n):
        db_session.add(
            models.ExtractionJob(
                attachment_id=uuid.UUID(att),
                kind=kind,
                status=status,
                error_message=error,
                started_at=datetime.now(timezone.utc) - age,
            )
        )
    db_session.commit()


def test_daily_cap_blocks_new_jobs_of_every_kind(client, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "daily_job_cap", 5)
    att = _upload(client)
    other = _upload(client, "other.pdf")
    _add_jobs(db_session, other, 5, status=models.ExtractionJobStatus.succeeded)
    for path in ("classify", "translate"):
        resp = client.post(f"/attachments/{att}/{path}")
        assert resp.status_code == 429, path
        assert "daily limit of 5" in resp.json()["detail"]


def test_jobs_older_than_a_day_do_not_count(client, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "daily_job_cap", 5)
    att = _upload(client)
    _add_jobs(db_session, att, 5, status=models.ExtractionJobStatus.succeeded, age=timedelta(hours=25))
    assert client.post(f"/attachments/{att}/classify").status_code == 202


def test_jobs_cancelled_unsent_do_not_count(client, db_session, monkeypatch):
    from app.services.job_limits import CANCELLED_UNSENT

    monkeypatch.setattr(get_settings(), "daily_job_cap", 5)
    att = _upload(client)
    _add_jobs(db_session, att, 5, status=models.ExtractionJobStatus.failed, error=CANCELLED_UNSENT)
    assert client.post(f"/attachments/{att}/classify").status_code == 202


def test_cap_of_zero_turns_the_limit_off(client, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "daily_job_cap", 0)
    att = _upload(client)
    _add_jobs(db_session, att, 80, status=models.ExtractionJobStatus.succeeded)
    assert client.post(f"/attachments/{att}/classify").status_code == 202


def test_third_failure_blocks_the_fourth_attempt(client, db_session):
    att = _upload(client)
    _add_jobs(db_session, att, 2, status=models.ExtractionJobStatus.failed, error="unreadable")
    assert client.post(f"/attachments/{att}/classify").status_code == 202  # third attempt still allowed
    db_session.query(models.ExtractionJob).filter_by(status=models.ExtractionJobStatus.pending).delete()
    db_session.commit()
    _add_jobs(db_session, att, 1, status=models.ExtractionJobStatus.failed, error="unreadable")
    resp = client.post(f"/attachments/{att}/classify")
    assert resp.status_code == 429
    assert "failed 3 times" in resp.json()["detail"]


def test_failures_are_counted_per_kind_and_per_document(client, db_session):
    att = _upload(client)
    other = _upload(client, "other.pdf")
    _add_jobs(db_session, att, 3, status=models.ExtractionJobStatus.failed, error="unreadable")
    assert client.post(f"/attachments/{att}/classify").status_code == 429
    assert client.post(f"/attachments/{att}/translate").status_code == 202
    assert client.post(f"/attachments/{other}/classify").status_code == 202


def test_returning_the_running_job_is_not_limited(client, db_session, monkeypatch):
    att = _upload(client)
    first = client.post(f"/attachments/{att}/classify").json()
    monkeypatch.setattr(get_settings(), "daily_job_cap", 1)
    again = client.post(f"/attachments/{att}/classify")
    assert again.status_code == 202 and again.json()["id"] == first["id"]


def test_jobs_marked_as_not_calling_the_model_do_not_count(client, db_session, monkeypatch):
    import uuid

    monkeypatch.setattr(get_settings(), "daily_job_cap", 5)
    att = _upload(client)
    for _ in range(5):
        db_session.add(
            models.ExtractionJob(
                attachment_id=uuid.UUID(att),
                kind=models.ExtractionJobKind.translate,
                status=models.ExtractionJobStatus.succeeded,
                params={"model_called": False},
                started_at=datetime.now(timezone.utc),
            )
        )
    db_session.commit()
    assert client.post(f"/attachments/{att}/classify").status_code == 202


def test_a_job_that_did_call_the_model_still_counts(client, db_session, monkeypatch):
    import uuid

    monkeypatch.setattr(get_settings(), "daily_job_cap", 5)
    att = _upload(client)
    other = _upload(client, "other.pdf")
    for params in (None, {}, {"model_called": True}, {"include_pages": [1]}, {"model_called": True}):
        db_session.add(
            models.ExtractionJob(
                attachment_id=uuid.UUID(other),
                kind=models.ExtractionJobKind.translate,
                status=models.ExtractionJobStatus.succeeded,
                params=params,
                started_at=datetime.now(timezone.utc),
            )
        )
    db_session.commit()
    assert client.post(f"/attachments/{att}/classify").status_code == 429


def test_the_limit_saved_on_the_screen_replaces_the_server_setting(client, db_session, monkeypatch, tmp_path):
    from app.services import model_provider

    state = tmp_path / "provider"
    monkeypatch.setattr(get_settings(), "daily_job_cap", 5)
    monkeypatch.setattr(get_settings(), "local_model_provider_file", state)
    att = _upload(client)
    other = _upload(client, "other.pdf")
    _add_jobs(db_session, other, 5, status=models.ExtractionJobStatus.succeeded)
    model_provider.save_daily_job_cap(state, 10)
    assert client.post(f"/attachments/{att}/classify").status_code == 429
    model_provider.save_daily_job_cap(state, 3)
    resp = client.post(f"/attachments/{att}/translate")
    assert resp.status_code == 429 and "daily limit of 3" in resp.json()["detail"]
    model_provider._cap_path(state).write_text('{"daily_job_cap": 0}')
    assert client.post(f"/attachments/{att}/translate").status_code == 429


def test_job_limit_endpoint_is_local_only_and_validated(db_session, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setattr(get_settings(), "daily_job_cap", 60)
    monkeypatch.setattr(get_settings(), "local_model_provider_file", tmp_path / "provider")
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000)) as local:
        start = local.get("/admin/model-provider/job-limit").json()
        assert (start["daily_job_cap"], start["server_default"], start["saved"]) == (60, 60, False)
        assert isinstance(start["used_last_24h"], int)
        assert local.put("/admin/model-provider/job-limit", json={"daily_job_cap": 250}).status_code == 422
        assert local.put("/admin/model-provider/job-limit", json={"daily_job_cap": 0}).status_code == 422
        saved = local.put("/admin/model-provider/job-limit", json={"daily_job_cap": 25}).json()
        assert (saved["daily_job_cap"], saved["saved"]) == (25, True)
        monkeypatch.setattr(get_settings(), "daily_job_cap", 15)
        assert local.put("/admin/model-provider/job-limit", json={"daily_job_cap": 20}).status_code == 422
        assert local.get("/admin/model-provider/job-limit").json()["daily_job_cap"] == 15
        monkeypatch.setattr(get_settings(), "daily_job_cap", 60)
        assert local.put("/admin/model-provider/job-limit", json={"daily_job_cap": -1}).status_code == 422
        back = local.put("/admin/model-provider/job-limit", json={"daily_job_cap": None}).json()
        assert (back["daily_job_cap"], back["saved"]) == (60, False)
    with TestClient(app, base_url="http://127.0.0.1", client=("192.0.2.1", 5000)) as remote:
        assert remote.get("/admin/model-provider/job-limit").status_code == 404
        assert remote.put("/admin/model-provider/job-limit", json={"daily_job_cap": 1}).status_code == 404


def test_local_legacy_limit_values_and_server_setting_cannot_raise_ceiling(tmp_path):
    from app.config import Settings
    from app.services import model_provider

    path = tmp_path / "provider"
    for bad in (0, 100000, -1, True):
        import json
        model_provider._cap_path(path).write_text(json.dumps({"daily_job_cap": bad}))
        assert model_provider.saved_daily_job_cap(path) is None
        assert model_provider.daily_job_cap(Settings(local_model_provider_file=path, daily_job_cap=0)) == 60
        assert model_provider.daily_job_cap(Settings(local_model_provider_file=path, daily_job_cap=10)) == 10
    assert model_provider.daily_job_cap(Settings(daily_job_cap=0)) == 0
