"""Which provider and model a job records: the route as it was when each call was sent, and
the model the response itself named; never re-read from settings that may have changed."""
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import models
from app.config import get_settings
from app.main import app
from app.services import claude_cli_local, model_provider
from app.services.model_provider import (
    read_model_rules,
    save_model_rules,
    save_provider,
)
from tests.conftest import TestSessionLocal


def _ready_report(client, run_worker):
    """A synthetic report classified in stub mode with its template confirmed, ready to extract."""
    report = client.post("/reports", json={}).json()
    attachment = client.post(f"/reports/{report['id']}/attachments",
                             files={"file": ("synthetic.pdf", b"%PDF-1.4 synthetic", "application/pdf")}).json()
    client.post(f"/attachments/{attachment['id']}/classify")
    run_worker()
    if client.get(f"/reports/{report['id']}").json()["template_id"] is None:
        instrument = client.get("/instruments").json()[0]
        template = client.get("/report-templates", params={"model": instrument["model"]}).json()[0]
        client.patch(f"/reports/{report['id']}/template",
                     json={"instrument_id": instrument["id"], "template_id": template["id"]})
    return report, attachment


@pytest.fixture
def claude_cli_selected(tmp_path, monkeypatch):
    """Claude CLI chosen in a throwaway provider file, with "Read reports" on Sonnet 5.5."""
    state = tmp_path / "provider"
    save_provider(state, "claude_cli")
    save_model_rules(state, "claude_cli", {"document": {"model": "claude-sonnet-5-5"}})
    return state


def _switch_on(monkeypatch, state):
    monkeypatch.setattr(get_settings(), "local_model_provider_file", state)
    monkeypatch.setattr(get_settings(), "local_model_live_calls", True)
    monkeypatch.setattr(get_settings(), "view_prompts", False)


def _reply(model):
    return SimpleNamespace(content=[SimpleNamespace(type="tool_use", input={})], stop_reason="tool_use", model=model)


def _job(job_id):
    with TestSessionLocal() as db:
        return db.get(models.ExtractionJob, job_id)


def test_a_rule_changed_while_a_job_runs_does_not_change_what_the_job_records(
        client, run_worker, claude_cli_selected, monkeypatch):
    report, attachment = _ready_report(client, run_worker)
    _switch_on(monkeypatch, claude_cli_selected)
    sent = []

    def cli(request, *, timeout, model, effort=None):
        sent.append(model)
        # Someone saves Haiku for this task while the Sonnet call is still running.
        save_model_rules(claude_cli_selected, "claude_cli", {"extract": {"model": "claude-haiku-5-5"}})
        return _reply("claude-sonnet-5-5")

    monkeypatch.setattr(claude_cli_local, "call_claude_cli", cli)
    job = client.post(f"/attachments/{attachment['id']}/extract").json()
    run_worker()

    stored = _job(job["id"])
    assert stored.status == models.ExtractionJobStatus.succeeded, stored.error_message
    assert sent == ["claude-sonnet-5-5"]
    assert read_model_rules(claude_cli_selected, "claude_cli") == {"extract": {"model": "claude-haiku-5-5"}}
    assert stored.params["model"] == "claude-sonnet-5-5"
    [call] = stored.params["model_calls"]
    assert isinstance(call.pop("duration_ms"), int)
    assert datetime.fromisoformat(call.pop("completed_at")).utcoffset() == timedelta(0)
    assert call == {
        "provider": "claude_cli", "task": "extract", "requested_model": "claude-sonnet-5-5",
        "effort": "medium", "source": "group", "actual_model": "claude-sonnet-5-5",
        "input_tokens": None, "cached_input_tokens": None, "output_tokens": None,
        "outcome": "succeeded", "retries": None, "request_id": None, "wanted_effort": None,
    }


def test_a_reply_that_names_no_model_is_recorded_as_unknown_beside_the_requested_one(
        client, run_worker, claude_cli_selected, monkeypatch):
    report, attachment = _ready_report(client, run_worker)
    _switch_on(monkeypatch, claude_cli_selected)
    monkeypatch.setattr(claude_cli_local, "call_claude_cli", lambda request, **options: _reply(None))
    job = client.post(f"/attachments/{attachment['id']}/extract").json()
    run_worker()

    stored = _job(job["id"])
    assert stored.status == models.ExtractionJobStatus.succeeded, stored.error_message
    assert stored.params["model"] is None  # read_accuracy shows it as "unknown"
    [call] = stored.params["model_calls"]
    assert (call["requested_model"], call["actual_model"]) == ("claude-sonnet-5-5", None)

    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1)) as local:
        recent = local.get("/admin/model-provider/recent-calls").json()
    [listed] = [entry for entry in recent if entry["job_id"] == job["id"]]
    assert listed["calls"][0]["actual_model"] is None
    assert listed["calls"][0]["requested_model"] == "claude-sonnet-5-5"


@pytest.mark.parametrize(("init_model", "assistant_model", "actual"), [
    ("claude-sonnet-5-5", None, None),  # named only at start-up: not evidence of the reply
    (None, None, None),  # no attribution at all
    ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-sonnet-5-5"),  # start-up and reply disagree
])
def test_a_job_records_only_the_model_its_cli_reply_named(
        client, run_worker, claude_cli_selected, monkeypatch, init_model, assistant_model, actual):
    from tests.test_claude_cli_local import cli_output

    report, attachment = _ready_report(client, run_worker)
    _switch_on(monkeypatch, claude_cli_selected)
    monkeypatch.setattr(claude_cli_local, "claude_cli_executable", lambda: "claude.exe")

    def run(command, **kwargs):
        schema = json.loads(command[command.index("--json-schema") + 1])
        output = {key: None for key in schema.get("required", [])}
        return SimpleNamespace(returncode=0, stderr="", stdout=cli_output(
            output=output, init_model=init_model, assistant_model=assistant_model))

    monkeypatch.setattr(claude_cli_local.subprocess, "run", run)
    job = client.post(f"/attachments/{attachment['id']}/extract").json()
    run_worker()

    stored = _job(job["id"])
    [call] = stored.params["model_calls"]
    assert (call["provider"], call["requested_model"], call["actual_model"]) == (
        "claude_cli", "claude-sonnet-5-5", actual)
    if stored.status == models.ExtractionJobStatus.succeeded:
        assert stored.params["model"] == actual


def test_a_job_records_the_tokens_the_cli_reported_and_lists_them(
        client, run_worker, claude_cli_selected, monkeypatch):
    report, attachment = _ready_report(client, run_worker)
    _switch_on(monkeypatch, claude_cli_selected)
    monkeypatch.setattr(claude_cli_local, "claude_cli_executable", lambda: "claude.exe")

    def run(command, **kwargs):
        from tests.test_claude_cli_local import cli_output

        schema = json.loads(command[command.index("--json-schema") + 1])
        *events, result = [json.loads(line) for line in cli_output(
            "claude-sonnet-5-5", output={key: None for key in schema.get("required", [])}).splitlines()]
        result["usage"] = {"input_tokens": 12, "cache_read_input_tokens": 3000,
                           "cache_creation_input_tokens": 200, "output_tokens": 345}
        result["session_id"] = "session-opaque-1"
        return SimpleNamespace(returncode=0, stderr="", stdout="\n".join(
            json.dumps(event) for event in [*events, result]) + "\n")

    monkeypatch.setattr(claude_cli_local.subprocess, "run", run)
    job = client.post(f"/attachments/{attachment['id']}/extract").json()
    run_worker()

    [call] = _job(job["id"]).params["model_calls"]
    # Input is all of it: 12 uncached + 3000 read from cache + 200 written to cache.
    assert (call["input_tokens"], call["cached_input_tokens"], call["output_tokens"]) == (3212, 3000, 345)
    assert (call["outcome"], call["request_id"]) == ("succeeded", "session-opaque-1")
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1)) as local:
        recent = local.get("/admin/model-provider/recent-calls").json()
    [listed] = [entry for entry in recent if entry["job_id"] == job["id"]]
    assert listed["calls"][0]["input_tokens"] == 3212
    assert listed["calls"][0]["cached_input_tokens"] == 3000
    assert isinstance(listed["calls"][0]["duration_ms"], int)


def test_a_call_that_fails_is_recorded_as_failed(client, run_worker, claude_cli_selected, monkeypatch):
    report, attachment = _ready_report(client, run_worker)
    _switch_on(monkeypatch, claude_cli_selected)

    def cli(request, **options):
        raise RuntimeError("Claude CLI did not complete")

    monkeypatch.setattr(claude_cli_local, "call_claude_cli", cli)
    job = client.post(f"/attachments/{attachment['id']}/extract").json()
    run_worker()

    stored = _job(job["id"])
    assert stored.status == models.ExtractionJobStatus.failed
    [call] = stored.params["model_calls"]
    assert (call["provider"], call["outcome"], call["input_tokens"]) == ("claude_cli", "failed", None)
    assert isinstance(call["duration_ms"], int)


@pytest.mark.parametrize(("provider", "usage", "expected"), [
    # Anthropic reports cache reads and writes beside an input count without them.
    ("claude", SimpleNamespace(input_tokens=10, cache_read_input_tokens=90, cache_creation_input_tokens=None,
                               output_tokens=5), (100, 90, 5)),
    ("claude_cli", SimpleNamespace(input_tokens=10, cache_read_input_tokens=None,
                                   cache_creation_input_tokens=None, output_tokens=5), (10, None, 5)),
    # Codex's input already includes its cached input.
    ("codex", SimpleNamespace(input_tokens=13605, cached_input_tokens=13000, output_tokens=15),
     (13605, 13000, 15)),
    ("codex", None, (None, None, None)),  # nothing reported: unknown, not zero
    ("claude", SimpleNamespace(input_tokens=True, output_tokens=-1), (None, None, None)),  # not counts
])
def test_tokens_are_read_from_the_providers_structured_usage(provider, usage, expected):
    from app.services import claude_client

    assert claude_client._usage(provider, SimpleNamespace(usage=usage)) == expected


def test_the_search_call_log_keeps_the_newest_and_survives_a_broken_file(tmp_path):
    state = tmp_path / "provider"
    assert model_provider.recent_search_calls(state) == []
    (tmp_path / "provider.search-calls.json").write_text("not json", encoding="utf-8")
    assert model_provider.recent_search_calls(state) == []
    for n in range(model_provider.SEARCH_CALLS_KEPT + 5):
        model_provider.save_search_call(state, model_provider.ModelCall(
            "codex", "search", f"model-{n}", None, "recommended", None, output_tokens=n))
    kept = model_provider.recent_search_calls(state)
    assert len(kept) == model_provider.SEARCH_CALLS_KEPT
    assert [entry["call"]["output_tokens"] for entry in kept[:2]] == [24, 23]  # newest first
    assert len({entry["id"] for entry in kept}) == len(kept)


def test_one_malformed_search_entry_does_not_hide_valid_entries(client, claude_cli_selected, monkeypatch):
    _switch_on(monkeypatch, claude_cli_selected)
    path = model_provider._search_log_path(claude_cli_selected)
    call = model_provider.ModelCall("codex", "search", "model", None, "recommended", None).to_json()
    base = {"id": "00000000-0000-4000-8000-000000000042", "at": "2026-12-01T12:00:00+00:00", "call": call}
    path.write_text(json.dumps([{"at": base["at"], "call": call}, {**base, "at": "2026-12-01T12:01:00"},
                                base]), encoding="utf-8")
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1)) as local:
        result = local.get("/admin/model-provider/recent-calls")
    assert result.status_code == 200
    assert [job["job_id"] for job in result.json() if job["kind"] == "search"] == [base["id"]]


def test_a_failed_job_still_records_the_calls_it_made(client, run_worker, claude_cli_selected, monkeypatch):
    report, attachment = _ready_report(client, run_worker)
    _switch_on(monkeypatch, claude_cli_selected)
    monkeypatch.setattr(claude_cli_local, "call_claude_cli",
                        lambda request, **options: SimpleNamespace(content=[], stop_reason="max_tokens",
                                                                   model="claude-sonnet-5-5"))
    job = client.post(f"/attachments/{attachment['id']}/extract").json()
    run_worker()

    stored = _job(job["id"])
    assert stored.status == models.ExtractionJobStatus.failed
    assert stored.params["model_calls"][0]["actual_model"] == "claude-sonnet-5-5"


def test_the_recorded_model_is_the_last_reply_for_that_task():
    call = lambda task, actual: model_provider.ModelCall("claude_cli", task, "sonnet", None, "recommended", actual)  # noqa: E731
    calls = [call("language_check", "claude-haiku-5-5"), call("translate", "claude-sonnet-5-5")]
    assert model_provider.actual_model_of("translate", calls) == "claude-sonnet-5-5"
    assert model_provider.actual_model_of("extract", calls) is None
    assert model_provider.actual_model_of("translate", [call("translate", None)]) is None


def test_calls_are_only_collected_inside_a_job():
    model_provider.note_call(model_provider.ModelCall("codex", "extract", "m", None, "recommended", "m"))
    assert model_provider.recorded_calls() == []
    with model_provider.recording_calls() as calls:
        model_provider.note_call(model_provider.ModelCall("codex", "extract", "m", None, "recommended", "m"))
    assert len(calls) == 1 and model_provider.recorded_calls() == []


def test_stale_worker_cannot_overwrite_new_owner_call(client, run_worker, db_session, monkeypatch):
    from app import worker

    report, attachment = _ready_report(client, run_worker)
    job_id = client.post(f"/attachments/{attachment['id']}/extract").json()["id"]
    import uuid
    row = db_session.get(models.ExtractionJob, uuid.UUID(job_id))
    row.worker_id = "new-worker"
    row.params = {"model_calls": [{"provider": "claude_cli", "new": True}]}
    db_session.commit()
    monkeypatch.setattr(worker, "current_worker_id", lambda: "stale-worker")
    call = model_provider.ModelCall("codex", "extract", "m", None, "task", None)
    worker._save_model_calls(db_session, row.id, [call])
    db_session.refresh(row)
    assert row.params["model_calls"] == [{"provider": "claude_cli", "new": True}]
    monkeypatch.setattr(worker, "current_worker_id", lambda: "new-worker")
    worker._save_model_calls(db_session, row.id, [call])
    db_session.refresh(row)
    assert row.params["model_calls"][0]["provider"] == "codex"
