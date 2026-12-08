"""The always-on worker's uptime (services/worker_uptime.py), the Admin status field and its setting."""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app import worker
from app.config import Settings, get_settings
from app.services import worker_uptime

T0 = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)


@pytest.fixture
def clock(tmp_path, monkeypatch):
    """A storage folder in tmp_path and a clock the test moves."""
    monkeypatch.setattr(get_settings(), "attachment_storage_dir", str(tmp_path / "attachments"))
    now = {"t": T0}
    monkeypatch.setattr(worker_uptime, "_utcnow", lambda: now["t"])
    return now


def test_no_file_means_no_uptime(clock):
    assert worker_uptime.uptime_hours() is None


def test_uptime_counts_from_start_and_survives_beats(clock):
    worker_uptime.record_start()
    for minute in range(0, 25 * 60, 4):  # beats every 4 minutes keep the worker alive
        clock["t"] = T0 + timedelta(minutes=minute)
        worker_uptime.record_beat()
    clock["t"] = T0 + timedelta(hours=25)
    assert worker_uptime.uptime_hours() == pytest.approx(25.0)


def test_a_stale_beat_means_the_worker_is_gone(clock):
    worker_uptime.record_start()
    clock["t"] = T0 + timedelta(hours=30)  # no beat for 30 hours
    assert worker_uptime.uptime_hours() is None


def test_a_restart_starts_the_clock_again(clock):
    worker_uptime.record_start()
    clock["t"] = T0 + timedelta(hours=30)
    worker_uptime.record_start()
    clock["t"] = T0 + timedelta(hours=30, minutes=3)
    assert worker_uptime.uptime_hours() == pytest.approx(0.05)


def test_beat_without_a_file_creates_one(clock):
    worker_uptime.record_beat()
    assert worker_uptime.uptime_hours() == pytest.approx(0.0)


@pytest.mark.parametrize("content", ["not json", "[]", '{"started_at": "x", "beat_at": "y"}',
                                     json.dumps({"started_at": "2026-12-08T06:00:00", "beat_at": "2026-12-08T06:00:00"}),
                                     json.dumps({"started_at": "2026-12-08T06:00:00+00:00"})])
def test_unreadable_file_means_no_uptime(clock, content):
    path = worker_uptime.state_file()
    path.parent.mkdir(parents=True)
    path.write_text(content)
    assert worker_uptime.uptime_hours() is None


def test_write_failures_never_raise(clock, tmp_path):
    (tmp_path / "worker-state").write_text("in the way")  # a file where the folder should be, so mkdir fails
    worker_uptime.record_start()
    worker_uptime.record_beat()
    assert worker_uptime.uptime_hours() is None


# ---- the Admin status endpoint ----

def test_status_warns_above_the_threshold(client, clock, monkeypatch):
    monkeypatch.setattr(get_settings(), "worker_trigger", "none")
    worker_uptime.record_start()
    clock["t"] = T0 + timedelta(hours=24, minutes=3)
    worker_uptime.record_beat()
    body = client.get("/admin/worker-status").json()
    assert body == {"mode": "always_on", "always_on_uptime_hours": 24.1, "warn_after_hours": 24.0, "warning": True}


def test_status_is_quiet_below_and_exactly_at_the_threshold(client, clock, monkeypatch):
    monkeypatch.setattr(get_settings(), "worker_trigger", "none")
    worker_uptime.record_start()
    clock["t"] = T0 + timedelta(hours=23)
    worker_uptime.record_beat()
    assert client.get("/admin/worker-status").json()["warning"] is False
    clock["t"] = T0 + timedelta(hours=24)
    assert client.get("/admin/worker-status").json()["warning"] is False  # "more than" 24 hours


def test_status_follows_a_lowered_threshold(client, clock, monkeypatch):
    monkeypatch.setattr(get_settings(), "worker_trigger", "none")
    monkeypatch.setattr(get_settings(), "always_on_worker_warn_hours", 0.5)
    worker_uptime.record_start()
    clock["t"] = T0 + timedelta(hours=1)
    worker_uptime.record_beat()
    body = client.get("/admin/worker-status").json()
    assert body["warning"] is True and body["warn_after_hours"] == 0.5


def test_status_without_a_live_worker(client, clock, monkeypatch):
    monkeypatch.setattr(get_settings(), "worker_trigger", "none")
    assert client.get("/admin/worker-status").json() == {
        "mode": "always_on", "always_on_uptime_hours": None, "warn_after_hours": 24.0, "warning": False}


@pytest.mark.parametrize("trigger", ["azure_job", "local"])
def test_status_is_quiet_in_on_demand_mode_even_with_an_old_file(client, clock, monkeypatch, trigger):
    worker_uptime.record_start()
    clock["t"] = T0 + timedelta(hours=100)
    worker_uptime.record_beat()
    monkeypatch.setattr(get_settings(), "worker_trigger", trigger)
    assert client.get("/admin/worker-status").json() == {
        "mode": "on_demand", "always_on_uptime_hours": None, "warn_after_hours": 24.0, "warning": False}


# ---- the setting ----

def test_warn_hours_default_and_override(monkeypatch):
    monkeypatch.delenv("ALWAYS_ON_WORKER_WARN_HOURS", raising=False)
    assert Settings(_env_file=None).always_on_worker_warn_hours == 24.0
    monkeypatch.setenv("ALWAYS_ON_WORKER_WARN_HOURS", "0.25")
    assert Settings(_env_file=None).always_on_worker_warn_hours == 0.25


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "9000"])
def test_warn_hours_must_be_positive_and_finite(monkeypatch, value):
    monkeypatch.setenv("ALWAYS_ON_WORKER_WARN_HOURS", value)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


# ---- the worker side ----

def test_the_beat_thread_refreshes_the_file(monkeypatch):
    beats = []
    ticked = threading.Event()
    monkeypatch.setattr(worker, "record_beat", lambda: (beats.append(1), ticked.set()))
    monkeypatch.setattr(worker, "BEAT_INTERVAL_SECONDS", 0.01)
    thread = worker._start_uptime_beat()
    assert ticked.wait(2)
    assert thread.daemon and beats
