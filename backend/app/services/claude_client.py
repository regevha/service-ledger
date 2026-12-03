"""Shared scaffolding for the two live-Claude services (classification.py,
extraction.py) — the cached Anthropic client, the deterministic stub-mode
hash helper, the "is this the spec's real sample document" marker list, and
the try/except/log/raise wrapper both live paths used to duplicate verbatim
around their `messages.create()` call and the tool_use-block extraction
that follows it.

`get_client()`/`stable_unit()` stay imported into each caller under their
own `_get_client`/`_stable_unit` names (`from app.services.claude_client
import get_client as _get_client`) rather than called directly from here, so
classification.py and extraction.py each keep an independently
monkeypatchable client getter — see tests/test_live_claude_parsing.py and
tests/test_live_claude_dispatch.py, which patch
`classification._get_client`/`extraction._get_client` separately per test.
For the same reason, `call_claude_tool` below takes an already-obtained
`client` rather than calling `get_client()` itself: the call site's own
`_get_client()` (the thing a test patches) has to be what actually runs.
"""
from __future__ import annotations

import hashlib
import logging
import time
from typing import Any

import anthropic
from anthropic import Anthropic

from app.config import get_settings
from app.debug_claude_log import record_call
from app.services import model_catalog, model_provider, prompt_gate
from app.services.errors import LiveClaudeError

settings = get_settings()

# The real BD Care EU Work Order Service Report used throughout the spec
# (Case 03191457 / WO-04587090) — both classify() and extract() special-case
# the attachment, in stub mode, so a demo run against that one document
# reproduces its documented behavior exactly rather than a generic stub guess.
#
# The markers are deliberately narrow: the work-order number, and the
# dedicated fixture's name. They used to include the generic words "sample",
# "work_order" and "work-order", which matched any real BD file whose name
# merely says "Work Order" (every BD service report is titled that, e.g.
# "BD_EU_Work_Order_Service_Report_Label_v3_S8_10-2-26.pdf") and made the
# stub answer with the LSRFortessa repair data for a FACSDiscover S8 PM.
SAMPLE_MARKERS = ("wo-04587090", "sample-work-order")


def is_sample_document(file_path: str) -> bool:
    """True when the uploaded file is the spec's sample work order.

    Matches the uploaded file's own name only. Callers pass the original name
    (services/attachment_names.source_name); a stored path is also accepted and
    only its last component is read, so nothing outside the name can decide this.
    """
    name = file_path.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return any(marker in name for marker in SAMPLE_MARKERS)


_client: Anthropic | None = None


def get_client() -> Anthropic:
    global _client
    if settings.model_provider is None:
        raise LiveClaudeError("Choose a provider in Admin > Model provider before reading reports.")
    if settings.model_provider == "codex":
        return None  # type: ignore[return-value]  # handled by call_claude_tool
    if _client is None:
        _client = Anthropic(
            api_key=settings.anthropic_api_key,
            timeout=settings.anthropic_timeout_seconds,
            max_retries=settings.anthropic_max_retries,
        )
    return _client


def stable_unit(*parts: str) -> float:
    """A float in [0, 1), stable for the same inputs — stands in for "model
    confidence" (or a plausible stub value) without needing an actual model
    call.

    Divides by 0x100000000 (2**32), not 0xFFFFFFFF (the max value
    int(digest[:8], 16) can take) — dividing by the max value itself let the
    result equal exactly 1.0 whenever a digest's first 8 hex characters
    happened to be "ffffffff", violating the "[0, 1)" this function's own
    docstring promises. extraction.py's enum stub relies on that upper bound
    to stay strict (`options[int(_stable_unit(...) * len(options))]`) — a
    result of exactly 1.0 would index one past the end of `options` and
    raise IndexError."""
    digest = hashlib.sha256("|".join(parts).encode()).hexdigest()
    return int(digest[:8], 16) / 0x100000000


def call_claude_tool(
    *,
    client: Anthropic,
    request_kwargs: dict[str, Any],
    error_cls: type[LiveClaudeError],
    logger: logging.Logger,
    attachment_path: str,
    verb: str,
    gerund: str,
    noun: str,
) -> Any:
    """Sends one forced tool-call request to Claude and returns the raw
    response. `client` is passed in (rather than fetched here) so
    classification.py's/extraction.py's own `_get_client()` stays the thing
    a test monkeypatches, exactly as before this was pulled out.

    Wraps the try/except/log/raise pattern both live paths used to write out
    by hand: an AuthenticationError/APIError is logged — the router/worker
    only ever store str(e) on the job row, so without this an auth failure
    was previously invisible anywhere a human would actually look while
    debugging live — and re-raised as `error_cls`; a successful call logs
    its elapsed time and token usage either way. `verb` ("classify"/
    "extract"), `gerund` ("classifying"/"extracting") and `noun`
    ("classification"/"extraction") are the English forms the log/error
    messages need — see classification.py/extraction.py for exactly which
    wording each call site uses.
    """
    use_codex = client is None or (settings.local_model_provider_file is None and settings.use_local_codex)
    try:
        rule = model_provider.model_rule(
            settings.local_model_provider_file, "codex" if use_codex else "claude", verb,
        )
    except (ValueError, OSError):
        raise error_cls("Saved model settings could not be read. Check Admin > Model provider.") from None
    if rule and not model_catalog.eligible_model(rule["model"]):
        raise error_cls("The selected model is not eligible. Choose another in Admin > Model provider.")
    if rule:
        request_kwargs = {**request_kwargs, "model": rule["model"]}
        if not use_codex and rule.get("effort"):
            request_kwargs["output_config"] = {
                **request_kwargs.get("output_config", {}), "effort": rule["effort"],
            }
    if settings.view_prompts and not prompt_gate.approved_var.get():
        # Debug aid (VIEW_PROMPTS): stop here; the worker parks the job and the
        # person reads the prompt and presses Send or Cancel.
        raise prompt_gate.PromptApprovalNeeded(prompt_gate.build_preview(request_kwargs, verb))
    if use_codex:
        from app.services.codex_local import call_codex

        try:
            model = settings.codex_search_model if verb == "search" else settings.codex_document_model
            if rule:
                return call_codex(
                    request_kwargs, timeout=settings.codex_timeout_seconds, model=rule["model"],
                    effort=rule.get("effort"),
                )
            return call_codex(request_kwargs, timeout=settings.codex_timeout_seconds, model=model)
        except Exception as e:
            logger.warning("Local Codex failed during %s: %s", noun, type(e).__name__)
            raise error_cls(f"Local Codex failed during {noun}: {e}") from e
    call_started = time.perf_counter()
    try:
        response = client.messages.create(**request_kwargs)
    except anthropic.AuthenticationError as e:
        record_call(verb=verb, request_kwargs=request_kwargs, error=e,
                    elapsed_seconds=time.perf_counter() - call_started, attachment_path=attachment_path)
        logger.exception(
            "Claude API authentication failed %s attachment %s after %.2fs",
            gerund,
            attachment_path,
            time.perf_counter() - call_started,
        )
        raise error_cls(f"Claude API authentication failed — check ANTHROPIC_API_KEY: {e}") from e
    except anthropic.APIError as e:
        record_call(verb=verb, request_kwargs=request_kwargs, error=e,
                    elapsed_seconds=time.perf_counter() - call_started, attachment_path=attachment_path)
        logger.exception(
            "Claude API request failed %s attachment %s after %.2fs",
            gerund,
            attachment_path,
            time.perf_counter() - call_started,
        )
        raise error_cls(f"Claude API request failed during {noun}: {e}") from e

    elapsed = time.perf_counter() - call_started
    record_call(verb=verb, request_kwargs=request_kwargs, response=response,
                elapsed_seconds=elapsed, attachment_path=attachment_path)
    usage = getattr(response, "usage", None)
    logger.info(
        "Claude %s API call for attachment %s completed in %.2fs (input_tokens=%s, output_tokens=%s, anthropic_request=%s)",
        verb,
        attachment_path,
        elapsed,
        getattr(usage, "input_tokens", "?"),
        getattr(usage, "output_tokens", "?"),
        getattr(response, "_request_id", "?"),
    )
    return response


def raise_if_truncated(response: Any, *, error_cls: type[LiveClaudeError], noun: str) -> None:
    """A reply cut off at max_tokens has a tool call with missing fields, which
    would otherwise be read as "not on the form" (confidence 0). Refuse it."""
    if getattr(response, "stop_reason", None) == "max_tokens":
        raise error_cls(
            f"The {noun} was cut off because the answer was too long. Nothing was saved."
        )


def extract_tool_use(
    response: Any,
    *,
    error_cls: type[LiveClaudeError],
    logger: logging.Logger,
    attachment_path: str,
    gerund: str,
    noun: str,
) -> Any:
    """Pulls the forced tool_use block out of a call_claude_tool response,
    raising `error_cls` (logged first, same reasoning as call_claude_tool)
    if Claude answered without one — tool-use input isn't strictly validated
    against the schema (see extraction.py's flat-schema comment for a case
    where that showed up in practice), so an empty/text-only response is a
    real failure mode worth naming clearly, not a `next()` StopIteration to
    crash on."""
    try:
        return next(block for block in response.content if block.type == "tool_use")
    except StopIteration as e:
        logger.error(
            "Claude returned no tool_use block %s attachment %s (got block types: %s)",
            gerund,
            attachment_path,
            [getattr(block, "type", "?") for block in response.content],
        )
        raise error_cls(
            f"Claude did not return the expected tool call for {noun} (no tool_use block in the response)"
        ) from e
