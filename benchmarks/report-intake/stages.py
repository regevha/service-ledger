import argparse
import hashlib
import json
import subprocess
import sys
import time
import uuid
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

from common import root

# isort: split
from app.models import TranslationStatus
from app.routers import attachments as routes
from app.services import documents, upload_grouping
from app.services import source_excerpts as excerpts
from app.services import translation as trans
from scripts import prompt_eval as p

import cli_bridge as adapter

settings = p.claude_client.settings
cases = ["en-text.pdf", "en-scan.pdf", "en.png", "he-text.pdf", "he-scan.pdf", "he.png"]

cases += ["fiction.pdf", "fiction-scan.pdf"]
parser = argparse.ArgumentParser()
parser.add_argument("--live-codex", action="store_true")
parser.add_argument(
    "--model", choices=["gpt-6.1-terra", "gpt-6-luna"], default="gpt-6.1-terra"
)
parser.add_argument(
    "--effort", choices=["default", "low", "medium", "high"], default="default"
)
parser.add_argument("--output", type=Path)
parser.add_argument("--case", choices=cases, action="append")


def bridge(*, request_kwargs, **kw):
    if not args.live_codex:
        raise RuntimeError("Live mode disabled")
    return adapter.call_codex(
        request_kwargs,
        timeout=180,
        model=args.model,
        execute=capture,
        effort=args.effort,
    )


real = subprocess.run


def timed(name, func, *args, **kw):
    t = time.perf_counter()
    try:
        return func(*args, **kw)
    finally:
        row["ms"][name] = round((time.perf_counter() - t) * 1000, 2)


def capture(cmd, **kw):
    assert cmd[:2] == ["codex", "exec"] and cmd[cmd.index("--model") + 1] == args.model
    cmd.insert(2, "--json")
    res = timed(stage + "_cli", real, cmd, **kw)
    usage = [
        e["usage"] for e in map(json.loads, res.stdout.splitlines()) if e.get("usage")
    ]
    row["calls"][stage] = {"exit": res.returncode, "usage": usage}
    print(name, stage, row["ms"][stage + "_cli"], usage, flush=True)
    return res


def wrap(module, attr, key):
    fn = getattr(module, attr)

    def wrapped(*args, **kw):
        global stage
        previous = stage
        stage = key
        try:
            return timed(key, fn, *args, **kw)
        finally:
            stage = previous

    setattr(module, attr, wrapped)


stage = "init"
wrap(trans, "_live_hebrew_share", "language")
wrap(trans, "_live_translate", "translation")
wrap(excerpts, "_scan_original_words", "ocr")
wrap(routes, "locate_fields", "locate")
wrap(routes, "build_translation_excerpts", "crops")
wrap(routes, "build_excerpts", "crops")


def run(name, live):
    global row, stage
    path = root / name
    row = {
        "case": name,
        "ms": {},
        "calls": {},
        "sha": hashlib.sha256(path.read_bytes()).hexdigest(),
        "model": args.model,
        "effort": args.effort,
    }
    raw = path.read_bytes()
    media = documents.detect_media_type(raw)
    row["pages"] = timed("inspect", upload_grouping.source_page_count, raw, media)
    att = NS(id=uuid.uuid4(), file_path=str(path), file_type=media, translations=[])
    template = NS(field_schema={"fields": p._template_fields("repair", "FACSAria III")})
    row["share"] = timed("layer", trans.text_layer_hebrew_share, att)
    fleet = p._instruments()
    if not live:
        print(
            name,
            media,
            row["share"],
            bool(p.classification._confident_text_read(att, fleet)),
        )
        return
    stage = "translation_gate"
    result = timed("gate", trans.translate, att)
    if result:
        row["identifiers"] = timed(
            "identifiers",
            trans.identifier_check,
            result.identifiers,
            result.translated_text,
            trans.extract_text(raw),
        )

        att.translations = [
            NS(
                status=TranslationStatus.accepted,
                accepted_text=result.translated_text,
                ignored_pages=result.ignored_pages,
            )
        ]
    if bool(result) != name.startswith("he"):
        raise ValueError("Language routing mismatch")
    stage = "classify"
    doc = timed("local_classify", p.classification._confident_text_read, att, fleet)
    if doc is None:
        doc = p.classification.DocumentRead(
            *timed("classify", p.classification._live_classify, None, att, fleet)
        )
    row["classified"] = [
        doc.report_type.value,
        doc.instrument.value,
        doc.serial.value if doc.serial else None,
        doc.work_order_number,
    ]
    stage = "extract"
    r = timed("extract", p.extraction.extract, att, template)
    row.update(
        date=str(r.report_date),
        fields=r.extracted_fields,
        boxes=len(r.field_boxes or {}),
    )
    att.report = NS(
        attachments=[att],
        applied_template=template,
        original_fields=r.extracted_fields,
        extracted_fields=r.extracted_fields,
        report_date=r.report_date,
        field_boxes={"attachment_id": str(att.id), "boxes": r.field_boxes},
    )
    stage = "review"
    with patch.object(routes, "_stored_scan", return_value=(att, path)):
        view = timed("review", routes.get_attachment_field_locations, att.id, None)
    row["excerpts"] = {k: v.kind for k, v in (view.excerpts or {}).items()}
    row["ok"] = True


if __name__ == "__main__":
    args = parser.parse_args()
    if args.live_codex:
        if not args.output:
            parser.error("Live mode needs a new --output directory")
        output = args.output.resolve()
        if output.is_relative_to(root.parents[2]):
            parser.error("Keep results outside the repository")
        output.mkdir(parents=True, exist_ok=False)
        settings.use_live_claude = True
        settings.view_prompts = False
    for module in (trans, p.classification, p.extraction):
        module._get_client = lambda: None
        module.call_claude_tool = bridge
    failed = False
    for name in args.case or cases[:6]:
        row = {"case": name}
        try:
            run(name, args.live_codex)
        except Exception as e:  # noqa: BLE001 - record failure type without exposing model content
            failed = True
            row["error"] = [stage, type(e).__name__]
            print(name, row["error"], file=sys.stderr)
        if args.live_codex:
            (output / (name + ".stages.json")).write_text(
                json.dumps(row, indent=2, default=str), encoding="utf8"
            )
        if failed:
            break
    if failed:
        sys.exit(1)
