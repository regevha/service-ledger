"""Discover provider metadata without starting inference or sending documents."""
import json
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from queue import Empty, Queue
from threading import Thread
from typing import Any

from anthropic import Anthropic, APIError

from app.services.model_provider import (
    claude_cli_status,
    cli_environment,
    codex_executable,
    tier_of,
    version_of,
)

EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")


def eligible_model(model_id: str) -> bool:
    """Keep premium reasoning families out of the picker and its execution path."""
    families = set(re.split(r"[^a-z0-9]+", model_id.casefold()))
    return not families.intersection({"astra", "fable", "mythos", "opus"})


@dataclass(frozen=True)
class ModelOption:
    id: str
    name: str
    image: bool
    efforts: tuple[str, ...]


def claude_api_efforts(model_id: str) -> tuple[str, ...] | None:
    """The reasoning levels a Claude API model accepts, read from its ID so no request needs a
    lookup first: () for a model that rejects the field, None for an ID without a Claude tier
    and version (such as a custom deployment name). Every model since 4.7 takes all five."""
    tier = tier_of(model_id)
    version = tuple(n for n in version_of(model_id) if n < 1000)[:2]  # without a release date
    if not model_id.startswith("claude-") or tier is None or not version:
        return None
    if version >= (4, 7):
        return ("low", "medium", "high", "xhigh", "max")
    if version == (4, 6):
        return ("low", "medium", "high", "max")
    if version == (4, 5) and tier == "opus":
        return ("low", "medium", "high")
    return ()


def codex_option(row: dict[str, Any]) -> ModelOption:
    supported = {entry.get("reasoningEffort") for entry in row.get("supportedReasoningEfforts", [])}
    return ModelOption(
        row["model"], row["displayName"], "image" in row.get("inputModalities", []),
        tuple(level for level in EFFORTS if level in supported),
    )


def claude_option(row: dict[str, Any]) -> ModelOption:
    capabilities = row.get("capabilities") or {}
    effort = capabilities.get("effort") or {}
    return ModelOption(
        row["id"], row["display_name"], bool((capabilities.get("image_input") or {}).get("supported")),
        tuple(level for level in EFFORTS if (effort.get(level) or {}).get("supported")),
    )


def codex_models() -> list[ModelOption] | None:
    executable = codex_executable()
    if not executable:
        return None
    messages = [
        {"id": 0, "method": "initialize",
         "params": {"clientInfo": {"name": "serviceledger_model_picker", "version": "1.0.0"}}},
        {"method": "initialized"},
        {"id": 1, "method": "model/list", "params": {"limit": 100, "includeHidden": False, "modelProvider": "openai"}},
    ]
    try:
        with subprocess.Popen(
            [executable, "app-server", "--listen", "stdio://"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            encoding="utf-8", env=cli_environment(),
        ) as proc:
            try:
                stdin, stdout = proc.stdin, proc.stdout
                assert stdin is not None and stdout is not None
                answers: Queue[dict[str, Any] | None] = Queue(maxsize=1)

                def read() -> None:
                    try:
                        for line in stdout:
                            msg = json.loads(line)
                            if msg.get("id") == 1:
                                answers.put(msg)
                                return
                    except (OSError, ValueError):
                        pass
                    answers.put(None)

                reader = Thread(target=read, daemon=True)
                reader.start()
                stdin.write("".join(json.dumps(message) + "\n" for message in messages))
                stdin.flush()
                answer = answers.get(timeout=8)
            finally:
                if proc.poll() is None:
                    proc.kill()
        result = (answer or {}).get("result")
        if not result or result.get("nextCursor"):
            return None
        return [codex_option(row) for row in result["data"] if not row.get("hidden")]
    except (Empty, OSError, KeyError, TypeError, ValueError):
        return None


_CACHE_SECONDS = 3600.0   # a new Codex model shows up within the hour
_RETRY_SECONDS = 60.0     # an unavailable list is asked for again after a minute
_codex_cache: tuple[float, list[ModelOption] | None] | None = None
_codex_lock = threading.Lock()


def codex_models_cached() -> list[ModelOption] | None:
    """codex_models() at most once an hour (once a minute while unavailable), so routing a
    job to the newest recommended model does not start the CLI for every call."""
    global _codex_cache
    with _codex_lock:
        now = time.monotonic()
        if _codex_cache is not None:
            fetched, models = _codex_cache
            if now - fetched < (_CACHE_SECONDS if models is not None else _RETRY_SECONDS):
                return models
        models = codex_models()
        _codex_cache = (now, models)
        return models


def newest_in_tier(models: list[ModelOption], tier: str | None, *, image: bool) -> ModelOption | None:
    """The newest listed non-premium model of the tier (image-capable for document tasks)."""
    if tier is None:
        return None
    candidates = [m for m in models if tier_of(m.id) == tier and eligible_model(m.id) and (m.image or not image)]
    return max(candidates, key=lambda m: version_of(m.id), default=None)


# The Claude Code CLI has no command that lists models, so its picker offers the
# non-premium models it was checked with (full IDs; the CLI reports the model that ran,
# and a different one fails the job). Its --effort flag takes these levels; whether a
# model honours a level is not visible in the CLI's output.
CLAUDE_CLI_MODELS = (
    ModelOption("claude-sonnet-5-5", "Claude Sonnet 5.5", True, ("low", "medium", "high", "xhigh", "max")),
    ModelOption("claude-haiku-5-5", "Claude Haiku 5.5", True, ("low", "medium", "high", "xhigh", "max")),
)


def claude_cli_models() -> list[ModelOption] | None:
    return list(CLAUDE_CLI_MODELS) if claude_cli_status() == "ready" else None


def claude_models(api_key: str) -> list[ModelOption] | None:
    if not api_key:
        return None
    try:
        with Anthropic(api_key=api_key, timeout=4, max_retries=0) as client:
            return [
                claude_option(row.model_dump()) for row in client.models.list(limit=100)
                if row.lifecycle == "active"
            ]
    except (APIError, OSError, KeyError, TypeError, ValueError):
        return None
