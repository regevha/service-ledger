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
* render_page does the same for one held-page preview (child `app/tools/pdf_render_child.py`, PDF bytes on stdin, PNG
  bytes on stdout, no path): the parent never opens the PDF with pdfium; it only checks the PNG header and trailer;
* at most `pdf_sandbox_max_concurrent` children run at once per kind of work, per process (checks and page previews have separate pools, so previews cannot starve the intake check; a BoundedSemaphore around every spawn);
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
from app.services.page_text import (
    MAX_RENDER_PIXELS,  # a constant; page_text imports no PDF library at import time
)

logger = logging.getLogger("app.services.pdf_sandbox")

# The child script. A module-level name so tests can point it at a synthetic stub script.
_CHILD_PATH = Path(__file__).resolve().parents[1] / "tools" / "pdf_check_child.py"
_RENDER_CHILD_PATH = Path(__file__).resolve().parents[1] / "tools" / "pdf_render_child.py"
_BACKEND_DIR = Path(__file__).resolve().parents[2]
# The only environment the child gets.
_CHILD_ENV = {"LC_ALL": "C.UTF-8"}

_KNOWN_STATUSES = frozenset({"ok", "not_pdf", "too_large", "unsafe_pdf"})
_ANSWER_KEYS = frozenset({"status", "page_count", "detail", "text"})
_READ_CHUNK = 64 * 1024
RENDER_PAGE_NOT_FOUND_EXIT = 44  # pdf_render_child.EXIT_PAGE_NOT_FOUND: the page is beyond the last
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_IEND = b"\x00\x00\x00\x00IEND\xaeB`\x82"
_UNSHARE_PROBE_SECONDS = 5

_warned_platform = False
_unshare_checked = False
_unshare_prefix: list[str] = []
_unshare_label = "none (the child has no credentials but is not cut off from the network or the parent's files)"
_unshare_lock = threading.Lock()
_slots: dict[tuple[str, int], threading.BoundedSemaphore] = {}
_slots_lock = threading.Lock()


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


def _slot(limit: int, pool: str = "check") -> threading.BoundedSemaphore:
    """One pool of slots per kind of work, so page previews can never starve the intake check."""
    with _slots_lock:
        return _slots.setdefault((pool, limit), threading.BoundedSemaphore(limit))


def _run_child(
    data: bytes, script: Path, args: list[str], cap: int, settings: Settings, ok_codes: frozenset[int] = frozenset({0}),
    pool: str = "check",
) -> tuple[bytes | None, str | None, int]:
    """(stdout, None, exit code) when the child exited with one of `ok_codes` within the limits; (None, cause, code)
    otherwise. At most `pdf_sandbox_max_concurrent` children run at once; a request that cannot get a slot within
    twice the timeout fails as `busy` without spawning."""
    slot = _slot(settings.pdf_sandbox_max_concurrent, pool)
    if not slot.acquire(timeout=2 * settings.pdf_sandbox_timeout_seconds):
        return None, "busy", -1
    try:
        return _spawn(data, script, args, cap, settings, ok_codes)
    finally:
        slot.release()


def _spawn(
    data: bytes, script: Path, args: list[str], cap: int, settings: Settings, ok_codes: frozenset[int],
) -> tuple[bytes | None, str | None, int]:
    workdir = tempfile.mkdtemp(prefix="pdf-sandbox-")
    proc: subprocess.Popen[bytes] | None = None
    try:
        command = [
            *_network_isolation(), sys.executable, "-I", str(script), str(_BACKEND_DIR), *args,
        ]
        try:
            proc = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                env=dict(_CHILD_ENV), cwd=workdir, close_fds=True, start_new_session=True,
            )
        except (OSError, ValueError) as exc:
            return None, f"spawn_failed:{type(exc).__name__}", -1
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
        code = proc.returncode
        if timed_out:
            return None, "timeout", code
        if state["overflow"]:
            return None, "output_too_large", code
        if code not in ok_codes:
            logger.warning("PDF sandbox child stderr was %d bytes", state["stderr_bytes"])
            return None, f"exit_{code}" if code > 0 else f"signal_{-code}", code
        return bytes(collected), None, code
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
        limits = [str(settings.pdf_sandbox_cpu_seconds), str(settings.pdf_sandbox_memory_bytes), str(settings.pdf_sandbox_max_open_files)]
        raw, cause, _ = _run_child(data, _CHILD_PATH, [str(max_bytes), *limits], settings.pdf_sandbox_max_output_bytes, settings)
        if raw is None:
            return _failed(cause or "unknown")
        parsed = _parse_answer(raw)
        if parsed is None:
            logger.warning("PDF sandbox answer had %d bytes and was not the expected shape", len(raw))
            return _failed("bad_answer")
        return parsed
    except Exception as exc:  # noqa: BLE001 - fail closed on anything unforeseen
        return _failed(f"runner_error:{type(exc).__name__}")


@dataclass(frozen=True)
class RenderedPage:
    """`status` is ok (png set), page_not_found, or failed (detail says why; the route answers 422)."""

    status: str
    png: bytes = b""
    detail: str | None = None


def _looks_like_png(raw: bytes, max_pixels: int) -> bool:
    """Signature, a sane IHDR first and the IEND trailer: the parent never decodes the image (no Pillow here)."""
    if len(raw) < 8 + 25 + 12 or not raw.startswith(_PNG_SIGNATURE) or not raw.endswith(_PNG_IEND):
        return False
    if raw[8:12] != b"\x00\x00\x00\r" or raw[12:16] != b"IHDR":
        return False
    width, height = int.from_bytes(raw[16:20], "big"), int.from_bytes(raw[20:24], "big")
    return 0 < width and 0 < height and width * height <= max_pixels


def render_page(data: bytes, page: int, width: int = 1200, settings: Settings | None = None) -> RenderedPage:
    """Render one 1-based page of a held PDF to PNG in the sandboxed child. Never raises; any failure is `failed`."""
    global _warned_platform
    try:
        settings = settings or get_settings()
        if not _is_linux():
            if not _warned_platform:
                _warned_platform = True
                logger.error("PDF sandbox needs Linux; held previews are refused")
            return RenderedPage("failed", detail="platform_unsupported")
        args = [
            str(page), str(width), str(settings.pdf_sandbox_cpu_seconds), str(settings.pdf_sandbox_render_memory_bytes),
            str(settings.pdf_sandbox_max_open_files),
        ]
        raw, cause, code = _run_child(
            data, _RENDER_CHILD_PATH, args, settings.pdf_sandbox_max_image_bytes, settings,
            ok_codes=frozenset({0, RENDER_PAGE_NOT_FOUND_EXIT}), pool="render",
        )
        if raw is None:
            return _render_failed(cause or "unknown")
        if code == RENDER_PAGE_NOT_FOUND_EXIT:
            return RenderedPage("page_not_found") if not raw else _render_failed("bad_answer")
        if not _looks_like_png(raw, MAX_RENDER_PIXELS):
            logger.warning("PDF sandbox render answer had %d bytes and was not a PNG", len(raw))
            return _render_failed("bad_answer")
        return RenderedPage("ok", raw)
    except Exception as exc:  # noqa: BLE001 - fail closed on anything unforeseen
        return _render_failed(f"runner_error:{type(exc).__name__}")


def _render_failed(cause: str) -> RenderedPage:
    logger.warning("PDF sandbox render failed closed: %s", cause)
    return RenderedPage("failed", detail=cause)
