"""Classification service — §4 step 3.

`classify()` is the one function a real Claude vision call replaces later.
Its signature and return shape (a guess + confidence for instrument, a guess
+ confidence for report type) are the actual contract the rest of the app is
built against — the live path added below (behind `settings.model_calls_enabled`)
changes only this file's insides, exactly as the spec's swap-out plan says.

The stub is deterministic (seeded from the attachment's id/path) rather than
randomly noisy, so a demo run is reproducible. It also special-cases the real
sample BD Care Work Order used throughout the spec: that document genuinely
has a confident instrument read and a borderline report-type read (§4's
"same generic layout for a repair or a PM visit" point), so
the stub reproduces that exact asymmetry rather than pretending every
document is easy.
"""
from __future__ import annotations

import logging
import re
from collections import Counter
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Attachment, Instrument, ReportTemplate, ReportType
from app.schemas import ClassificationGuess, ClassificationResult
from app.services.attachment_names import source_name
from app.services.classification_prompt import (  # noqa: F401  (moved; re-exported here)
    _CLASSIFY_BODY,
    _CLASSIFY_BRAND_NOTE,
    _CLASSIFY_INTRO,
    build_classify_prompt,
)
from app.services.classification_reading import (  # noqa: F401  (moved; re-exported here)
    _INVISIBLE,
    _NO_SERIAL_WORDS,
    _TASK_CODE_REPORT_TYPES_BY_MAKER,
    DEFAULT_TASK_CODE_SCHEME,
    DocumentRead,
    _clean,
    _normalize_serial,
    match_serial,
    nothing_read,
    report_type_from_task_code,
    task_code_scheme,
)
from app.services.claude_client import (
    call_claude_tool,
    extract_tool_use,
    raise_if_truncated,
)
from app.services.claude_client import (
    get_client as _get_client,
)
from app.services.claude_client import (
    is_sample_document as _is_sample_document,
)
from app.services.claude_client import (
    stable_unit as _stable_unit,
)
from app.services.documents import HTML, UnsupportedDocumentError
from app.services.duplicates import find_duplicate_report_ids, normalize_work_order
from app.services.errors import ClassificationError
from app.services.report_keywords import check_service_report_text
from app.services.templates import resolve_template
from app.services.text_reader import extract_text, read_identifiers
from app.services.translation import accepted_text, is_hebrew_text_layer, source_block

logger = logging.getLogger("app.services.classification")
settings = get_settings()

_CLASSIFY_TOOL_NAME = "record_classification"

# What the model answers for `instrument_model` when the document's instrument
# is not any model in the fleet (for example an analyzer from a maker the fleet does not have, when the fleet is
# all BD). It is never stored as a model: the read becomes a zero-confidence
# placeholder for the manual pick and the maker is kept for the screen.
NOT_IN_FLEET = "(not in the fleet)"


def _apply_task_code(
    type_guess: ClassificationGuess, data: dict, attachment_path: str, scheme: str | None = DEFAULT_TASK_CODE_SCHEME
) -> tuple[ClassificationGuess, Literal["task_code", "model"]]:
    """Prefer the task code over the model's judgment of the visit type.

    Reading a code is a lookup; deciding whether a generic form is a repair or
    a PM is a judgment, and the one that was scoring 0.58 on the sample
    document. When a known code was read confidently it decides the type, with
    the confidence of the *read*. A code read with doubt is ignored — the
    model's guess stands, so the report still falls through to manual
    confirmation when that guess is itself unsure."""
    mapped = report_type_from_task_code(data.get("task_code"), scheme)
    if mapped is None:
        return type_guess, "model"
    try:
        confidence = min(max(float(data.get("task_code_confidence", 0.0)), 0.0), 1.0)
    except (TypeError, ValueError):
        confidence = 0.0
    if confidence < settings.classification_confidence_threshold:
        return type_guess, "model"
    if mapped.value == type_guess.value:
        # Two independent routes agree: at least as sure as the surer of them.
        confidence = max(confidence, type_guess.confidence)
    else:
        logger.info(
            "Task code %r says %s but the model said %s (%.2f) for attachment %s — using the task code",
            data.get("task_code"),
            mapped.value,
            type_guess.value,
            type_guess.confidence,
            attachment_path,
        )
    return ClassificationGuess(value=mapped.value, confidence=confidence), "task_code"


def _live_classify(
    db: Session, attachment: Attachment, instruments: list[Instrument]
) -> DocumentRead:
    """The real Claude vision call. Sends the scanned PDF as a `document`
    content block (native multi-page PDF support — see SL-TDD-001 §1) and
    forces a tool call so the model's answer comes back as validated JSON
    rather than free text to parse (§4: "returns ... a confidence for
    each")."""
    try:
        document_block = source_block(attachment)
    except UnsupportedDocumentError as e:
        raise ClassificationError(str(e)) from e
    model_options = sorted({i.model for i in instruments}) + [NOT_IN_FLEET]

    tool = {
        "name": _CLASSIFY_TOOL_NAME,
        "description": "Record the classified instrument model and report type for this scanned service document.",
        "input_schema": {
            "type": "object",
            "properties": {
                "instrument_model": {"type": "string", "enum": model_options},
                "instrument_confidence": {"type": "number", "minimum": 0, "maximum": 1},
                "report_type": {"type": "string", "enum": [rt.value for rt in ReportType]},
                "report_type_confidence": {"type": "number", "minimum": 0, "maximum": 1},
                "instrument_serial": {"type": "string", "description": "Serial number as printed, or empty if none"},
                "instrument_serial_confidence": {"type": "number", "minimum": 0, "maximum": 1},
                "task_code": {"type": "string", "description": "Work Order Task Code as printed (e.g. T113), or empty"},
                "task_code_confidence": {"type": "number", "minimum": 0, "maximum": 1},
                "work_order_number": {"type": "string", "description": "Work-order number as printed (on another maker's form, the service call or report number, never the customer order number), or empty"},
                "issuer": {"type": "string", "description": "Company that issued the form, or empty"},
                "detected_manufacturer": {"type": "string", "description": "The instrument's maker, or empty"},
                "detected_model": {"type": "string", "description": "The instrument's model name as printed, or empty"},
                "report_type_note": {"type": "string", "description": "The second report type, if any, or empty"},
                "is_service_document": {
                    "type": "boolean",
                    "description": "False when the file is not an instrument service report or service form at all (a photo, a blank page, any other paper)",
                },
            },
            "required": [
                "instrument_model",
                "instrument_confidence",
                "report_type",
                "report_type_confidence",
                "instrument_serial",
                "instrument_serial_confidence",
                "task_code",
                "task_code_confidence",
                "work_order_number",
            ],
        },
    }

    response = call_claude_tool(
        make_client=_get_client,
        request_kwargs=dict(
            model=settings.anthropic_model,
            max_tokens=1024,
            tools=[tool],
            tool_choice={"type": "tool", "name": _CLASSIFY_TOOL_NAME},
            messages=[
                {
                    "role": "user",
                    "content": [
                        document_block,
                        {"type": "text", "text": build_classify_prompt(instruments)},
                    ],
                }
            ],
        ),
        error_cls=ClassificationError,
        logger=logger,
        attachment_path=attachment.file_path,
        verb="classify",
        gerund="classifying",
        noun="classification",
        task="classify",
    )

    raise_if_truncated(response, error_cls=ClassificationError, noun="classification")
    tool_use = extract_tool_use(
        response,
        error_cls=ClassificationError,
        logger=logger,
        attachment_path=attachment.file_path,
        gerund="classifying",
        noun="classification",
    )

    data = tool_use.input
    try:
        instrument_guess = ClassificationGuess(value=data["instrument_model"], confidence=float(data["instrument_confidence"]))
        type_guess = ClassificationGuess(value=data["report_type"], confidence=float(data["report_type_confidence"]))
    except (KeyError, TypeError, ValueError) as e:
        # Tool-use input isn't strictly validated against the schema (see
        # extraction.py's flat-schema comment for a live example of this),
        # so a missing key or an unparseable confidence is a real, seen-in-
        # practice failure mode, not just defensive paranoia.
        logger.error(
            "Claude's classification response for attachment %s was missing or malformed fields: %s (raw tool input: %r)",
            attachment.file_path,
            e,
            data,
        )
        raise ClassificationError(f"Claude's classification response was missing or malformed fields: {e}") from e

    # The maker decides whether the printed task code means anything: the fleet unit the
    # model named, else the maker the model detected on the form.
    fleet_unit = next((i for i in instruments if i.model == instrument_guess.value), None)
    maker_text = fleet_unit.manufacturer if fleet_unit is not None else _clean(data.get("detected_manufacturer"))
    type_guess, type_source = _apply_task_code(
        type_guess, data, attachment.file_path, task_code_scheme(db, maker_text)
    )
    work_order = data.get("work_order_number")

    maker_in_fleet = True
    if instrument_guess.value not in {i.model for i in instruments}:
        # "(not in the fleet)", or a model the fleet does not have: keep the
        # first model only as a zero-confidence placeholder for the manual pick.
        maker_in_fleet = False
        instrument_guess = ClassificationGuess(value=instruments[0].model, confidence=0.0)

    def _text(key: str) -> str | None:
        return _clean(data.get(key))

    return DocumentRead(
        instrument_guess,
        type_guess,
        _parse_serial_read(data, attachment.file_path),
        _clean(work_order),
        type_source,
        "model",
        _text("issuer"),
        _text("detected_manufacturer"),
        maker_in_fleet,
        _text("report_type_note"),
        _text("detected_model"),
        data.get("is_service_document") is not False,
    )


def _parse_serial_read(data: dict, attachment_path: str) -> ClassificationGuess | None:
    """The serial Claude read, or None when it found none. The serial fields
    are optional in what we accept (an older or sloppier answer without them
    is still a valid classification), and a malformed confidence only means
    "unsure", never a failed classification."""
    value = data.get("instrument_serial")
    if not isinstance(value, str) or not value.strip() or value.strip().lower() in _NO_SERIAL_WORDS:
        return None
    try:
        confidence = float(data.get("instrument_serial_confidence", 0.0))
    except (TypeError, ValueError):
        logger.warning("Non-numeric serial confidence on attachment %s — treating as 0.0", attachment_path)
        confidence = 0.0
    return ClassificationGuess(value=value.strip(), confidence=min(max(confidence, 0.0), 1.0))


def _stub_serial_read(file_path: str, instruments: list[Instrument]) -> ClassificationGuess | None:
    """The stub "reads" a serial only when the uploaded file's own name contains
    a fleet instrument's serial (e.g. scan_A47291.pdf), so serial matching can
    be exercised by choosing a file name and every other stub upload behaves
    exactly as before. Longest serials first, so one that contains another is
    not shadowed by it."""
    name = file_path.replace("\\", "/").rsplit("/", 1)[-1].upper()
    for instrument in sorted(instruments, key=lambda i: len(i.serial_number), reverse=True):
        if len(instrument.serial_number) >= 4 and instrument.serial_number.upper() in name:
            return ClassificationGuess(value=instrument.serial_number, confidence=0.95)
    return None


def _stub_work_order(file_path: str) -> str | None:
    """The stub "reads" a work-order number only when the uploaded file's own
    name contains one (e.g. scan_WO-91000001.pdf), mirroring _stub_serial_read,
    so duplicate detection can be exercised by choosing a file name."""
    name = file_path.replace("\\", "/").rsplit("/", 1)[-1]
    match = re.search(r"WO[-_ ]?\d{5,}", name, re.IGNORECASE)
    return match.group(0) if match else None


def _text_classify(attachment: Attachment, instruments: list[Instrument]) -> DocumentRead | None:
    """Reads the document's own text layer (services/text_reader.py) instead
    of asking a model: model, serial, task code and work-order number come
    straight off the page. None when the file has no readable text or does not
    look like a BD service document, so the caller can fall back.

    Confidence is high only for what was read cleanly. A model that matched the
    Installed Product line is 0.95; a report whose task code is unknown or
    missing gets type confidence 0, which sends it to the manual pick rather
    than guessing a type."""
    text = accepted_text(attachment)
    if text is None:
        try:
            with open(attachment.file_path, "rb") as f:
                data = f.read()
        except OSError:
            return None
        text = extract_text(data)
    if not text.strip():
        return None
    read = read_identifiers(text, sorted({i.model for i in instruments}))
    if not read.in_bd_format:
        return None

    other_model: dict = {}
    if read.model is not None:
        instrument_guess = ClassificationGuess(value=read.model, confidence=0.95)
    else:
        # A BD document, but not one of the fleet's models: no honest guess
        # exists, so offer the first model at zero confidence for the manual pick.
        instrument_guess = ClassificationGuess(value=instruments[0].model, confidence=0.0)
        if read.unlisted_model is not None:
            # The Installed Product line names an instrument the fleet does not
            # have (say the S8 was deleted). Say so, instead of leaving the
            # placeholder model looking like the answer: the screen then offers
            # to add the instrument, with the model and serial read from the page.
            other_model = dict(
                detected_manufacturer="BD",
                detected_model=read.unlisted_model,
                maker_in_fleet=False,
            )

    mapped = report_type_from_task_code(read.task_code)
    if mapped is not None:
        type_guess, source = ClassificationGuess(value=mapped.value, confidence=0.95), "task_code"
    else:
        type_guess, source = ClassificationGuess(value=ReportType.repair.value, confidence=0.0), "none"

    serial = ClassificationGuess(value=read.serial, confidence=0.9) if read.serial else None
    return DocumentRead(
        instrument_guess, type_guess, serial, read.work_order_number, source, "text_layer", **other_model
    )


def _confident_text_read(attachment: Attachment, instruments: list[Instrument]) -> DocumentRead | None:
    """Live mode: skip the Claude call when the PDF's own text answers every
    question. That needs a clean English text layer, a serial printed on the
    page that matches exactly one fleet instrument of the model read (or an
    Installed Product that is plainly not in the fleet, which only has to be
    added), and a task code that maps to a report type. A scan, another maker's form, a
    Hebrew text layer or anything unclear returns None and goes to Claude."""
    if is_hebrew_text_layer(attachment):
        return None
    read = _text_classify(attachment, instruments)
    if read is None or read.report_type_source != "task_code" or read.serial is None:
        return None
    if not read.maker_in_fleet:
        # The Installed Product line names an instrument the fleet does not have
        # (say the S8 was deleted). The page says so plainly, and a model that is
        # only allowed to answer with a fleet model could name the nearest one
        # instead, so this is answered from the text, not by asking the model.
        return read
    if read.instrument.confidence < settings.classification_confidence_threshold:
        return None
    instrument = match_serial(read.serial, instruments)
    if instrument is None or instrument.model != read.instrument.value:
        return None
    return read


def _has_readable_text(attachment: Attachment) -> bool:
    try:
        with open(attachment.file_path, "rb") as f:
            return bool(extract_text(f.read()).strip())
    except OSError:
        return False


# A file whose name contains this is "read" in stub mode as another company's
# form (the Cytek sample): while no fleet instrument has serial Y9004 the
# instrument is not in the fleet; once one does, it is a confident match. This
# lets the add-the-instrument-and-retry path run end to end without a model.
STUB_OTHER_MAKER_MARKER = "othermaker"
_STUB_OTHER_MAKER_SERIAL = "ZZ0000"  # the serial when the file name gives none
# A file whose name contains this is "read" in stub mode as something that is not a
# service report at all, so the rejection path can run end to end without a model.
STUB_NOT_A_REPORT_MARKER = "notareport"


def _stub_other_maker(attachment: Attachment, instruments: list[Instrument]) -> DocumentRead | None:
    name = source_name(attachment).lower()
    if STUB_OTHER_MAKER_MARKER not in name:
        return None
    # "othermaker-ABC123-scan.pdf" is read as serial ABC123, so repeated runs
    # against one database can use a fresh serial each time.
    named = re.search(r"othermaker[-_]([a-z0-9]+)", name)
    stub_serial = named.group(1).upper() if named else _STUB_OTHER_MAKER_SERIAL
    known = next((i for i in instruments if i.serial_number == stub_serial), None)
    common: dict[str, Any] = dict(
        issuer="sigma diagnostics",
        detected_manufacturer="Cytek Biosciences",
        detected_model="Cytek Aurora",
    )
    upgrade = ReportType.installation_upgrade.value
    serial_confidence = 0.95 if known else 0.9
    serial = ClassificationGuess(value=stub_serial, confidence=serial_confidence)
    if known is not None:
        return DocumentRead(
            ClassificationGuess(value=known.model, confidence=0.95),
            ClassificationGuess(value=upgrade, confidence=0.95),
            serial,
            "2046",
            "model",
            "stub",
            maker_in_fleet=True,
            report_type_note="preventive_maintenance",
            **common,
        )
    return DocumentRead(
        ClassificationGuess(value=instruments[0].model, confidence=0.0),
        ClassificationGuess(value=upgrade, confidence=0.9),
        serial,
        "2046",
        "model",
        "stub",
        maker_in_fleet=False,
        report_type_note="preventive_maintenance",
        **common,
    )


def _stub_classify(
    attachment: Attachment, instruments: list[Instrument]
) -> DocumentRead:
    if STUB_NOT_A_REPORT_MARKER in source_name(attachment).lower():
        return DocumentRead(
            ClassificationGuess(value=instruments[0].model, confidence=0.0),
            ClassificationGuess(value=ReportType.repair.value, confidence=0.0),
            None,
            None,
            "none",
            "stub",
            maker_in_fleet=False,
            is_service_document=False,
        )
    other_maker = _stub_other_maker(attachment, instruments)
    if other_maker is not None:
        return other_maker
    # With no API key a real document is read from its own text layer. Only a
    # file with nothing to read (a scan, a placeholder) gets the deterministic
    # demo answer below.
    text_read = _text_classify(attachment, instruments)
    if text_read is not None:
        return text_read
    if _has_readable_text(attachment):
        # The file has text but none of it identifies a document this app can
        # read without a model (not a BD service report). Showing demo values
        # for it would be inventing an answer, so say so instead.
        raise ClassificationError(
            "This document is not from a manufacturer the app can read without an API key. "
            "Set ANTHROPIC_API_KEY (USE_LIVE_CLAUDE=true) to read it."
        )
    if _is_sample_document(source_name(attachment)):
        # Reproduces the real BD Care EU Work Order Service Report case
        # discussed in spec §4: instrument ID is a confident read, report
        # type is the harder call because repair/PM share one
        # generic layout.
        instrument = next((i for i in instruments if i.model == "LSRFortessa"), instruments[0])
        instrument_guess = ClassificationGuess(value=instrument.model, confidence=0.96)
        type_guess = ClassificationGuess(value=ReportType.repair.value, confidence=0.58)
    else:
        # Deterministic "confident" guess for any other upload: pick an
        # instrument and report type from a stable hash of the file path
        # rather than randomly, so re-classifying the same attachment always
        # returns the same answer.
        # Only from models with exactly one unit: a pick landing on a model that
        # has several units can never auto-resolve (a model alone cannot tell
        # them apart, see the comment in classify_attachment), so which uploads
        # got a manual pick used to depend on a hash of the random file path
        # and on whatever extra units had been added to the fleet. The hash
        # still spreads uploads over the fleet, just not onto ambiguous models.
        model_counts = Counter(i.model for i in instruments)
        pickable = [i for i in instruments if model_counts[i.model] == 1] or instruments
        instrument = pickable[int(_stable_unit(attachment.file_path, "instrument") * len(pickable))]
        # A file named after an instrument's serial number is "read" as that
        # instrument (see _stub_serial_read), as a real read of its serial
        # would be, so the model guess agrees with it.
        serial_instrument = match_serial(_stub_serial_read(source_name(attachment), instruments), instruments)
        if serial_instrument is not None:
            instrument = serial_instrument
        report_types = list(ReportType)
        report_type = report_types[int(_stable_unit(attachment.file_path, "report_type") * len(report_types))]
        instrument_guess = ClassificationGuess(
            value=instrument.model, confidence=round(0.9 + 0.09 * _stable_unit(attachment.file_path, "ic"), 2)
        )
        type_guess = ClassificationGuess(
            value=report_type.value, confidence=round(0.86 + 0.12 * _stable_unit(attachment.file_path, "tc"), 2)
        )
    return DocumentRead(
        instrument_guess,
        type_guess,
        _stub_serial_read(source_name(attachment), instruments),
        _stub_work_order(source_name(attachment)),
        reader="stub",
    )


def _html_not_a_report(db: Session, attachment: Attachment, instruments: list[Instrument]) -> ClassificationResult | None:
    """An HTML file whose text does not look like a service report (an error page, an invoice, a login page,
    nearly nothing) is stopped here, before any model call, with the same outcome as any other non-report:
    `recognized` is false and the screens reject it. None for any other file or an HTML report that passes."""
    if attachment.file_type != HTML:
        return None
    try:
        with open(attachment.file_path, "rb") as f:
            text = extract_text(f.read())
    except OSError:
        return None
    check = check_service_report_text(
        text, min_score=settings.report_keyword_min_score, min_chars=settings.report_min_text_chars
    )
    if check.looks_like_report:
        return None
    logger.info("HTML attachment %s stopped as not a service report (%s, score %s)", attachment.id, check.reason, check.score)
    return ClassificationResult(
        instrument=ClassificationGuess(value=instruments[0].model, confidence=0.0),
        report_type=ClassificationGuess(value=ReportType.repair.value, confidence=0.0),
        report_type_source="none",
        reader="text_layer",
        maker_in_fleet=False,
        recognized=False,
        duplicate_report_ids=find_duplicate_report_ids(db, attachment),
    )


def classify(db: Session, attachment: Attachment) -> ClassificationResult:
    instruments = db.query(Instrument).order_by(Instrument.serial_number).all()
    if not instruments:
        # A ClassificationError, not a RuntimeError: the worker records it as a
        # failed job with this message, which the intake screen shows. A bare
        # RuntimeError surfaced as "Worker crashed processing this job". Easy to
        # reach now that an instrument (and every report on it) can be deleted.
        raise ClassificationError("No instruments registered — add one on the Instruments tab, then try again.")

    not_a_report = _html_not_a_report(db, attachment, instruments)
    if not_a_report is not None:
        return not_a_report

    # DocumentRead(*...) so a plain (instrument, type, serial) triple — what
    # these two functions returned before — is still accepted.
    if settings.model_calls_enabled:
        document = _confident_text_read(attachment, instruments)
        if document is None:
            document = DocumentRead(*_live_classify(db, attachment, instruments))
    else:
        document = DocumentRead(*_stub_classify(attachment, instruments))
    instrument_guess, type_guess, serial_read = document.instrument, document.report_type, document.serial
    # A file with nothing in it that ties it to a service visit is not a service
    # report: the screens reject it instead of offering to add an instrument for it.
    recognized = not nothing_read(document, settings.classification_confidence_threshold)

    resolved_template: ReportTemplate | None = None
    resolved_instrument_id = None
    # The seeded MVP fleet (§1) has one instrument per model, but nothing
    # enforces that — the Instruments tab can add a second unit of an
    # existing model (only serial_number is unique). A model alone cannot tell
    # same-model units apart, so with several of them and no usable serial the
    # report is not auto-resolved at all: it falls through to the manual
    # confirm step where the technician picks the unit by serial number.
    # Picking the first match here used to silently attribute the report to
    # whichever same-model unit sorted first.
    # The serial number printed on the document is what does tell two units of
    # one model apart: when it matches exactly one fleet instrument, that is
    # the instrument. See _resolve_instrument below for the rules.
    matching_instruments = [i for i in instruments if i.model == instrument_guess.value]
    # When the document's instrument is not in the fleet at all, instrument_guess
    # is only a zero-confidence placeholder for the manual pick (the first model):
    # it must not be suggested or assigned as if the document had named it.
    only_of_model = matching_instruments[0] if len(matching_instruments) == 1 and document.maker_in_fleet else None
    serial_instrument = match_serial(serial_read, instruments)
    if serial_read is None:
        serial_match = "not_read"
    elif serial_instrument is None:
        serial_match = "not_found"
    elif serial_instrument.model != instrument_guess.value:
        serial_match = "model_conflict"
    else:
        serial_match = "matched"

    if serial_match == "matched" and serial_read.confidence >= settings.classification_confidence_threshold:
        matched_instrument = serial_instrument
    elif serial_match == "model_conflict":
        # The serial says one model and the document's model line another: one
        # of the two reads is wrong, so don't pick for the technician.
        matched_instrument = None
    elif serial_match == "not_found" and serial_read.confidence >= settings.classification_confidence_threshold:
        # The document prints a serial that no registered unit has. Falling back
        # to "the only unit of that model" would file the report on an instrument
        # the document does not name. Stop at the confirm step instead, where the
        # unit is pre-selected (suggested below) and the instrument can be added.
        matched_instrument = None
    else:
        # No usable serial (not read, not in the fleet, or read with low
        # confidence): fall back to the model alone, which is only enough when
        # a single unit has that model.
        matched_instrument = only_of_model
    if (
        matched_instrument is not None
        and instrument_guess.confidence >= settings.classification_confidence_threshold
        and type_guess.confidence >= settings.classification_confidence_threshold
    ):
        resolved_template = resolve_template(
            db,
            instrument_type=matched_instrument.instrument_type,
            report_type=type_guess.value,
            model=instrument_guess.value,
        )
        # Only report the instrument as resolved when a template was also
        # found — ClassificationResult's own docstring says these two are
        # set together ("present only when ... a template could be resolved
        # automatically"). Templates are user-deletable (DELETE
        # /report-templates/{id}), so resolve_template() returning None here
        # is a real, reachable case, not just defensive: without this guard,
        # a confident classification whose template row was since deleted
        # reported a resolved instrument with no resolved template, which
        # worker._run_classify_job correctly ignores (it requires both) but
        # which misleads any caller reading the job's classification payload
        # directly as if partial auto-resolution had occurred.
        if resolved_template is not None:
            resolved_instrument_id = matched_instrument.id

    suggested = serial_instrument if serial_match in ("matched", "model_conflict") else only_of_model
    return ClassificationResult(
        instrument=instrument_guess,
        report_type=type_guess,
        instrument_serial=serial_read,
        serial_match=serial_match,
        suggested_instrument_id=suggested.id if suggested else None,
        resolved_template_id=resolved_template.id if resolved_template else None,
        resolved_instrument_id=resolved_instrument_id,
        report_type_source=document.report_type_source,
        reader=document.reader,
        work_order_number=document.work_order_number,
        issuer=document.issuer,
        detected_manufacturer=document.detected_manufacturer,
        maker_in_fleet=document.maker_in_fleet,
        report_type_note=document.report_type_note,
        detected_model=document.detected_model,
        duplicate_report_ids=find_duplicate_report_ids(
            db, attachment, normalize_work_order(document.work_order_number)
        ),
        recognized=recognized,
    )
