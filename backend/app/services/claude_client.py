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
For the same reason, `call_claude_tool` below takes the call site's own
getter (`make_client`) rather than calling `get_client()` itself: the call
site's `_get_client` (the thing a test patches) has to be what actually runs.
It runs only when the request's resolved route is the Claude API.
"""
from __future__ import annotations

import hashlib
import logging
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Callable

import anthropic
from anthropic import Anthropic

from app.config import get_settings
from app.debug_claude_log import record_call
from app.services import model_catalog, model_provider, prompt_gate
from app.services.errors import LiveClaudeError

settings = get_settings()
_logger = logging.getLogger(__name__)

# The real BD Care EU Work Order Service Report used throughout the spec
# (Case 02000003 / WO-91000001) — both classify() and extract() special-case
# the attachment, in stub mode, so a demo run against that one document
# reproduces its documented behavior exactly rather than a generic stub guess.
#
# The markers are deliberately narrow: the work-order number, and the
# dedicated fixture's name. They used to include the generic words "sample",
# "work_order" and "work-order", which matched any real BD file whose name
# merely says "Work Order" (every BD service report is titled that, e.g.
# "BD_EU_Work_Order_Service_Report_Label_v3_S8_10-2-26.pdf") and made the
# stub answer with the LSRFortessa repair data for a FACSDiscover S8 PM.
SAMPLE_MARKERS = ("wo-91000001", "sample-work-order")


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
    """The Claude API client. Which provider a request uses is decided in call_claude_tool."""
    global _client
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
    make_client: Callable[[], Any] | None = None,
    client: Any = None,
    request_kwargs: dict[str, Any],
    error_cls: type[LiveClaudeError],
    logger: logging.Logger,
    attachment_path: str,
    verb: str,
    gerund: str,
    noun: str,
    task: model_provider.Task | None = None,
) -> Any:
    """Sends one forced tool-call request to the chosen provider and returns
    the raw response. Provider, model and reasoning level are resolved once
    (model_provider.route); that one result picks the client, fills the
    request and is what the log and the job record. `make_client` is called
    only for the Claude API; `client` is for a caller that already has one.

    Wraps the try/except/log/raise pattern both live paths used to write out
    by hand: an AuthenticationError/APIError is logged — the router/worker
    only ever store str(e) on the job row, so without this an auth failure
    was previously invisible anywhere a human would actually look while
    debugging live — and re-raised as `error_cls`; a successful call logs
    its elapsed time and token usage either way. `verb` ("classify"/
    "extract"), `gerund` ("classifying"/"extracting") and `noun`
    ("classification"/"extraction") are the English forms the log/error
    messages need — see classification.py/extraction.py for exactly which
    wording each call site uses. `task` picks the saved model and reasoning
    level (model_provider.route); without it the task is read from `verb`.
    """
    if settings.local_model_provider_file is not None and not settings.local_model_live_calls:
        raise error_cls("Live model calls are off for this local preview.")
    try:
        chosen = model_provider.route(task or model_provider.as_task(verb), settings,
                                      call_model=request_kwargs.get("model"))
    except model_provider.NoProviderSelected as e:
        raise error_cls(str(e)) from None
    except (ValueError, OSError):
        raise error_cls("Saved model settings could not be read. Check Admin > Model provider.") from None
    # Saved choices are checked again here, since a model can turn premium-only after
    # it was saved; the recommended defaults come from the server's own settings.
    if chosen.source != "recommended" and not model_catalog.eligible_model(chosen.model):
        raise error_cls("The selected model is not eligible. Choose another in Admin > Model provider.")
    request_kwargs = {**request_kwargs, "model": chosen.model}
    if chosen.provider == "claude" and chosen.effort:
        request_kwargs["output_config"] = {**request_kwargs.get("output_config", {}), "effort": chosen.effort}
    if settings.view_prompts and not prompt_gate.approved_var.get():
        # Debug aid (VIEW_PROMPTS): stop here; the worker parks the job and the
        # person reads the prompt and presses Send or Cancel.
        raise prompt_gate.PromptApprovalNeeded(prompt_gate.build_preview(request_kwargs, verb))
    _log_route(chosen)
    call_started = time.perf_counter()
    if chosen.provider == "codex":
        from app.services.codex_local import call_codex

        try:
            response = call_codex(request_kwargs, timeout=settings.codex_timeout_seconds,
                                  model=chosen.model, effort=chosen.effort)
        except Exception as e:
            _note(chosen, call_started, response=getattr(e, "response", None), outcome="failed")
            logger.warning("Local Codex failed during %s: %s", noun, type(e).__name__)
            raise error_cls(f"Local Codex failed during {noun}: {e}") from e
        return _attributed(response, chosen, call_started)
    if chosen.provider == "claude_cli":
        from app.services.claude_cli_local import call_claude_cli

        try:
            response = call_claude_cli(request_kwargs, timeout=settings.claude_cli_timeout_seconds,
                                       model=chosen.model, effort=chosen.effort)
        except Exception as e:
            _note(chosen, call_started, response=getattr(e, "response", None), outcome="failed")
            logger.warning("Claude CLI failed during %s: %s", noun, type(e).__name__)
            raise error_cls(f"Claude CLI failed during {noun}: {e}") from e
        return _attributed(response, chosen, call_started)
    if client is None and make_client is not None:
        client = make_client()
    if client is None:
        raise error_cls("Claude API is not set up on this server. Check Admin > Model provider.")
    try:
        response, retries = _send(client, request_kwargs)
    except anthropic.AuthenticationError as e:
        _note_failed_api_call(chosen, call_started, e)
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
        _note_failed_api_call(chosen, call_started, e)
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
    return _attributed(response, chosen, call_started, retries)


def _log_route(chosen: model_provider.Route) -> None:
    """What this request sends, and a warning when that is not the level chosen for it."""
    _logger.info("Model request: provider=%s task=%s model=%s effort=%s source=%s", chosen.provider, chosen.task,
                 chosen.model, chosen.effort or "not sent", chosen.source)
    if chosen.wanted_effort is None:
        return
    if chosen.effort is None:
        _logger.warning("Reasoning level %s was not sent for %s: %s is not known to accept one",
                        chosen.wanted_effort, chosen.task, chosen.model)
    else:
        _logger.warning("Reasoning level %s is not offered by %s; %s was sent for %s",
                        chosen.wanted_effort, chosen.model, chosen.effort, chosen.task)


def _note_failed_api_call(chosen: model_provider.Route, started: float, error: Exception) -> None:
    """A Claude API call that raised: recorded as failed, with the request ID the error carries."""
    _note(chosen, started, outcome="failed",
          response=SimpleNamespace(request_id=getattr(error, "request_id", None)))


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _usage(provider: str, response: Any) -> tuple[int | None, int | None, int | None]:
    """Input (all of it, cached included), cached input and output tokens from the provider's
    structured usage for this response, each None when not reported. Codex reports input with
    cached input already in it; Anthropic (the API and the Claude CLI) reports cache reads and
    cache writes beside an input count that excludes both."""
    usage = getattr(response, "usage", None)
    raw_input = _count(getattr(usage, "input_tokens", None))
    output_tokens = _count(getattr(usage, "output_tokens", None))
    if provider == "codex":
        return raw_input, _count(getattr(usage, "cached_input_tokens", None)), output_tokens
    read = _count(getattr(usage, "cache_read_input_tokens", None))
    written = _count(getattr(usage, "cache_creation_input_tokens", None))
    if raw_input is None:
        return None, read, output_tokens
    return raw_input + (read or 0) + (written or 0), read, output_tokens


def _request_id(response: Any) -> str | None:
    value = getattr(response, "request_id", None) or getattr(response, "_request_id", None)
    return value[:128] if isinstance(value, str) and value else None


def _note(chosen: model_provider.Route, started: float, *,
          response: Any = None, outcome: str = "succeeded", retries: int | None = None) -> None:
    """Record this call for its job: the route it was sent with, the model the response named (or None), its usage, how long it took and how it ended."""
    actual = getattr(response, "model", None)
    input_tokens, cached_input_tokens, output_tokens = _usage(chosen.provider, response)
    model_provider.note_call(model_provider.ModelCall(
        provider=chosen.provider, task=chosen.task,
        requested_model=chosen.model, effort=chosen.effort, wanted_effort=chosen.wanted_effort,
        source=chosen.source, actual_model=actual if isinstance(actual, str) and actual else None,
        input_tokens=input_tokens, cached_input_tokens=cached_input_tokens, output_tokens=output_tokens,
        duration_ms=round((time.perf_counter() - started) * 1000), outcome=outcome,
        retries=retries, request_id=_request_id(response), completed_at=datetime.now(timezone.utc).isoformat(),
    ))


def _attributed(response: Any, chosen: model_provider.Route, started: float, retries: int | None = None) -> Any:
    _note(chosen, started, response=response, retries=retries)
    return response


def _send(client: Any, request_kwargs: dict[str, Any]) -> tuple[Any, int | None]:
    """The Claude API reply and how many retries the SDK took for it. Only the real client's
    raw response says how many; any other client (a test double) gives None."""
    if isinstance(client, anthropic.Anthropic):
        raw = client.messages.with_raw_response.create(**request_kwargs)
        return raw.parse(), raw.retries_taken
    return client.messages.create(**request_kwargs), None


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
