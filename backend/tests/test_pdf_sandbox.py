"""The sandboxed PDF check (services/pdf_sandbox.py, tools/pdf_check_child.py). Synthetic PDFs only.

Children that must misbehave are small stub scripts written to tmp_path and put in place through the module's
`_CHILD_PATH` seam; the runner gives them the same argv, environment, directory and timeout as the real child.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import sys
import textwrap
from io import BytesIO
from pathlib import Path

import pytest
from pypdf import PdfWriter
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    NameObject,
    NumberObject,
    TextStringObject,
)
from sqlalchemy import select

from app import email_poller, models
from app.config import get_settings
from app.services import email_intake, pdf_sandbox
from app.services.pdf_safety import check_pdf
from app.services.pdf_sandbox import check_and_read_pdf
from app.services.text_reader import extract_text
from tests import test_email_intake as email_helpers
from tests.test_email_intake import message, pdf, replies, service_pdf, write_mail
from tests.test_pdf_safety import pdf_bytes

inbox = email_helpers.inbox
allow_sender = email_helpers.allow_sender

linux_only = pytest.mark.skipif(sys.platform != "linux", reason="the PDF sandbox limits need Linux")
MAX_BYTES = 20 * 1024 * 1024


def settings_with(**changes):
    return get_settings().model_copy(update=changes)


@pytest.fixture
def stub_child(monkeypatch, tmp_path):
    """Install `source` as the child script; returns a function taking the script text."""
    def install(source: str) -> Path:
        path = tmp_path / "stub_child.py"
        path.write_text(textwrap.dedent(source))
        monkeypatch.setattr(pdf_sandbox, "_CHILD_PATH", path)
        return path
    return install


OK_ANSWER = 'print(json.dumps({"status": "ok", "page_count": 1, "detail": None, "text": "hello"}))'


# --- AC-1: the poller never parses the attachment itself ---------------------------------------------------

@linux_only
def test_poller_does_not_parse_attachment_bytes(client, db_session, inbox, allow_sender, monkeypatch):
    """The parent patches every way it could parse a PDF to raise; only the child (a separate process, not
    patched) may parse. A raise inside the poller would show as a refused or failed file."""
    import pypdf

    def forbidden(*args, **kwargs):
        raise AssertionError("the poller parsed attachment bytes itself")
    monkeypatch.setattr(pypdf.PdfReader, "__init__", forbidden)
    for target in ("app.services.pdf_safety.check_pdf", "app.services.text_reader.extract_text",
                   "app.services.translation.extract_text", "app.services.attachment_storage.extract_text",
                   "app.services.attachment_storage.count_pdf_pages", "app.services.page_text.render_pdf_page"):
        monkeypatch.setattr(target, forbidden)
    assert not hasattr(email_intake, "check_pdf") and not hasattr(email_intake, "extract_text")
    write_mail(inbox, "a.eml", message(service_pdf()))
    assert email_poller.poll_once() == 1
    files = db_session.scalars(select(models.IntakeFile)).all()
    assert len(files) == 1
    assert files[0].outcome == models.IntakeFileOutcome.loaded
    assert files[0].page_count == 1
    assert files[0].read_state == models.IntakeReadState.queued  # the Hebrew check ran on the child's text


@linux_only
def test_waiting_read_is_retried_without_parsing(client, db_session, inbox, allow_sender, monkeypatch):
    import pypdf
    write_mail(inbox, "a.eml", message(service_pdf()))
    assert email_poller.poll_once() == 1
    file = db_session.scalars(select(models.IntakeFile)).one()
    for job in db_session.scalars(select(models.ExtractionJob)).all():
        db_session.delete(job)
    file.read_state = models.IntakeReadState.waiting_for_limit
    file.waiting_kind = models.ExtractionJobKind.classify
    db_session.commit()

    def forbidden(*args, **kwargs):
        raise AssertionError("the poller parsed a stored file")
    monkeypatch.setattr(pypdf.PdfReader, "__init__", forbidden)
    monkeypatch.setattr("app.services.translation.extract_text", forbidden)
    assert email_intake.retry_waiting(db_session) is True


# --- AC-2: the child sees no secrets, an empty directory ---------------------------------------------------

@linux_only
def test_child_environment_has_no_secrets_and_directory_is_empty(monkeypatch, tmp_path, stub_child):
    sentinels = {
        "EMAIL_GMAIL_OAUTH": "sentinel-oauth", "EMAIL_APP_PASSWORD": "sentinel-password",
        "ANTHROPIC_API_KEY": "sentinel-key", "DATABASE_URL": "sentinel-db",
        "AZURE_CLIENT_SECRET": "sentinel-azure", "KEY_VAULT_NAME": "sentinel-vault", "PATH": "/usr/bin",
        "PYTHONPATH": "/nowhere",
    }
    # monkeypatch.setenv changes os.environ and what children inherit, NOT /proc/<pid>/environ of this process
    # (that is the environment at exec time). The /proc case has its own test below.
    for name, value in sentinels.items():
        monkeypatch.setenv(name, value)
    dump = tmp_path / "dump.json"
    stub_child(f"""
        import json, os, sys
        data = sys.stdin.buffer.read()
        with open({str(dump)!r}, "w") as out:
            json.dump({{"env": dict(os.environ), "cwd": os.getcwd(), "listing": os.listdir("."), "argv": sys.argv[1:]}}, out)
        {OK_ANSWER}
    """)
    result = check_and_read_pdf(pdf_bytes(), MAX_BYTES)
    assert result.ok
    seen = json.loads(dump.read_text())
    assert set(seen["env"]) <= {"LC_ALL"}
    assert not any(value.startswith("sentinel") for value in seen["env"].values())
    assert seen["listing"] == []
    assert Path(seen["cwd"]).name.startswith("pdf-sandbox-")
    assert not Path(seen["cwd"]).exists()  # removed afterwards
    assert seen["argv"][0] == str(pdf_sandbox._BACKEND_DIR)
    assert "sentinel" not in " ".join(seen["argv"])


def test_child_source_never_reads_settings_or_env_files():
    source = Path(pdf_sandbox._CHILD_PATH).read_text()
    for forbidden in ("get_settings", "Settings(", ".env", "os.environ", "getenv", "sqlalchemy", "socket"):
        assert forbidden not in source.replace("# ", "").split('"""', 2)[2], forbidden


def test_child_opens_only_its_own_oom_score():
    source = Path(pdf_sandbox._CHILD_PATH).read_text()
    assert source.count("open(") == 1 and 'open("/proc/self/oom_score_adj", "w")' in source


def test_child_sets_limits_before_importing_pypdf():
    source = Path(pdf_sandbox._CHILD_PATH).read_text()
    body = source.split("def main", 1)[1]
    assert body.index("_set_limits(cpu_seconds") < body.index("from app.services.pdf_safety import")
    assert "import pypdf" not in source.split("def main", 1)[0]
    assert "preexec_fn" not in Path(pdf_sandbox.__file__).read_text().split('"""', 2)[2].replace("no preexec_fn", "")


@linux_only
def test_child_cannot_read_the_parents_environ_under_the_user_namespace_variant(stub_child):
    prefix = pdf_sandbox._network_isolation()
    if "--user" not in prefix:
        pytest.skip("unshare --user --map-root-user is not available here, so a same-user child can read /proc/<ppid>/environ")
    stub_child("""
        import json, os, sys
        sys.stdin.buffer.read()
        try:
            with open("/proc/%d/environ" % os.getppid(), "rb") as f:
                outcome = "read %d bytes" % len(f.read())
        except OSError:
            outcome = "denied"
        print(json.dumps({"status": "ok", "page_count": 1, "detail": None, "text": outcome}))
    """)
    assert check_and_read_pdf(pdf_bytes(), MAX_BYTES).text == "denied"


# --- AC-3: a hanging child is killed, the next message is processed ----------------------------------------

HANG_STUB = """
    import json, os, sys, time
    data = sys.stdin.buffer.read()
    if b"HANG-MARKER" in data:
        with open({pid_file!r}, "w") as out:
            out.write(str(os.getpid()))
        time.sleep(600)
    sys.path.insert(0, sys.argv[1])
    from app.services.pdf_safety import check_pdf
    from app.services.text_reader import extract_text
    verdict = check_pdf(data, int(sys.argv[2]))
    text = extract_text(data) if verdict.ok else ""
    print(json.dumps({{"status": verdict.status, "page_count": verdict.page_count, "detail": verdict.detail, "text": text}}))
"""


def process_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@linux_only
def test_timeout_kills_the_child_and_the_next_message_is_processed(client, db_session, inbox, allow_sender, monkeypatch, tmp_path, stub_child):
    pid_file = tmp_path / "pid"
    stub_child(HANG_STUB.format(pid_file=str(pid_file)))
    monkeypatch.setattr(get_settings(), "pdf_sandbox_timeout_seconds", 1.0)
    write_mail(inbox, "a.eml", message(pdf("Service Report") + b"\n%HANG-MARKER\n", message_id="<hang@example.org>"))
    write_mail(inbox, "b.eml", message(service_pdf(), message_id="<fine@example.org>"))
    assert email_poller.poll_once() == 2
    files = db_session.scalars(select(models.IntakeFile).join(models.IntakeMessage)).all()
    assert sorted(f.reason_code or "" for f in files if f.outcome == models.IntakeFileOutcome.refused) == ["check_failed"]
    assert len([f for f in files if f.outcome != models.IntakeFileOutcome.refused]) == 1
    assert not process_exists(int(pid_file.read_text()))
    receipts = [note.get_body(preferencelist=("plain",)).get_content() for note in replies(inbox)]
    assert any("could not be checked safely" in text for text in receipts)


@linux_only
def test_timeout_leaves_no_process_and_no_directory(monkeypatch, tmp_path, stub_child):
    pid_file = tmp_path / "pid"
    stub_child(HANG_STUB.format(pid_file=str(pid_file)))
    result = check_and_read_pdf(pdf_bytes() + b"HANG-MARKER", MAX_BYTES, settings_with(pdf_sandbox_timeout_seconds=1.0))
    assert (result.status, result.detail) == ("check_failed", "timeout")
    assert not process_exists(int(pid_file.read_text()))


# --- AC-4: every failure is check_failed, never ok ---------------------------------------------------------

@linux_only
@pytest.mark.parametrize("body, cause", [
    ("import os, signal; sys.stdin.buffer.read(); os.kill(os.getpid(), signal.SIGSEGV)", "signal_11"),
    ("import os, signal; os.kill(os.getpid(), signal.SIGKILL)", "signal_9"),
    ("sys.stdin.buffer.read(); sys.exit(3)", "exit_3"),
    (OK_ANSWER + "; sys.exit(1)", "exit_1"),
    ("print('not json')", "bad_answer"),
    ("", "bad_answer"),
    ("print('[]')", "bad_answer"),
    ("print('{}')", "bad_answer"),
    ("print(json.dumps({'status': 'ok', 'page_count': 1, 'detail': None}))", "bad_answer"),
    ("print(json.dumps({'status': 'ok', 'page_count': 1, 'detail': None, 'text': '', 'extra': 1}))", "bad_answer"),
    ("print(json.dumps({'status': 'fine', 'page_count': 1, 'detail': None, 'text': ''}))", "bad_answer"),
    ("print(json.dumps({'status': 'check_failed', 'page_count': None, 'detail': None, 'text': ''}))", "bad_answer"),
    ("print(json.dumps({'status': 'ok', 'page_count': None, 'detail': None, 'text': ''}))", "bad_answer"),
    ("print(json.dumps({'status': 'ok', 'page_count': True, 'detail': None, 'text': ''}))", "bad_answer"),
    ("print(json.dumps({'status': 'ok', 'page_count': 0, 'detail': None, 'text': ''}))", "bad_answer"),
    ("print(json.dumps({'status': 'ok', 'page_count': 1, 'detail': 5, 'text': ''}))", "bad_answer"),
    ("print(json.dumps({'status': 'ok', 'page_count': 1, 'detail': None, 'text': 5}))", "bad_answer"),
    ("print(json.dumps({'status': 'unsafe_pdf', 'page_count': 1, 'detail': 'x', 'text': ''}))", "bad_answer"),
    ("print(json.dumps({'status': 'unsafe_pdf', 'page_count': None, 'detail': 'x', 'text': 'leak'}))", "bad_answer"),
    ("sys.stdout.buffer.write(b'\\xff\\xfe{}')", "bad_answer"),
    ("print(json.dumps({'status': 'ok', 'page_count': 1, 'detail': None, 'text': ''}) + ' trailing')", "bad_answer"),
    ("print('[' * 900)", "bad_answer"),
    ("sys.stdout.write('x' * 5000)", "output_too_large"),
])
def test_bad_child_never_accepts(stub_child, body, cause):
    stub_child("import json, sys\n" + body + "\n")
    result = check_and_read_pdf(pdf_bytes(), MAX_BYTES, settings_with(pdf_sandbox_max_output_bytes=1000))
    assert result.status == "check_failed"
    assert not result.ok
    assert result.detail == cause
    assert result.text == "" and result.page_count is None


@linux_only
def test_child_that_cannot_start_is_check_failed(monkeypatch):
    monkeypatch.setattr(pdf_sandbox.sys, "executable", "/nonexistent/python")
    assert check_and_read_pdf(pdf_bytes(), MAX_BYTES).status == "check_failed"


@linux_only
def test_runner_bug_is_check_failed(monkeypatch):
    monkeypatch.setattr(pdf_sandbox, "_run_child", lambda *args: 1 / 0)
    assert check_and_read_pdf(pdf_bytes(), MAX_BYTES).status == "check_failed"


@linux_only
def test_huge_stdout_is_cut_off_without_reading_it_all(stub_child):
    stub_child("import sys\nwhile True:\n    sys.stdout.write('x' * 65536)\n")
    result = check_and_read_pdf(pdf_bytes(), MAX_BYTES, settings_with(pdf_sandbox_max_output_bytes=100_000, pdf_sandbox_timeout_seconds=10.0))
    assert result.detail == "output_too_large"


@linux_only
def test_hostile_output_is_never_logged(stub_child, caplog):
    stub_child("import sys\nsys.stdin.buffer.read()\nsys.stderr.write('HOSTILE-STDERR-TEXT')\nsys.stdout.write('HOSTILE-STDOUT-TEXT')\nsys.exit(1)\n")
    with caplog.at_level(logging.DEBUG):
        assert check_and_read_pdf(pdf_bytes(), MAX_BYTES).status == "check_failed"
    assert "HOSTILE" not in caplog.text
    stub_child("import sys\nsys.stdin.buffer.read()\nsys.stdout.write('HOSTILE-STDOUT-TEXT')\n")
    with caplog.at_level(logging.DEBUG):
        assert check_and_read_pdf(pdf_bytes(), MAX_BYTES).detail == "bad_answer"
    assert "HOSTILE" not in caplog.text


@linux_only
def test_failure_is_logged_at_warning_with_the_cause(stub_child, caplog):
    stub_child("import sys\nsys.exit(4)\n")
    with caplog.at_level(logging.WARNING, logger="app.services.pdf_sandbox"):
        check_and_read_pdf(pdf_bytes(), MAX_BYTES)
    assert any(r.levelno == logging.WARNING and "exit_4" in r.getMessage() for r in caplog.records)


@linux_only
def test_noisy_stderr_does_not_block_the_child(stub_child):
    stub_child(f"import json, sys\nsys.stdin.buffer.read()\nsys.stderr.write('e' * 5_000_000)\n{OK_ANSWER}\n")
    assert check_and_read_pdf(pdf_bytes(), MAX_BYTES).ok


@linux_only
def test_large_input_is_fed_without_deadlock(stub_child):
    stub_child("import json, sys\nn = len(sys.stdin.buffer.read())\nprint(json.dumps({'status': 'ok', 'page_count': 1, 'detail': None, 'text': str(n)}))\n")
    big = b"%PDF-" + b"0" * 3_000_000
    assert check_and_read_pdf(big, 10_000_000).text == str(len(big))


@linux_only
def test_child_that_ignores_its_input_still_finishes(stub_child):
    stub_child(f"import json\n{OK_ANSWER}\n")
    assert check_and_read_pdf(b"%PDF-" + b"0" * 3_000_000, 10_000_000).ok


# --- AC-5: same verdicts through the runner as in process --------------------------------------------------

def _writer_pdf(change) -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    change(writer)
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def _open_action(action):
    return lambda writer: writer._root_object.update({NameObject("/OpenAction"): action})


def _action(kind: str, **extra):
    return DictionaryObject({NameObject("/S"): NameObject(kind), **{NameObject(k): v for k, v in extra.items()}})


def _rich_media(writer):
    writer.pages[0][NameObject("/RichMedia")] = DictionaryObject({NameObject("/Type"): NameObject("/Example")})


def _xfa(writer):
    writer._root_object[NameObject("/AcroForm")] = DictionaryObject({NameObject("/XFA"): ArrayObject([TextStringObject("x")])})


def _embedded(writer):
    writer.add_attachment("note.txt", b"synthetic")


def _too_many_objects(writer):
    for _ in range(50_100):
        writer._add_object(DictionaryObject({NameObject("/K"): NumberObject(1)}))


CASES = {
    "valid": pdf_bytes(),
    "javascript": pdf_bytes(javascript=True),
    "encrypted": pdf_bytes(encrypted=True),
    "no_pages": pdf_bytes(pages=0),
    "truncated": pdf_bytes()[:-50],
    "missing_eof": pdf_bytes().rstrip()[:-5],
    "bad_magic": b"GIF89a" + pdf_bytes(),
    "too_many_pages": pdf_bytes(pages=201),
    "too_many_objects": _writer_pdf(_too_many_objects),
    "launch": _writer_pdf(_open_action(_action("/Launch"))),
    "embedded_file": _writer_pdf(_embedded),
    "rich_media": _writer_pdf(_rich_media),
    "xfa": _writer_pdf(_xfa),
    "open_action_uri": _writer_pdf(_open_action(_action("/URI", **{"/URI": TextStringObject("https://example.invalid/")}))),
    "open_action_goto": _writer_pdf(_open_action(_action("/GoTo"))),
    "open_action_array": _writer_pdf(_open_action(ArrayObject([NumberObject(0), NameObject("/Fit")]))),
    "junk": b"%PDF-1.4\n" + os.urandom(3000) + b"\n%%EOF\n",
}


@linux_only
@pytest.mark.parametrize("name", sorted(CASES))
def test_same_verdict_as_check_pdf(name):
    data = CASES[name]
    expected = check_pdf(data, MAX_BYTES)
    got = check_and_read_pdf(data, MAX_BYTES, settings_with(pdf_sandbox_timeout_seconds=60.0, pdf_sandbox_cpu_seconds=50))
    assert (got.status, got.page_count, got.detail) == (expected.status, expected.page_count, expected.detail)
    assert got.status != "check_failed"
    assert got.text == (extract_text(data) if expected.ok else "")


def test_the_cases_cover_both_outcomes():
    statuses = {check_pdf(CASES[name], MAX_BYTES).detail or "ok" for name in CASES}
    assert {"ok", "bad_magic", "encrypted", "forbidden_name", "open_action", "truncated", "too_many_pages", "too_many_objects", "no_pages"} <= statuses


@linux_only
def test_size_limit_is_passed_to_the_child():
    result = check_and_read_pdf(pdf_bytes(), 10)
    assert (result.status, result.detail) == ("too_large", "over_limit")


@linux_only
def test_text_equals_extract_text_for_a_service_report():
    data = service_pdf()
    result = check_and_read_pdf(data, MAX_BYTES)
    assert result.ok and result.text == extract_text(data) and "WO-99000127" in result.text


# --- AC-6: limits, platform guard --------------------------------------------------------------------------

@linux_only
def test_child_limits_equal_the_settings(stub_child):
    stub_child(f"""
        import importlib.util, json, resource, sys
        sys.stdin.buffer.read()
        spec = importlib.util.spec_from_file_location("real_child", {str(Path(pdf_sandbox.__file__).resolve().parents[1] / "tools" / "pdf_check_child.py")!r})
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module._set_limits(int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5]))
        limits = {{name: list(resource.getrlimit(getattr(resource, "RLIMIT_" + name))) for name in ("CPU", "AS", "NOFILE", "FSIZE")}}
        print(json.dumps({{'status': 'ok', 'page_count': 1, 'detail': None, 'text': json.dumps(limits)}}))
    """)
    settings = settings_with(pdf_sandbox_cpu_seconds=7, pdf_sandbox_memory_bytes=2 * 1024**3, pdf_sandbox_max_open_files=33)
    result = check_and_read_pdf(pdf_bytes(), MAX_BYTES, settings)
    assert result.ok
    limits = json.loads(result.text)
    assert limits["CPU"] == [7, 7]
    assert limits["AS"] == [2 * 1024**3] * 2
    assert limits["NOFILE"] == [33, 33]
    assert limits["FSIZE"] == [0, 0]


@linux_only
def test_cpu_limit_kills_a_spinning_child(stub_child):
    stub_child("""
        import importlib.util, sys
        sys.stdin.buffer.read()
        spec = importlib.util.spec_from_file_location("real_child", %r)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module._set_limits(1, 1 << 30, 64)
        while True:
            pass
    """ % str(Path(pdf_sandbox.__file__).resolve().parents[1] / "tools" / "pdf_check_child.py"))
    result = check_and_read_pdf(pdf_bytes(), MAX_BYTES, settings_with(pdf_sandbox_timeout_seconds=30.0))
    assert result.status == "check_failed" and result.detail in ("signal_24", "signal_9")


@linux_only
def test_real_child_cannot_import_pypdf_under_a_tiny_memory_limit():
    result = check_and_read_pdf(pdf_bytes(), MAX_BYTES, settings_with(pdf_sandbox_memory_bytes=40 * 1024 * 1024))
    assert result.status == "check_failed"


@linux_only
def test_child_cannot_write_files(tmp_path, stub_child):
    target = tmp_path / "written.txt"
    stub_child(f"""
        import importlib.util, json, sys
        sys.stdin.buffer.read()
        spec = importlib.util.spec_from_file_location("real_child", {str(Path(pdf_sandbox.__file__).resolve().parents[1] / "tools" / "pdf_check_child.py")!r})
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module._set_limits(15, 1 << 30, 64)
        try:
            with open({str(target)!r}, "w") as out:
                out.write("x")
                out.flush()
            outcome = "wrote"
        except OSError:
            outcome = "refused"
        print(json.dumps({{"status": "ok", "page_count": 1, "detail": None, "text": outcome}}))
    """)
    assert check_and_read_pdf(pdf_bytes(), MAX_BYTES).text == "refused"


def test_other_platforms_are_refused_without_spawning(monkeypatch, caplog):
    def spawn(*args, **kwargs):
        raise AssertionError("must not spawn")
    monkeypatch.setattr(pdf_sandbox, "_is_linux", lambda: False)
    monkeypatch.setattr(pdf_sandbox.subprocess, "Popen", spawn)
    monkeypatch.setattr(pdf_sandbox, "_warned_platform", False)
    with caplog.at_level(logging.ERROR, logger="app.services.pdf_sandbox"):
        first = check_and_read_pdf(pdf_bytes(), MAX_BYTES)
        second = check_and_read_pdf(pdf_bytes(), MAX_BYTES)
    assert first.status == second.status == "check_failed"
    assert [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR] == ["PDF sandbox needs Linux; email PDFs are refused"]


# --- network isolation: best effort --------------------------------------------------------------------------

@linux_only
def test_network_isolation_is_used_only_when_it_works(tmp_path, stub_child):
    prefix = pdf_sandbox._network_isolation()
    assert prefix == [] or prefix[1:] in (["--net"], ["--user", "--map-root-user", "--net"])
    if not prefix:
        pytest.skip("unshare --net is not available here (the runner runs without it)")
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        stub_child(f"""
            import json, socket, sys
            sys.stdin.buffer.read()
            try:
                socket.create_connection(("127.0.0.1", {port}), timeout=2).close()
                outcome = "connected"
            except OSError:
                outcome = "blocked"
            print(json.dumps({{"status": "ok", "page_count": 1, "detail": None, "text": outcome}}))
        """)
        assert check_and_read_pdf(pdf_bytes(), MAX_BYTES).text == "blocked"


# --- settings --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", [
    "pdf_sandbox_timeout_seconds", "pdf_sandbox_cpu_seconds", "pdf_sandbox_memory_bytes",
    "pdf_sandbox_max_open_files", "pdf_sandbox_max_output_bytes",
])
@pytest.mark.parametrize("value", ["0", "-1"])
def test_sandbox_settings_must_be_positive(name, value, monkeypatch):
    from pydantic import ValidationError

    from app.config import Settings
    monkeypatch.setenv(name.upper(), value)
    with pytest.raises(ValidationError):
        Settings()


def test_sandbox_defaults():
    from app.config import Settings
    s = Settings(_env_file=None)
    assert (s.pdf_sandbox_timeout_seconds, s.pdf_sandbox_cpu_seconds, s.pdf_sandbox_memory_bytes) == (20.0, 15, 384 * 1024**2)
    assert (s.pdf_sandbox_max_open_files, s.pdf_sandbox_max_output_bytes) == (64, 4 * 1024 * 1024)


# --- SL-131: held-page preview rendered in the sandbox ------------------------------------------------------

def png_bytes(width: int = 1, height: int = 1) -> bytes:
    """A tiny valid PNG (all black, 8-bit gray); the parent only checks its header and trailer."""
    import struct
    import zlib

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    raw = b"".join(b"\x00" + b"\x00" * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def stub_prints(data: bytes) -> str:
    return f"import sys\nsys.stdin.buffer.read()\nsys.stdout.buffer.write({data!r})\n"


@pytest.fixture
def held_id(client, inbox, allow_sender):
    """The id of one held synthetic PDF (no service-report text, so it is held for a person)."""
    write_mail(inbox, "held.eml", message(pdf("Needs review")))
    assert email_poller.poll_once() == 1
    (item,) = client.get("/email-intake/held").json()
    return item["id"]


@linux_only
def test_render_page_real_child_gives_a_png_and_page_not_found():
    data = pdf_bytes(pages=2)
    first = pdf_sandbox.render_page(data, 1)
    assert first.status == "ok" and first.png.startswith(b"\x89PNG\r\n\x1a\n")
    assert pdf_sandbox.render_page(data, 2).status == "ok"
    assert pdf_sandbox.render_page(data, 3).status == "page_not_found"
    assert pdf_sandbox.render_page(data, 0).status == "page_not_found"
    assert pdf_sandbox.render_page(b"%PDF-1.4 not really", 1).status == "failed"


@linux_only
def test_render_page_matches_in_process_rendering(tmp_path):
    from PIL import Image

    from app.services.page_text import render_pdf_page
    data = service_pdf()
    path = tmp_path / "x.pdf"
    path.write_bytes(data)
    sandboxed = Image.open(BytesIO(pdf_sandbox.render_page(data, 1).png))
    in_process = Image.open(BytesIO(render_pdf_page(path, 1, width=1200)))
    assert sandboxed.size == in_process.size and sandboxed.tobytes() == in_process.tobytes()


@linux_only
def test_route_renders_in_the_child_not_in_the_api_process(client, held_id, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("the API process rendered a held PDF")
    monkeypatch.setattr("app.services.page_text.render_pdf_page", forbidden)
    import pypdfium2
    monkeypatch.setattr(pypdfium2, "PdfDocument", forbidden)
    from app.routers import email_intake as routes
    assert not hasattr(routes, "render_pdf_page")
    response = client.get(f"/email-intake/held/{held_id}/pages/1")
    assert response.status_code == 200 and response.headers["content-type"] == "image/png"
    assert response.content.startswith(b"\x89PNG\r\n\x1a\n")
    assert response.headers["x-content-type-options"] == "nosniff" and response.headers["cache-control"] == "no-store"
    assert response.headers["x-held-preview-key"]
    assert client.get(f"/email-intake/held/{held_id}/pages/2").status_code == 404
    assert client.get(f"/email-intake/held/{held_id}/pages/0").status_code == 404


@pytest.fixture
def stub_render_child(monkeypatch, tmp_path):
    def install(source: str) -> Path:
        path = tmp_path / "stub_render_child.py"
        path.write_text(textwrap.dedent(source))
        monkeypatch.setattr(pdf_sandbox, "_RENDER_CHILD_PATH", path)
        return path
    return install


@linux_only
@pytest.mark.parametrize("body", [
    "import time; sys.stdin.buffer.read(); time.sleep(600)",  # timeout
    "import os, signal; os.kill(os.getpid(), signal.SIGSEGV)",  # crash
    "sys.stdin.buffer.read(); sys.exit(3)",  # non-zero exit
    "sys.stdout.buffer.write(PNG); sys.exit(1)",  # a PNG, but a failing exit
    "sys.stdout.buffer.write(PNG + b'x' * 5000)",  # over the image cap
    "sys.stdout.buffer.write(b'not a png at all, but long enough to pass a length check ' * 3)",
    "",  # nothing
    "sys.stdout.buffer.write(PNG[:-12])",  # truncated: no IEND
    "sys.stdout.buffer.write(PNG + b'trailing')",  # data after IEND
    "sys.stdout.buffer.write(HUGE)",  # a PNG whose header claims far more pixels than the render cap
    "sys.stdout.buffer.write(PNG); sys.exit(44)",  # page-not-found code with an answer
])
def test_route_maps_every_child_failure_to_422(client, held_id, stub_render_child, monkeypatch, body):
    monkeypatch.setattr(get_settings(), "pdf_sandbox_timeout_seconds", 1.0)
    monkeypatch.setattr(get_settings(), "pdf_sandbox_max_image_bytes", 2000)
    stub_render_child(f"import sys\nPNG = {png_bytes()!r}\nHUGE = {png_bytes(10_000, 10_000)!r}\n{body}\n")
    response = client.get(f"/email-intake/held/{held_id}/pages/1")
    assert response.status_code == 422 and response.json() == {"detail": "Could not preview this PDF."}


@linux_only
def test_route_maps_the_childs_page_not_found_to_404_and_good_png_to_200(client, held_id, stub_render_child):
    stub_render_child("import sys\nsys.stdin.buffer.read()\nsys.exit(44)\n")
    response = client.get(f"/email-intake/held/{held_id}/pages/9")
    assert response.status_code == 404 and response.json() == {"detail": "Page not found."}
    stub_render_child(stub_prints(png_bytes(3, 2)))
    assert client.get(f"/email-intake/held/{held_id}/pages/1").status_code == 200


@linux_only
def test_render_child_environment_has_no_secrets_no_path_and_an_empty_directory(monkeypatch, tmp_path, stub_render_child):
    for name, value in {"ANTHROPIC_API_KEY": "sentinel-key", "DATABASE_URL": "sentinel-db", "EMAIL_APP_PASSWORD": "sentinel-pw",
                        "AZURE_CLIENT_SECRET": "sentinel-azure", "PATH": "/usr/bin", "PYTHONPATH": "/nowhere"}.items():
        monkeypatch.setenv(name, value)
    dump = tmp_path / "dump.json"
    stub_render_child(f"""
        import json, os, sys
        data = sys.stdin.buffer.read()
        with open({str(dump)!r}, "w") as out:
            json.dump({{"env": dict(os.environ), "cwd": os.getcwd(), "listing": os.listdir("."), "argv": sys.argv[1:], "n": len(data)}}, out)
        sys.stdout.buffer.write({png_bytes()!r})
    """)
    data = pdf_bytes()
    assert pdf_sandbox.render_page(data, 1).status == "ok"
    seen = json.loads(dump.read_text())
    assert set(seen["env"]) <= {"LC_ALL"}
    assert seen["listing"] == [] and Path(seen["cwd"]).name.startswith("pdf-sandbox-") and not Path(seen["cwd"]).exists()
    assert seen["n"] == len(data)  # the bytes came on stdin
    assert seen["argv"][0] == str(pdf_sandbox._BACKEND_DIR)
    assert not any(arg.endswith(".pdf") or "held" in arg for arg in seen["argv"])  # no path to the file
    assert "sentinel" not in " ".join(seen["argv"])
    assert seen["argv"][1:3] == ["1", "1200"]


@linux_only
def test_render_child_limits_come_from_the_render_settings(stub_render_child):
    stub_render_child(f"""
        import importlib.util, json, resource, sys
        sys.stdin.buffer.read()
        spec = importlib.util.spec_from_file_location("real_child", {str(Path(pdf_sandbox.__file__).resolve().parents[1] / "tools" / "pdf_check_child.py")!r})
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module._set_limits(int(sys.argv[4]), int(sys.argv[5]), int(sys.argv[6]))
        limits = [resource.getrlimit(resource.RLIMIT_AS)[0], resource.getrlimit(resource.RLIMIT_CPU)[0], resource.getrlimit(resource.RLIMIT_NOFILE)[0]]
        sys.stdout.buffer.write({png_bytes()!r} if limits == [3 * 1024**3, 9, 21] else b"wrong")
    """)
    settings = settings_with(pdf_sandbox_render_memory_bytes=3 * 1024**3, pdf_sandbox_memory_bytes=1, pdf_sandbox_cpu_seconds=9, pdf_sandbox_max_open_files=21)
    assert pdf_sandbox.render_page(pdf_bytes(), 1, settings=settings).status == "ok"


@linux_only
def test_at_most_max_concurrent_children_run_at_once(stub_render_child, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    log = tmp_path / "log"
    stub_render_child(f"""
        import os, sys, time
        sys.stdin.buffer.read()
        fd = os.open({str(log)!r}, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
        os.write(fd, b"S")
        time.sleep(0.6)
        os.write(fd, b"E")
        sys.stdout.buffer.write({png_bytes()!r})
    """)
    settings = settings_with(pdf_sandbox_max_concurrent=2, pdf_sandbox_timeout_seconds=20.0)
    data = pdf_bytes()
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda _: pdf_sandbox.render_page(data, 1, settings=settings), range(5)))
    assert [r.status for r in results] == ["ok"] * 5
    running = peak = 0
    for event in log.read_text():
        running += 1 if event == "S" else -1
        peak = max(peak, running)
    assert log.read_text().count("S") == 5 and peak == 2


@linux_only
def test_a_request_that_cannot_get_a_slot_fails_without_spawning(monkeypatch):
    slot = pdf_sandbox._slot(1, "render")
    assert slot.acquire(timeout=1)
    try:
        def spawn(*args, **kwargs):
            raise AssertionError("must not spawn")
        monkeypatch.setattr(pdf_sandbox.subprocess, "Popen", spawn)
        result = pdf_sandbox.render_page(pdf_bytes(), 1, settings=settings_with(pdf_sandbox_max_concurrent=1, pdf_sandbox_timeout_seconds=0.2))
    finally:
        slot.release()
    assert (result.status, result.detail) == ("failed", "busy")


@linux_only
def test_full_preview_slots_do_not_block_the_intake_check():
    slot = pdf_sandbox._slot(1, "render")
    assert slot.acquire(timeout=1)
    try:
        result = pdf_sandbox.check_and_read_pdf(
            pdf_bytes(), 1024 * 1024,
            settings_with(pdf_sandbox_max_concurrent=1, pdf_sandbox_timeout_seconds=5.0),
        )
    finally:
        slot.release()
    assert result.status != "check_failed"


@linux_only
def test_render_failure_is_logged_without_hostile_output(stub_render_child, caplog):
    stub_render_child("import sys\nsys.stderr.write('HOSTILE-STDERR')\nsys.stdout.write('HOSTILE-STDOUT')\nsys.exit(1)\n")
    with caplog.at_level(logging.DEBUG):
        assert pdf_sandbox.render_page(pdf_bytes(), 1).detail == "exit_1"
    assert "HOSTILE" not in caplog.text
    stub_render_child("import sys\nsys.stdout.write('HOSTILE-STDOUT' * 10)\n")
    with caplog.at_level(logging.DEBUG):
        assert pdf_sandbox.render_page(pdf_bytes(), 1).detail == "bad_answer"
    assert "HOSTILE" not in caplog.text


def test_render_on_other_platforms_is_refused_without_spawning(monkeypatch):
    monkeypatch.setattr(pdf_sandbox, "_is_linux", lambda: False)
    monkeypatch.setattr(pdf_sandbox.subprocess, "Popen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("spawned")))
    assert pdf_sandbox.render_page(pdf_bytes(), 1).status == "failed"


@linux_only
def test_render_runner_bug_is_failed(monkeypatch):
    monkeypatch.setattr(pdf_sandbox, "_run_child", lambda *args, **kwargs: 1 / 0)
    assert pdf_sandbox.render_page(pdf_bytes(), 1).status == "failed"


def test_render_child_source_rules():
    source = (Path(pdf_sandbox.__file__).resolve().parents[1] / "tools" / "pdf_render_child.py").read_text()
    body = source.split('"""', 2)[2]
    for forbidden in ("get_settings", "Settings(", ".env", "os.environ", "getenv", "sqlalchemy", "socket", "argv[1:]", "preexec_fn"):
        assert forbidden not in body, forbidden
    assert body.count("open(") == 1 and 'open("/proc/self/oom_score_adj", "w")' in body
    main = body.split("def main", 1)[1]
    assert main.index("_set_limits(cpu_seconds") < main.index("import pypdfium2")
    assert "pypdfium2" not in body.split("def main", 1)[0] and "PIL" not in body.split("def main", 1)[0]


def test_render_settings_defaults_and_validation(monkeypatch):
    from pydantic import ValidationError

    from app.config import Settings
    s = Settings(_env_file=None)
    assert (s.pdf_sandbox_render_memory_bytes, s.pdf_sandbox_max_image_bytes, s.pdf_sandbox_max_concurrent) == (1024**3, 16 * 1024**2, 2)
    for name in ("pdf_sandbox_render_memory_bytes", "pdf_sandbox_max_image_bytes", "pdf_sandbox_max_concurrent"):
        for value in ("0", "-1"):
            monkeypatch.setenv(name.upper(), value)
            with pytest.raises(ValidationError):
                Settings()
            monkeypatch.delenv(name.upper())
