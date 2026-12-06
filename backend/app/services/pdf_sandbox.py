"""Check and read an email PDF in a sandboxed child process.

A PDF from an email is hostile. Parsing it inside the poller would put pypdf next to the mailbox secrets and
the database URL, and the in-process check only looks at its deadline between objects. So the poller calls
`check_and_read_pdf`, which runs `app/tools/pdf_check_child.py` (check_pdf, then extract_text when the file is
ok) in a separate process:

* the environment is an allow list (`_CHILD_ENV`), so no secret, URL or key name reaches the child;
* the working directory is a fresh empty directory, removed afterwards;
* the child sets CPU, memory, open-file and file-size limits itself before it imports pypdf (no preexec_fn: the
  poller also runs in an API thread pool), and gets no Settings and no .env;
* a wall-clock timeout kills the child and its process group, and the child is always reaped;
* it fails closed: any timeout, crash, bad exit code, oversized or malformed answer, or a platform without the
  limits gives `check_failed`, never `ok`. Hostile stdout/stderr is never logged beyond its length.

Isolation: the child's environment, cwd and argv hold no secrets. A child of the same user could still read the
parent's /proc/<pid>/environ and files, and use the network, unless `unshare --user --map-root-user --net` works here
(tried first, then `--net` alone, then none; the choice is logged once at INFO). Linux only: elsewhere every PDF is refused.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from app.config import Settings, get_settings

logger = logging.getLogger("app.services.pdf_sandbox")

# The child script. A module-level name so tests can point it at a synthetic stub script.
_CHILD_PATH = Path(__file__).resolve().parents[1] / "tools" / "pdf_check_child.py"
_BACKEND_DIR = Path(__file__).resolve().parents[2]
# The only environment the child gets.
_CHILD_ENV = {"LC_ALL": "C.UTF-8"}

_KNOWN_STATUSES = frozenset({"ok", "not_pdf", "too_large", "unsafe_pdf"})
_ANSWER_KEYS = frozenset({"status", "page_count", "detail", "text"})
_READ_CHUNK = 64 * 1024
_UNSHARE_PROBE_SECONDS = 5

_warned_platform = False
_unshare_checked = False
_unshare_prefix: list[str] = []
_unshare_label = "none (the child has no credentials but is not cut off from the network or the parent's files)"
_unshare_lock = threading.Lock()


@dataclass(frozen=True)
class SandboxedPdf:
    """What the child decided. `status` is a `pdf_safety` status or `check_failed`; `text` only when ok."""

    status: str
    page_count: int | None = None
    detail: str | None = None
    text: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def _failed(cause: str) -> SandboxedPdf:
    logger.warning("PDF sandbox failed closed: %s", cause)
    return SandboxedPdf("check_failed", None, cause)


def _is_linux() -> bool:
    return sys.platform == "linux"


def _isolation_variants(unshare: str) -> list[tuple[str, list[str]]]:
    return [
        ("user and network namespaces", [unshare, "--user", "--map-root-user", "--net"]),
        ("network namespace", [unshare, "--net"]),
    ]


def _network_isolation() -> list[str]:
    """The `unshare` prefix to use, decided once per process: the user-namespace variant first (the child can
    then not read the parent's /proc files either), then `--net` alone, then none."""
    global _unshare_checked, _unshare_prefix, _unshare_label
    with _unshare_lock:
        if not _unshare_checked:
            _unshare_checked = True
            found = shutil.which("unshare")
            for label, prefix in _isolation_variants(found) if found else []:
                try:
                    probe = subprocess.run(
                        [*prefix, "true"], env=_CHILD_ENV, cwd="/", stdin=subprocess.DEVNULL,
                        capture_output=True, timeout=_UNSHARE_PROBE_SECONDS,
                    )
                except (OSError, subprocess.SubprocessError):
                    continue
                if probe.returncode == 0:
                    _unshare_prefix, _unshare_label = prefix, label
                    break
            logger.info("PDF sandbox isolation in use: %s", _unshare_label)
        return list(_unshare_prefix)


def _kill(proc: subprocess.Popen[bytes]) -> None:
    if proc.returncode is not None:  # already reaped: its pid (and group id) may belong to someone else now
        return
    for kill in (lambda: os.killpg(proc.pid, signal.SIGKILL), proc.kill):
        try:
            kill()
        except (ProcessLookupError, PermissionError, OSError):
            pass


def _run_child(data: bytes, max_bytes: int, settings: Settings) -> tuple[bytes | None, str | None]:
    """(stdout, None) when the child exited 0 within the limits; (None, cause) otherwise."""
    cap = settings.pdf_sandbox_max_output_bytes
    workdir = tempfile.mkdtemp(prefix="pdf-sandbox-")
    proc: subprocess.Popen[bytes] | None = None
    try:
        command = [
            *_network_isolation(), sys.executable, "-I", str(_CHILD_PATH), str(_BACKEND_DIR), str(max_bytes),
            str(settings.pdf_sandbox_cpu_seconds), str(settings.pdf_sandbox_memory_bytes), str(settings.pdf_sandbox_max_open_files),
        ]
        try:
            proc = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                env=dict(_CHILD_ENV), cwd=workdir, close_fds=True, start_new_session=True,
            )
        except (OSError, ValueError) as exc:
            return None, f"spawn_failed:{type(exc).__name__}"
        assert proc.stdin and proc.stdout and proc.stderr
        stdin, stdout, stderr = proc.stdin, proc.stdout, proc.stderr
        collected = bytearray()
        state = {"overflow": False, "stderr_bytes": 0}

        def feed() -> None:
            try:
                stdin.write(data)
            except OSError:  # the child closed its input or died: its exit code tells
                pass
            finally:
                try:
                    stdin.close()
                except OSError:
                    pass

        def read_out() -> None:
            fd = stdout.fileno()
            while True:
                try:
                    chunk = os.read(fd, _READ_CHUNK)
                except OSError:
                    return
                if not chunk:
                    return
                collected.extend(chunk)
                if len(collected) > cap:
                    state["overflow"] = True
                    _kill(proc)  # type: ignore[arg-type]
                    return

        def drain_err() -> None:
            fd = stderr.fileno()
            while True:
                try:
                    chunk = os.read(fd, _READ_CHUNK)
                except OSError:
                    return
                if not chunk:
                    return
                state["stderr_bytes"] += len(chunk)  # hostile content: counted, never kept or logged

        threads = [threading.Thread(target=target, daemon=True) for target in (feed, read_out, drain_err)]
        for thread in threads:
            thread.start()
        timed_out = False
        try:
            proc.wait(timeout=settings.pdf_sandbox_timeout_seconds)
        except subprocess.TimeoutExpired:
            timed_out = True
        finally:
            if proc.poll() is None:  # still running (timeout): kill it and its process group, then reap it
                _kill(proc)
            proc.wait()
        for thread in threads:
            thread.join(timeout=5)
        for thread, pipe in zip(threads, (stdin, stdout, stderr)):
            if thread.is_alive():  # never close an fd a reader thread may still be using
                continue
            try:
                pipe.close()
            except OSError:
                pass
        if timed_out:
            return None, "timeout"
        if state["overflow"]:
            return None, "output_too_large"
        if proc.returncode != 0:
            logger.warning("PDF sandbox child stderr was %d bytes", state["stderr_bytes"])
            return None, f"exit_{proc.returncode}" if proc.returncode > 0 else f"signal_{-proc.returncode}"
        return bytes(collected), None
    finally:
        if proc is not None and proc.poll() is None:
            _kill(proc)
            proc.wait()
        shutil.rmtree(workdir, ignore_errors=True)


def _parse_answer(raw: bytes) -> SandboxedPdf | None:
    """The child's answer, or None when it is not exactly the expected shape."""
    try:
        answer = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(answer, dict) or set(answer) != _ANSWER_KEYS:
        return None
    status, page_count, detail, text = answer["status"], answer["page_count"], answer["detail"], answer["text"]
    if status not in _KNOWN_STATUSES or not isinstance(text, str):
        return None
    if detail is not None and not isinstance(detail, str):
        return None
    if status == "ok":
        if isinstance(page_count, bool) or not isinstance(page_count, int) or page_count < 1:
            return None
    elif page_count is not None or text:
        return None
    return SandboxedPdf(status, page_count, detail, text)


def check_and_read_pdf(data: bytes, max_bytes: int, settings: Settings | None = None) -> SandboxedPdf:
    """check_pdf, then extract_text when ok, in the sandboxed child. Never raises, never returns ok on a failure."""
    global _warned_platform
    try:
        settings = settings or get_settings()
        if not _is_linux():
            if not _warned_platform:
                _warned_platform = True
                logger.error("PDF sandbox needs Linux; email PDFs are refused")
            return SandboxedPdf("check_failed", None, "platform_unsupported")
        raw, cause = _run_child(data, max_bytes, settings)
        if raw is None:
            return _failed(cause or "unknown")
        parsed = _parse_answer(raw)
        if parsed is None:
            logger.warning("PDF sandbox answer had %d bytes and was not the expected shape", len(raw))
            return _failed("bad_answer")
        return parsed
    except Exception as exc:  # noqa: BLE001 - fail closed on anything unforeseen
        return _failed(f"runner_error:{type(exc).__name__}")
