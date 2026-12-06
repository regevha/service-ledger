"""Child process for the email-intake PDF check (run by app/services/pdf_sandbox.py, never by hand).

Protocol: argv = backend_dir, max_bytes, cpu_seconds, memory_bytes, max_open_files. The PDF bytes
arrive on stdin; one JSON object goes to stdout: {status, page_count, detail, text}. Exit code 0.

Rules this file keeps (the reviewer checks them):
* The OOM score is raised, then the resource limits are set FIRST, before pypdf or anything else is imported, so parsing is bounded.
* It never calls get_settings() and never builds Settings, so it reads no .env and no environment.
  `max_bytes` comes from argv. It has no database, network or file-write code.
* It prints only the JSON verdict. Nothing taken from the file goes to stderr or a log.
Any error here leaves the child without a verdict (non-zero exit), which the runner treats as failed.
"""
from __future__ import annotations

import sys


def _set_limits(cpu_seconds: int, memory_bytes: int, max_open_files: int) -> None:
    import resource

    # A limit above the hard limit the host already imposes is lowered to it (stricter, never looser).
    for name, value in (
        (resource.RLIMIT_CPU, cpu_seconds),
        (resource.RLIMIT_AS, memory_bytes),
        (resource.RLIMIT_NOFILE, max_open_files),
        (resource.RLIMIT_FSIZE, 0),  # no file can be written
    ):
        hard = resource.getrlimit(name)[1]
        if hard != resource.RLIM_INFINITY and value > hard:
            value = hard
        resource.setrlimit(name, (value, value))


def main(argv: list[str]) -> int:
    backend_dir, max_bytes, cpu_seconds, memory_bytes, max_open_files = argv[1], int(argv[2]), int(argv[3]), int(argv[4]), int(argv[5])
    try:  # first to go if the host runs out of memory; errors ignored
        with open("/proc/self/oom_score_adj", "w") as oom:
            oom.write("1000")
    except OSError:
        pass
    _set_limits(cpu_seconds, memory_bytes, max_open_files)

    import json

    sys.path.insert(0, backend_dir)
    from app.services.pdf_safety import (
        check_pdf,  # imports pypdf: only after the limits are set
    )
    from app.services.text_reader import extract_text

    data = sys.stdin.buffer.read()
    verdict = check_pdf(data, max_bytes)
    text = extract_text(data) if verdict.ok else ""
    result = {"status": verdict.status, "page_count": verdict.page_count, "detail": verdict.detail, "text": text}
    sys.stdout.write(json.dumps(result, ensure_ascii=True))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
