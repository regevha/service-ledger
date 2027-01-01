"""Child process that renders one page of a held email PDF to PNG (run by app/services/pdf_sandbox.py, never by hand).

Protocol: argv = backend_dir, page (1-based), width, cpu_seconds, memory_bytes, max_open_files. The PDF bytes arrive
on stdin and nothing else (no path); the PNG bytes go to stdout. Exit code 0 on success, EXIT_PAGE_NOT_FOUND when the
page is beyond the last page, any other code on any other failure.

Rules this file keeps (the reviewer checks them), the same as pdf_check_child.py:
* The OOM score is raised, then the resource limits are set FIRST, before pdfium or Pillow are imported.
* It never calls get_settings() and never builds Settings, so it reads no .env and no environment. It has no
  database, network or file-write code, and it opens no file.
* It prints only the PNG. Nothing taken from the file goes to stderr or a log.
The page size cap (MAX_RENDER_PIXELS) and the scale rule are the same as render_pdf_page in services/page_text.py,
which stays a function of a path for the other preview routes; pdfium is given the bytes here instead.
"""
from __future__ import annotations

import sys

EXIT_PAGE_NOT_FOUND = 44


def main(argv: list[str]) -> int:
    backend_dir, page, width = argv[1], int(argv[2]), int(argv[3])
    cpu_seconds, memory_bytes, max_open_files = int(argv[4]), int(argv[5]), int(argv[6])
    try:  # first to go if the host runs out of memory; errors ignored
        with open("/proc/self/oom_score_adj", "w") as oom:
            oom.write("1000")
    except OSError:
        pass
    sys.path.insert(0, backend_dir)
    from app.tools.pdf_check_child import _set_limits  # imports only sys

    _set_limits(cpu_seconds, memory_bytes, max_open_files)

    import io

    import pypdfium2 as pdfium  # type: ignore[import-untyped]  # imported only after the limits are set

    from app.services.page_text import MAX_RENDER_PIXELS

    data = sys.stdin.buffer.read()
    pdf = pdfium.PdfDocument(data)
    if not 1 <= page <= len(pdf):
        return EXIT_PAGE_NOT_FOUND
    pdf.init_forms()  # include filled form values when rendering
    pdf_page = pdf[page - 1]
    page_w, page_h = pdf_page.get_size()
    if page_w <= 0 or page_h <= 0:
        return 2
    scale = min(width / page_w, (0.98 * MAX_RENDER_PIXELS / (page_w * page_h)) ** 0.5)
    image = pdf_page.render(scale=scale, may_draw_forms=True).to_pil().convert("RGB")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    sys.stdout.buffer.write(buffer.getvalue())
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
