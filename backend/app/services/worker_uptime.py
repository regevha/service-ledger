"""How long the always-on worker (`python -m app.worker`, WORKER_MODE=app) has been up.

The always-on worker bills around the clock, so the Admin screen warns when it has run for more than
ALWAYS_ON_WORKER_WARN_HOURS. The worker writes a small JSON file {started_at, beat_at} when it starts and
refreshes `beat_at` about once a minute; the API reads it. No database column: the file lives next to the
attachments folder (on Azure the shared /data file share both apps mount, the same place the debug log goes).

Limits: this is the uptime of the worker *process*. A restart (new revision, crash) starts the clock again,
although the platform keeps billing; a worker that stopped is recognised by a stale `beat_at` and reports
nothing; the API and the worker must share the folder (they do on Azure and in Docker, not when started on
different machines); and nothing is reported while the API itself is down. The Azure Monitor alert in
deploy/azure/README.md does not have these limits.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.config import get_settings

logger = logging.getLogger(__name__)

BEAT_INTERVAL_SECONDS = 60.0
# A file whose last beat is older than this belongs to a worker that is gone.
BEAT_STALE_AFTER = timedelta(minutes=5)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def state_file() -> Path:
    return Path(get_settings().attachment_storage_dir).parent / "worker-state" / "always-on.json"


def _write(started_at: datetime, beat_at: datetime) -> None:
    path = state_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps({"started_at": started_at.isoformat(), "beat_at": beat_at.isoformat()}))
    tmp.replace(path)  # atomic: the API never reads half a file


def _read() -> tuple[datetime, datetime] | None:
    try:
        data = json.loads(state_file().read_text())
        started = datetime.fromisoformat(data["started_at"])
        beat = datetime.fromisoformat(data["beat_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if started.tzinfo is None or beat.tzinfo is None:
        return None
    return started, beat


def record_start() -> None:
    """Called once when the always-on worker starts. Never raises: a worker that cannot write the file still works."""
    try:
        now = _utcnow()
        _write(now, now)
    except OSError:
        logger.warning("Could not write the worker uptime file; the Admin screen cannot warn about uptime.", exc_info=True)


def record_beat() -> None:
    """Called about once a minute by the always-on worker's loop. Keeps `started_at`. Never raises."""
    try:
        existing = _read()
        now = _utcnow()
        _write(existing[0] if existing else now, now)
    except OSError:
        logger.warning("Could not refresh the worker uptime file.", exc_info=True)


def uptime_hours() -> float | None:
    """Hours the always-on worker has been up, or None when there is no live worker record
    (no file, unreadable, or the last beat is stale)."""
    record = _read()
    if record is None:
        return None
    started, beat = record
    now = _utcnow()
    if now - beat > BEAT_STALE_AFTER:
        return None
    return max((now - started).total_seconds(), 0.0) / 3600.0
