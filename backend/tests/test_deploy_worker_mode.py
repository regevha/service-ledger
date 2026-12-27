"""deploy/azure/deploy.sh: the on-demand worker is the default, WORKER_MODE=app is the labelled fallback.

Runs the real script against a stand-in `az` (and `sleep`) that only records its arguments: nothing
touches Azure. Checks which resources the script asks for, not how Azure behaves.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "deploy" / "azure" / "deploy.sh"

pytestmark = pytest.mark.skipif(not (shutil.which("bash") and shutil.which("openssl")), reason="needs bash and openssl")

STUB_AZ = """#!/usr/bin/env bash
echo "az $*" >> "$STUB_LOG"
case "$*" in
  *"account show"*) echo 123456abcdef;;
  *"execution list"*) echo Succeeded;;
  *"provisioningState"*) echo Succeeded;;
  *"storage share-rm exists"*) echo true;;
  *" show "*"--query"*) echo stubvalue;;
  *" show "*) exit 1;;
  *"--query"*) echo stubvalue;;
esac
exit 0
"""


def _run(tmp_path, **env):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, body in (("az", STUB_AZ), ("sleep", "#!/bin/sh\nexit 0\n")):
        (bindir / name).write_text(body)
        (bindir / name).chmod(0o755)
    log = tmp_path / "az.log"
    log.write_text("")
    full_env = {k: v for k, v in os.environ.items() if k not in ("WORKER_MODE", "ALERT_EMAIL")}
    full_env.update(PATH=f"{bindir}:{os.environ['PATH']}", STUB_LOG=str(log), **env)
    done = subprocess.run(["bash", str(SCRIPT), "slt"], cwd=REPO, env=full_env, capture_output=True, text=True, timeout=120)
    return done, log.read_text()


def test_default_creates_the_on_demand_worker(tmp_path):
    done, calls = _run(tmp_path)
    assert done.returncode == 0, done.stderr
    assert "-n job-worker-slt" in calls and "-n job-sweep-slt" in calls
    assert "containerapp create -g rg-slt -n worker-slt" not in calls
    assert "monitor metrics alert" not in calls
    assert "WORKER_MODE=app is the always-on fallback" not in done.stderr


def test_app_mode_still_works_and_says_it_bills_continuously(tmp_path):
    done, calls = _run(tmp_path, WORKER_MODE="app")
    assert done.returncode == 0, done.stderr
    assert "containerapp create -g rg-slt -n worker-slt" in calls
    assert "-n job-worker-slt" not in calls
    assert "bills continuously" in done.stderr
    assert "monitor metrics alert" not in calls  # the alert is off unless ALERT_EMAIL is set


def test_app_mode_creates_the_alert_only_when_asked(tmp_path):
    done, calls = _run(tmp_path, WORKER_MODE="app", ALERT_EMAIL="ops@example.invalid")
    assert done.returncode == 0, done.stderr
    assert "monitor action-group create" in calls and "min Replicas > 0" in calls and "--window-size 24h" in calls
    assert "ops@example.invalid" not in done.stdout + done.stderr  # the address goes to Azure only, not into the log


def test_alert_email_is_ignored_with_a_warning_in_job_mode(tmp_path):
    done, calls = _run(tmp_path, ALERT_EMAIL="ops@example.invalid")
    assert done.returncode == 0, done.stderr
    assert "ALERT_EMAIL is ignored" in done.stderr
    assert "monitor" not in calls.replace("az monitor log-analytics", "")


def test_unknown_mode_is_refused(tmp_path):
    done, calls = _run(tmp_path, WORKER_MODE="always")
    assert done.returncode == 1 and "WORKER_MODE must be job" in done.stderr
